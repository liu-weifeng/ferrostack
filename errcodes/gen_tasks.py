#!/usr/bin/env python3
"""Task-name registry validator and code generator (docs/task-name-design.md v0.2, step N1).

Reads `errcodes/tasks.toml` (one entry per task kind with a name template per language)
and the shared `[languages]` table of `errcodes/registry.toml`, then generates:
  - ferrovirt/src/task_kinds.rs               (TaskKind enum + templates + renderer)
  - xvirt-client/src/i18n/tasks.<lang>.js      (for every language in required + optional)
  - xvirt-client/src/i18n/tasks.meta.js        (kind -> object type / params / deprecated)

Usage:
  python3 errcodes/gen_tasks.py                  # validate only
  python3 errcodes/gen_tasks.py --write          # validate & write into present sub-repos
  python3 errcodes/gen_tasks.py --check          # validate & fail if generated files drifted
  python3 errcodes/gen_tasks.py --write --only ferrovirt   # limit to one sub-repo (repeatable)
  python3 errcodes/gen_tasks.py --scan ferrovirt # warn about registered kinds not found in code
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_TASKS = HERE / "tasks.toml"
DEFAULT_LANG_REGISTRY = HERE / "registry.toml"

# Same placeholder syntax as error-code templates: {name} or {name:enum_type}.
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::([a-zA-Z_][a-zA-Z0-9_]*))?\}")
CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")
KIND_RE = re.compile(r"^[a-z][A-Za-z0-9]*$")
PARAM_RE = re.compile(r"^[a-z][a-z0-9_]*$")

OBJECT_TYPES = {
    "vm",
    "vm_snapshot",
    "host",
    "cluster",
    "datacenter",
    "network",
    "datastore",
    "petrel",
    "memtier_profile",
    "system",
}
MAX_PARAMS = 3
# Template width without parameters: ASCII = 1, CJK full-width = 2
# (i.e. 32 characters in English, 16 characters in Chinese/Japanese/Korean).
MAX_WIDTH = 32


class ValidationError(Exception):
    pass


def display_width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def template_width(tpl: str) -> int:
    return display_width(PLACEHOLDER_RE.sub("", tpl).strip())


def load_languages(lang_registry: Path) -> tuple[list[str], list[str], str]:
    with open(lang_registry, "rb") as f:
        data = tomllib.load(f)
    cfg = data.get("languages") or {}
    required = list(cfg.get("required") or [])
    optional = list(cfg.get("optional") or [])
    fallback = str(cfg.get("fallback") or "en")
    if "en" not in required:
        raise ValidationError(f"{lang_registry.name}: [languages].required must include 'en'")
    if fallback not in required:
        raise ValidationError(f"{lang_registry.name}: [languages].fallback={fallback!r} must be in required")
    return required, optional, fallback


def load_and_validate(tasks_path: Path, lang_registry: Path) -> dict[str, Any]:
    required, optional, fallback = load_languages(lang_registry)
    all_langs = required + [l for l in optional if l not in required]

    with open(tasks_path, "rb") as f:
        data = tomllib.load(f)

    unknown = data.get("unknown") or {}
    for lang in required:
        if not isinstance(unknown.get(lang), str) or not unknown[lang].strip():
            raise ValidationError(f"[unknown] missing required language {lang!r}")

    seen: set[str] = set()
    tasks: list[dict[str, Any]] = []
    for entry in data.get("task") or []:
        kind = str(entry.get("kind") or "")
        where = f"task {kind!r}"
        if not KIND_RE.match(kind):
            raise ValidationError(f"{where}: kind must be lowerCamelCase ASCII")
        if kind in seen:
            raise ValidationError(f"{where}: duplicate kind")
        seen.add(kind)

        obj = str(entry.get("object") or "")
        if obj not in OBJECT_TYPES:
            raise ValidationError(f"{where}: object {obj!r} not one of {sorted(OBJECT_TYPES)}")

        params = entry.get("params")
        if not isinstance(params, list):
            raise ValidationError(f"{where}: params must be a list (may be empty)")
        params = [str(p) for p in params]
        if len(params) > MAX_PARAMS:
            raise ValidationError(f"{where}: at most {MAX_PARAMS} params, got {len(params)}")
        if len(set(params)) != len(params):
            raise ValidationError(f"{where}: duplicate params {params}")
        for p in params:
            if not PARAM_RE.match(p):
                raise ValidationError(f"{where}: invalid param name {p!r}")

        deprecated = entry.get("deprecated", False)
        if not isinstance(deprecated, bool):
            raise ValidationError(f"{where}: deprecated must be true/false")

        for lang in required:
            if not isinstance(entry.get(lang), str) or not entry[lang].strip():
                raise ValidationError(f"{where}: missing required language {lang!r}")
        if CJK_RE.search(entry["en"]):
            raise ValidationError(f"{where}: English template contains CJK characters: {entry['en']!r}")

        templates: dict[str, str] = {}
        for lang in all_langs:
            tpl = entry.get(lang)
            if tpl is None:
                continue
            if not isinstance(tpl, str) or not tpl.strip():
                raise ValidationError(f"{where}: language {lang!r} template is empty")
            used = [m.group(1) for m in PLACEHOLDER_RE.finditer(tpl)]
            if sorted(used) != sorted(params):
                raise ValidationError(
                    f"{where}: language {lang!r} placeholders {sorted(used)} "
                    f"do not match params {sorted(params)}"
                )
            w = template_width(tpl)
            if w > MAX_WIDTH:
                raise ValidationError(
                    f"{where}: language {lang!r} template too long "
                    f"(width {w} > {MAX_WIDTH} without params): {tpl!r}"
                )
            templates[lang] = tpl

        tasks.append({
            "kind": kind,
            "object": obj,
            "params": params,
            "deprecated": deprecated,
            "templates": templates,
        })

    if not tasks:
        raise ValidationError("no [[task]] entries")

    return {
        "required": required,
        "optional": optional,
        "all_langs": all_langs,
        "fallback": fallback,
        "unknown": {l: unknown[l] for l in all_langs if l in unknown},
        "tasks": tasks,
    }


# ────────────────────────────── Rust ──────────────────────────────

def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def variant_name(kind: str) -> str:
    return kind[0].upper() + kind[1:]


def render_rust(reg: dict[str, Any]) -> str:
    tasks = reg["tasks"]
    langs = reg["all_langs"]
    fb = reg["fallback"]
    L: list[str] = [
        "// @generated by ferrostack/errcodes/gen_tasks.py from errcodes/tasks.toml — DO NOT EDIT.",
        "//! Task kinds and their display-name templates (docs/task-name-design.md).",
        "#![allow(dead_code)]",
        "",
        "use std::collections::BTreeMap;",
        "",
        f"pub const LANGUAGES: &[&str] = &[{', '.join(_q(l) for l in langs)}];",
        f"pub const FALLBACK_LANG: &str = {_q(fb)};",
        "",
        "/// Every task kind ferrovirt may create. `as_str()` is what goes into `task.kind`.",
        "#[repr(usize)]",
        "#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]",
        "pub enum TaskKind {",
    ]
    for t in tasks:
        if t["deprecated"]:
            L.append("    /// Deprecated: kept only to display historical tasks.")
        L.append(f"    {variant_name(t['kind'])},")
    L += [
        "}",
        "",
        "struct TaskMeta {",
        "    kind: &'static str,",
        "    object_type: &'static str,",
        "    params: &'static [&'static str],",
        "    deprecated: bool,",
        "    templates: &'static [(&'static str, &'static str)],",
        "}",
        "",
        "const META: &[TaskMeta] = &[",
    ]
    for t in tasks:
        ps = ", ".join(_q(p) for p in t["params"])
        tpls = ", ".join(
            f"({_q(lang)}, {_q(t['templates'][lang])})"
            for lang in langs
            if lang in t["templates"]
        )
        dep_lit = "true" if t["deprecated"] else "false"
        L.append(
            f"    TaskMeta {{ kind: {_q(t['kind'])}, object_type: {_q(t['object'])}, "
            f"params: &[{ps}], deprecated: {dep_lit}, templates: &[{tpls}] }},"
        )
    L += ["];", "", "impl TaskKind {", "    pub const ALL: &'static [TaskKind] = &["]
    for t in tasks:
        L.append(f"        TaskKind::{variant_name(t['kind'])},")
    L += [
        "    ];",
        "",
        "    pub const fn as_str(self) -> &'static str {",
        "        META[self as usize].kind",
        "    }",
        "",
        "    /// Primary object type (the `object_type` argument of `TaskManager::create`).",
        "    pub const fn object_type(self) -> &'static str {",
        "        META[self as usize].object_type",
        "    }",
        "",
        "    /// Parameter names the name template expects in `name_params`.",
        "    pub const fn params(self) -> &'static [&'static str] {",
        "        META[self as usize].params",
        "    }",
        "",
        "    pub const fn deprecated(self) -> bool {",
        "        META[self as usize].deprecated",
        "    }",
        "",
        "    pub fn from_kind(s: &str) -> Option<Self> {",
        "        Self::ALL.iter().copied().find(|k| k.as_str() == s)",
        "    }",
        "",
        "    /// Name template in exactly `lang` (no fallback).",
        "    pub fn template(self, lang: &str) -> Option<&'static str> {",
        "        META[self as usize]",
        "            .templates",
        "            .iter()",
        "            .find(|(l, _)| *l == lang)",
        "            .map(|(_, tpl)| *tpl)",
        "    }",
        "}",
        "",
          "impl std::fmt::Display for TaskKind {",
          "    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {",
          "        f.write_str(self.as_str())",
          "    }", "}", "",
          "/// Generic name for tasks with no or unknown kind.",
          "pub fn unknown_name(lang: &str) -> &'static str {",
          "    match lang {"]
    for lang in langs:
        if lang in reg["unknown"]:
            L.append(f"        {_q(lang)} => {_q(reg['unknown'][lang])},")
    L += [f"        _ => {_q(reg['unknown'][fb])},", "    }", "}", "",
          "/// Pick a supported language from an `Accept-Language` header value",
          "/// (first supported primary subtag in the order given; otherwise the fallback).",
          "pub fn pick_lang(accept_language: &str) -> &'static str {",
          "    for part in accept_language.split(',') {",
          "        let tag = part.split(';').next().unwrap_or(\"\").trim();",
          "        let primary = tag.split(['-', '_']).next().unwrap_or(\"\").to_ascii_lowercase();",
          "        if let Some(l) = LANGUAGES.iter().find(|l| **l == primary) {",
          "            return l;",
          "        }",
          "    }",
          "    FALLBACK_LANG",
          "}", "",
          "/// Fill `{param}` / `{param:enum}` placeholders. Missing params are left as-is.",
          "pub fn fill(tpl: &str, params: &BTreeMap<String, String>) -> String {",
          "    let mut out = String::with_capacity(tpl.len() + 16);",
          "    let mut rest = tpl;",
          "    while let Some(start) = rest.find('{') {",
          "        out.push_str(&rest[..start]);",
          "        let after = &rest[start + 1..];",
          "        match after.find('}') {",
          "            Some(end) => {",
          "                let inner = &after[..end];",
          "                let name = inner.split(':').next().unwrap_or(inner);",
          "                match params.get(name) {",
          "                    Some(v) => out.push_str(v),",
          "                    None => {",
          "                        out.push('{');",
          "                        out.push_str(inner);",
          "                        out.push('}');",
          "                    }",
          "                }",
          "                rest = &after[end + 1..];",
          "            }",
          "            None => {",
          "                out.push_str(&rest[start..]);",
          "                rest = \"\";",
          "            }",
          "        }",
          "    }",
          "    out.push_str(rest);",
          "    out",
          "}", "",
          "/// Render a task name in `lang`, falling back to the fallback language.",
          "pub fn render(kind: TaskKind, lang: &str, params: &BTreeMap<String, String>) -> String {",
          "    let tpl = kind",
          "        .template(lang)",
          "        .or_else(|| kind.template(FALLBACK_LANG))",
          "        .unwrap_or(kind.as_str());",
          "    fill(tpl, params)",
          "}", "",
          "/// Render from the raw `task.kind` column; unknown kinds get the generic name.",
          "pub fn render_kind(kind: Option<&str>, lang: &str, params: &BTreeMap<String, String>) -> String {",
          "    match kind.and_then(TaskKind::from_kind) {",
          "        Some(k) => render(k, lang, params),",
          "        None => unknown_name(lang).to_string(),",
          "    }",
          "}", "",
          "#[cfg(test)]",
          "mod tests {",
          "    use super::*;",
          "",
          "    #[test]",
          "    fn kinds_roundtrip_and_have_fallback_template() {",
          "        for k in TaskKind::ALL {",
          "            assert_eq!(TaskKind::from_kind(k.as_str()), Some(*k));",
          "            assert!(k.template(FALLBACK_LANG).is_some(), \"{k} has no fallback template\");",
          "        }",
          "    }",
          "",
          "    #[test]",
          "    fn fill_keeps_missing_params() {",
          "        let mut p = BTreeMap::new();",
          "        p.insert(\"vm\".to_string(), \"web-01\".to_string());",
          "        assert_eq!(fill(\"Move {vm} to {host}\", &p), \"Move web-01 to {host}\");",
          "        assert_eq!(fill(\"{vm:vm_state} x\", &p), \"web-01 x\");",
          "        assert_eq!(fill(\"broken {vm\", &p), \"broken {vm\");",
          "    }",
          "",
          "    #[test]",
          "    fn pick_lang_parses_accept_language() {",
          "        assert_eq!(pick_lang(\"ja-JP,ja;q=0.9,en;q=0.8\"), \"ja\");",
          "        assert_eq!(pick_lang(\"fr-FR, ko;q=0.5\"), \"ko\");",
          "        assert_eq!(pick_lang(\"\"), FALLBACK_LANG);",
          "        assert_eq!(pick_lang(\"de\"), FALLBACK_LANG);",
          "    }",
          "",
          "    #[test]",
          "    fn render_kind_unknown_falls_back_to_generic_name() {",
          "        let p = BTreeMap::new();",
          "        assert_eq!(render_kind(None, \"en\", &p), unknown_name(\"en\"));",
          "        assert_eq!(render_kind(Some(\"noSuchKind\"), \"en\", &p), unknown_name(\"en\"));",
          "    }",
          "}",
          ""]
    return "\n".join(L)


# ────────────────────────────── JS ──────────────────────────────

def render_js_lang(reg: dict[str, Any], lang: str) -> str:
    fb = reg["fallback"]
    entries: dict[str, str] = {"task.unknown": reg["unknown"].get(lang) or reg["unknown"][fb]}
    for t in reg["tasks"]:
        entries[f"task.{t['kind']}"] = t["templates"].get(lang) or t["templates"][fb]
    lines = [
        f"// @generated by ferrostack/errcodes/gen_tasks.py from errcodes/tasks.toml ({lang}) — DO NOT EDIT.",
        "export default {",
    ]
    for k in sorted(entries):
        lines.append(f"  {json.dumps(k)}: {json.dumps(entries[k], ensure_ascii=False)},")
    lines += ["};", ""]
    return "\n".join(lines)


def render_js_meta(reg: dict[str, Any]) -> str:
    lines = [
        "// @generated by ferrostack/errcodes/gen_tasks.py from errcodes/tasks.toml — DO NOT EDIT.",
        f"export const LANGUAGES = {json.dumps(reg['all_langs'])};",
        f"export const FALLBACK_LANG = {json.dumps(reg['fallback'])};",
        "",
        "/** kind -> { object, params, deprecated } */",
        "export const TASK_KINDS = {",
    ]
    for t in reg["tasks"]:
        meta = {"object": t["object"], "params": t["params"], "deprecated": t["deprecated"]}
        lines.append(f"  {t['kind']}: {json.dumps(meta)},")
    lines += ["};", "", "export default TASK_KINDS;", ""]
    return "\n".join(lines)


def build_outputs(reg: dict[str, Any], root: Path) -> list[tuple[Path, str]]:
    outs: list[tuple[Path, str]] = [(root / "ferrovirt/src/task_kinds.rs", render_rust(reg))]
    for lang in reg["all_langs"]:
        outs.append((root / f"xvirt-client/src/i18n/tasks.{lang}.js", render_js_lang(reg, lang)))
    outs.append((root / "xvirt-client/src/i18n/tasks.meta.js", render_js_meta(reg)))
    return outs


# ────────────────────────────── scan ──────────────────────────────

def scan_unused(reg: dict[str, Any], repo_dir: Path) -> list[str]:
    """Registered, non-deprecated kinds used nowhere in repo_dir/src
    (neither as `TaskKind::<Variant>` nor as a `"kind"` string literal)."""
    text = ""
    for p in sorted((repo_dir / "src").rglob("*.rs")):
        if p.name == "task_kinds.rs":
            continue
        text += p.read_text(encoding="utf-8", errors="replace")
    return [t["kind"] for t in reg["tasks"]
            if not t["deprecated"]
            and f'"{t["kind"]}"' not in text
            and not re.search(rf"\bTaskKind::{variant_name(t['kind'])}\b", text)]


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate tasks.toml and generate task-name artifacts.")
    ap.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    ap.add_argument("--languages", type=Path, default=DEFAULT_LANG_REGISTRY,
                    help="registry providing the shared [languages] table")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", action="append", default=None, metavar="REPO",
                    help="limit --write/--check to these sub-repos (e.g. ferrovirt); repeatable")
    ap.add_argument("--scan", type=Path, default=None,
                    help="warn about registered kinds not used in <repo>/src (e.g. ferrovirt)")
    args = ap.parse_args()

    try:
        reg = load_and_validate(args.tasks, args.languages)
    except ValidationError as e:
        print(f"VALIDATION FAILED: {e}", file=sys.stderr)
        return 1
    print(f"Task registry OK: {len(reg['tasks'])} kinds, languages={reg['all_langs']}")

    if args.scan is not None:
        repo = args.scan if args.scan.is_absolute() else args.root / args.scan
        for k in scan_unused(reg, repo):
            print(f"WARN  kind {k!r} not found in {repo}/src (mark deprecated if no longer created)",
                  file=sys.stderr)

    if not args.write and not args.check:
        return 0

    drifts = 0
    checked = 0
    for path, content in build_outputs(reg, args.root):
        rel = path.relative_to(args.root)
        if args.only and rel.parts[0] not in args.only:
            continue
        if not (args.root / rel.parts[0]).is_dir():
            print(f"SKIP  {rel} (repo not present)")
            continue
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            print(f"WRITE {rel}")
        else:
            checked += 1
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                drifts += 1
                print(f"DRIFT {rel}", file=sys.stderr)
            else:
                print(f"OK    {rel}")
    if args.check:
        if checked == 0:
            print("ERROR: no target repositories found to check", file=sys.stderr)
            return 1
        if drifts:
            print(f"ERROR: {drifts} generated file(s) out of date; run "
                  "`python3 errcodes/gen_tasks.py --write`", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

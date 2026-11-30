#!/usr/bin/env python3
"""Unified error code validator and cross-component code generator.

Reads `errcodes/registry.toml` (single source of truth, docs/error-code-design.md v0.3)
and generates committed artifacts for:
  - legatus/crates/legatus-core/src/errcodes.rs
  - ferrovirt/src/errcodes.rs
  - ferrovirt/src/errcodes.en.json
  - lictor/lictor/errcodes.py
  - xvirt-client/src/i18n/errcodes.<lang>.js  (for every language in required + optional)

Usage:
  python3 errcodes/gen.py --write               # Validate & write all available sub-repos
  python3 errcodes/gen.py --check               # Validate registry & check all sub-repos match
  python3 errcodes/gen.py --validate-only       # Validate registry.toml only
  python3 errcodes/gen.py --check-diff <repo>   # C7 guard: warn/fail on CJK detail or new uncoded operation()
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = Path(__file__).resolve().parent / "registry.toml"

PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::([a-zA-Z_][a-zA-Z0-9_]*))?\}")
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
IDENT_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ValidationError(Exception):
    pass


def load_and_validate(registry_path: Path) -> dict[str, Any]:
    with open(registry_path, "rb") as f:
        data = tomllib.load(f)

    langs_cfg = data.get("languages") or {}
    required: list[str] = list(langs_cfg.get("required") or [])
    optional: list[str] = list(langs_cfg.get("optional") or [])
    fallback_lang: str = str(langs_cfg.get("fallback") or "en")
    all_langs = required + [l for l in optional if l not in required]

    if not required or "en" not in required:
        raise ValidationError("[languages].required must include 'en'")
    if fallback_lang not in required:
        raise ValidationError(f"[languages].fallback={fallback_lang!r} must be in required")

    categories: dict[int, dict[str, Any]] = {}
    for cat in data.get("category") or []:
        cid = int(cat["id"])
        if not (1 <= cid <= 9):
            raise ValidationError(f"category id out of range 1..9: {cid}")
        if cid in categories:
            raise ValidationError(f"duplicate category id: {cid}")
        for lang in required:
            if not cat.get(lang):
                raise ValidationError(f"category {cid} missing required language {lang!r}")
        if CJK_RE.search(cat["en"]):
            raise ValidationError(f"category {cid} English template contains CJK characters")
        categories[cid] = cat
    if set(categories.keys()) != set(range(1, 10)):
        raise ValidationError(f"categories must cover 1..9 exactly, got {sorted(categories.keys())}")

    modules: dict[int, dict[str, Any]] = {}
    for mod in data.get("module") or []:
        mid = int(mod["id"])
        if not (10 <= mid <= 99):
            raise ValidationError(f"module id out of range 10..99: {mid}")
        if mid in modules:
            raise ValidationError(f"duplicate module id: {mid}")
        for lang in required:
            if not mod.get(lang):
                raise ValidationError(f"module {mid} missing required language {lang!r}")
        modules[mid] = mod

    submodules: dict[tuple[int, int], dict[str, Any]] = {}
    for sub in data.get("submodule") or []:
        mid = int(sub["module"])
        sid = int(sub["id"])
        if mid not in modules:
            raise ValidationError(f"submodule ({mid}, {sid}) references unknown module {mid}")
        if not (0 <= sid <= 99):
            raise ValidationError(f"submodule id out of range 0..99: {sid}")
        if (mid, sid) in submodules:
            raise ValidationError(f"duplicate submodule ({mid}, {sid})")
        for lang in required:
            if not sub.get(lang):
                raise ValidationError(f"submodule ({mid}, {sid}) missing required language {lang!r}")
        submodules[(mid, sid)] = sub

    # Validate explicit concrete codes
    seen_codes: set[int] = set()
    seen_names: set[str] = set()
    concrete_codes: list[dict[str, Any]] = []
    for entry in data.get("code") or []:
        c = int(entry["code"])
        name = str(entry["name"])
        params = list(entry.get("params") or [])
        if not (10_000_000 <= c <= 99_999_999):
            raise ValidationError(f"code {c} ({name}) must be 8 digits (10000000..99999999)")
        if c in seen_codes:
            raise ValidationError(f"duplicate code {c}")
        if not IDENT_RE.match(name):
            raise ValidationError(f"invalid constant name {name!r} for code {c}")
        if name in seen_names:
            raise ValidationError(f"duplicate constant name {name!r}")
        mm = c // 1_000_000
        ss = (c // 10_000) % 100
        k = (c // 1_000) % 10
        nnn = c % 1_000
        if mm not in modules:
            raise ValidationError(f"code {c} ({name}) uses undefined module {mm}")
        if (mm, ss) not in submodules:
            raise ValidationError(f"code {c} ({name}) uses undefined submodule ({mm}, {ss:02d})")
        if k not in categories:
            raise ValidationError(f"code {c} ({name}) uses invalid category {k}")
        if nnn == 0:
            raise ValidationError(f"code {c} ({name}) uses sequence 000 which is reserved for auto-generated fallbacks")
        if len(params) != len(set(params)):
            raise ValidationError(f"code {c} ({name}) has duplicate params: {params}")

        param_set = set(params)
        for lang in required:
            tpl = entry.get(lang)
            if not isinstance(tpl, str) or not tpl.strip():
                raise ValidationError(f"code {c} ({name}) missing required language {lang!r}")
        if CJK_RE.search(entry["en"]):
            raise ValidationError(f"code {c} ({name}) English template contains CJK characters: {entry['en']!r}")

        for lang in all_langs:
            tpl = entry.get(lang)
            if tpl is None:
                continue
            used = {m.group(1) for m in PLACEHOLDER_RE.finditer(tpl)}
            if used != param_set:
                raise ValidationError(
                    f"code {c} ({name}) language {lang!r} placeholders {sorted(used)} "
                    f"do not match declared params {sorted(param_set)}"
                )

        seen_codes.add(c)
        seen_names.add(name)
        concrete_codes.append({
            "code": c,
            "name": name,
            "params": params,
            "templates": {lang: entry[lang] for lang in all_langs if lang in entry},
        })

    # Generate deterministic fallback codes MM SS K 000 for every (module, submodule) x category
    fallback_codes: list[dict[str, Any]] = []
    for (mid, sid) in sorted(submodules.keys()):
        mod = modules[mid]
        sub = submodules[(mid, sid)]
        for cid in sorted(categories.keys()):
            cat = categories[cid]
            code_num = mid * 1_000_000 + sid * 10_000 + cid * 1_000
            templates: dict[str, str] = {}
            for lang in all_langs:
                m_lbl = mod.get(lang) or mod[fallback_lang]
                s_lbl = sub.get(lang) or sub[fallback_lang]
                scope = m_lbl if sid == 0 else f"{m_lbl} / {s_lbl}"
                c_tpl = cat.get(lang) or cat[fallback_lang]
                templates[lang] = c_tpl.replace("{scope}", scope)
            fallback_codes.append({
                "code": code_num,
                "module": mid,
                "submodule": sid,
                "category": cid,
                "templates": templates,
            })

    concrete_codes.sort(key=lambda x: x["code"])
    return {
        "required": required,
        "optional": optional,
        "all_langs": all_langs,
        "fallback_lang": fallback_lang,
        "categories": categories,
        "modules": modules,
        "submodules": submodules,
        "concrete_codes": concrete_codes,
        "fallback_codes": fallback_codes,
    }


def _rust_escape(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def render_rust(reg: dict[str, Any], *, with_en_renderer: bool) -> str:
    lines: list[str] = [
        "// @generated by ferrostack/errcodes/gen.py from errcodes/registry.toml — DO NOT EDIT.",
        "#![allow(dead_code)]",
        "",
        "use std::collections::BTreeMap;",
        "use std::fmt;",
        "",
        "use serde::{Deserialize, Serialize};",
        "",
        "/// 8-digit unified error code: `MM SS K NNN` (docs/error-code-design.md v0.3).",
        "#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]",
        "#[serde(transparent)]",
        "pub struct ErrCode(pub u32);",
        "",
        "/// Error category (the 6th decimal digit `K`, 1..=9).",
        "#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]",
        "#[repr(u8)]",
        "pub enum ErrCategory {",
        "    BadArgs = 1,",
        "    NotFound = 2,",
        "    Conflict = 3,",
        "    ResourceExhausted = 4,",
        "    Timeout = 5,",
        "    Canceled = 6,",
        "    External = 7,",
        "    Internal = 8,",
        "    Unsupported = 9,",
        "}",
        "",
        "impl ErrCategory {",
        "    pub const fn from_digit(d: u32) -> Self {",
        "        match d {",
        "            1 => Self::BadArgs,",
        "            2 => Self::NotFound,",
        "            3 => Self::Conflict,",
        "            4 => Self::ResourceExhausted,",
        "            5 => Self::Timeout,",
        "            6 => Self::Canceled,",
        "            7 => Self::External,",
        "            8 => Self::Internal,",
        "            9 => Self::Unsupported,",
        "            _ => Self::Internal,",
        "        }",
        "    }",
        "",
        "    pub const fn http_status_u16(self) -> u16 {",
        "        match self {",
        "            Self::BadArgs => 400,",
        "            Self::NotFound => 404,",
        "            Self::Conflict => 409,",
        "            Self::ResourceExhausted => 409,",
        "            Self::Timeout => 504,",
        "            Self::Canceled => 409,",
        "            Self::External => 502,",
        "            Self::Internal => 500,",
        "            Self::Unsupported => 501,",
        "        }",
        "    }",
        "",
        "    pub const fn legacy_kind(self) -> &'static str {",
        "        match self {",
        "            Self::BadArgs => \"E_BAD_ARGS\",",
        "            Self::NotFound => \"E_NOT_FOUND\",",
        "            Self::Conflict => \"E_CONFLICT\",",
        "            Self::ResourceExhausted => \"E_BUSY\",",
        "            Self::Timeout => \"E_TIMEOUT\",",
        "            Self::Canceled => \"E_CANCELED\",",
        "            Self::External => \"E_EXTERNAL\",",
        "            Self::Internal => \"E_INTERNAL\",",
        "            Self::Unsupported => \"E_UNSUPPORTED\",",
        "        }",
        "    }",
        "",
        "    pub const fn legacy_task_code(self) -> i32 {",
        "        match self {",
        "            Self::BadArgs => 40001,",
        "            Self::NotFound => 40401,",
        "            Self::Conflict | Self::ResourceExhausted => 40901,",
        "            Self::Timeout => 50401,",
        "            Self::Canceled => 49901,",
        "            Self::External => 50201,",
        "            Self::Internal => 50001,",
        "            Self::Unsupported => 50101,",
        "        }",
        "    }",
        "}",
        "",
        "impl ErrCode {",
        "    pub const fn raw(self) -> u32 { self.0 }",
        "    pub const fn as_i32(self) -> i32 { self.0 as i32 }",
        "    pub const fn as_i64(self) -> i64 { self.0 as i64 }",
        "    pub const fn is_valid(self) -> bool { self.0 >= 10_000_000 && self.0 <= 99_999_999 }",
        "    pub const fn module(self) -> u8 { ((self.0 / 1_000_000) % 100) as u8 }",
        "    pub const fn submodule(self) -> u8 { ((self.0 / 10_000) % 100) as u8 }",
        "    pub const fn category(self) -> ErrCategory { ErrCategory::from_digit((self.0 / 1_000) % 10) }",
        "    pub const fn seq(self) -> u16 { (self.0 % 1_000) as u16 }",
        "    pub const fn is_fallback(self) -> bool { self.seq() == 0 }",
        "    pub const fn is_canceled(self) -> bool { matches!(self.category(), ErrCategory::Canceled) }",
        "    pub const fn is_timeout(self) -> bool { matches!(self.category(), ErrCategory::Timeout) }",
        "    pub const fn http_status_u16(self) -> u16 { self.category().http_status_u16() }",
        "    pub const fn legacy_kind(self) -> &'static str { self.category().legacy_kind() }",
        "    pub const fn legacy_task_code(self) -> i32 { self.category().legacy_task_code() }",
        "",
        "    /// Build an unclassified fallback code `MM SS K 000`.",
        "    pub const fn fallback(module: u8, submodule: u8, cat: ErrCategory) -> Self {",
        "        let m = if module >= 10 && module <= 99 { module as u32 } else { 10 };",
        "        let s = if submodule <= 99 { submodule as u32 } else { 0 };",
        "        ErrCode(m * 1_000_000 + s * 10_000 + (cat as u32) * 1_000)",
        "    }",
        "}",
        "",
        "impl fmt::Display for ErrCode {",
        "    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {",
        "        write!(f, \"{}\", self.0)",
        "    }",
        "}",
        "",
        "/// Module + submodule pair for fallback classification (C3).",
        "#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]",
        "pub struct ErrScope {",
        "    pub module: u8,",
        "    pub submodule: u8,",
        "}",
        "",
        "impl ErrScope {",
        "    pub const fn new(module: u8, submodule: u8) -> Self { Self { module, submodule } }",
        "    pub const fn fallback(self, cat: ErrCategory) -> ErrCode {",
        "        ErrCode::fallback(self.module, self.submodule, cat)",
        "    }",
        "}",
        "",
        "/// Structured wire/storage error carrying code, params, origin, detail and cause chain (max depth 3).",
        "#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]",
        "pub struct ErrInfo {",
        "    pub code: ErrCode,",
        "    #[serde(default, skip_serializing_if = \"BTreeMap::is_empty\")]",
        "    pub params: BTreeMap<String, String>,",
        "    #[serde(default, skip_serializing_if = \"String::is_empty\")]",
        "    pub origin: String,",
        "    #[serde(default, skip_serializing_if = \"String::is_empty\")]",
        "    pub detail: String,",
        "    #[serde(default, skip_serializing_if = \"Option::is_none\")]",
        "    pub cause: Option<Box<ErrInfo>>,",
        "}",
        "",
        "pub const MAX_CAUSE_DEPTH: usize = 3;",
        "",
        "impl ErrInfo {",
        "    pub fn new(code: ErrCode, origin: impl Into<String>) -> Self {",
        "        Self {",
        "            code,",
        "            params: BTreeMap::new(),",
        "            origin: origin.into(),",
        "            detail: String::new(),",
        "            cause: None,",
        "        }",
        "    }",
        "",
        "    pub fn param(mut self, k: impl Into<String>, v: impl ToString) -> Self {",
        "        self.params.insert(k.into(), v.to_string());",
        "        self",
        "    }",
        "",
        "    pub fn detail(mut self, d: impl Into<String>) -> Self {",
        "        self.detail = d.into();",
        "        self",
        "    }",
        "",
        "    pub fn caused_by(mut self, cause: ErrInfo) -> Self {",
        "        self.cause = Some(Box::new(cause.truncate_depth(MAX_CAUSE_DEPTH.saturating_sub(2))));",
        "        self",
        "    }",
        "",
        "    pub fn truncate_depth(mut self, remaining: usize) -> Self {",
        "        if remaining == 0 {",
        "            self.cause = None;",
        "        } else if let Some(c) = self.cause {",
        "            self.cause = Some(Box::new(c.truncate_depth(remaining - 1)));",
        "        }",
        "        self",
        "    }",
        "",
        "    /// Returns true if this error or any error in its cause chain has category Canceled (6).",
        "    pub fn has_canceled(&self) -> bool {",
        "        if self.code.is_canceled() { return true; }",
        "        self.cause.as_deref().map(|c| c.has_canceled()).unwrap_or(false)",
        "    }",
        "",
        "    /// Returns true if this error or any error in its cause chain has category Timeout (5).",
        "    pub fn has_timeout(&self) -> bool {",
        "        if self.code.is_timeout() { return true; }",
        "        self.cause.as_deref().map(|c| c.has_timeout()).unwrap_or(false)",
        "    }",
        "}",
        "",
        "pub mod scopes {",
        "    use super::ErrScope;",
    ]
    for (mid, sid), sub in sorted(reg["submodules"].items()):
        mod = reg["modules"][mid]
        cname = f"{mod['name']}_{sub['name']}".upper()
        lines.append(f"    pub const {cname}: ErrScope = ErrScope::new({mid}, {sid});")
    lines.append("}")
    lines.append("")
    lines.append("pub mod codes {")
    lines.append("    use super::ErrCode;")
    for c in reg["concrete_codes"]:
        lines.append(f"    pub const {c['name']}: ErrCode = ErrCode({c['code']});")
    lines.append("}")
    lines.append("")
    lines.append("/// Declared template parameter names for each concrete error code.")
    lines.append("pub fn params_of(code: ErrCode) -> &'static [&'static str] {")
    lines.append("    match code.0 {")
    for c in reg["concrete_codes"]:
        if c["params"]:
            ps = ", ".join(_rust_escape(p) for p in c["params"])
            lines.append(f"        {c['code']} => &[{ps}],")
    lines.append("        _ => &[],")
    lines.append("    }")
    lines.append("}")

    if with_en_renderer:
        lines.extend([
            "",
            "const EN_TEMPLATES_JSON: &str = include_str!(\"errcodes.en.json\");",
            "",
            "fn en_templates() -> &'static BTreeMap<String, String> {",
            "    static MAP: std::sync::OnceLock<BTreeMap<String, String>> = std::sync::OnceLock::new();",
            "    MAP.get_or_init(|| serde_json::from_str(EN_TEMPLATES_JSON).unwrap_or_default())",
            "}",
            "",
            "/// Render an error code + params using the English template (for task.message & logs).",
            "pub fn render_en(code: ErrCode, params: &BTreeMap<String, String>) -> Option<String> {",
            "    let key = code.0.to_string();",
            "    let tpl = en_templates().get(&key)?;",
            "    let mut out = tpl.clone();",
            "    for (k, v) in params {",
            "        let needle = format!(\"{{{k}}}\");",
            "        if out.contains(&needle) {",
            "            out = out.replace(&needle, v);",
            "        }",
            "    }",
            "    Some(out)",
            "}",
            "",
            "/// Render a full ErrInfo (including cause chain) in English.",
            "pub fn render_info_en(info: &ErrInfo) -> String {",
            "    let mut head = render_en(info.code, &info.params).unwrap_or_else(|| {",
            "        if !info.detail.is_empty() {",
            "            info.detail.clone()",
            "        } else {",
            "            format!(\"error {}\", info.code)",
            "        }",
            "    });",
            "    if info.code.is_fallback() && !info.detail.is_empty() && !head.contains(&info.detail) {",
            "        head = format!(\"{head}: {}\", info.detail);",
            "    }",
            "    if let Some(cause) = &info.cause {",
            "        let c_txt = render_info_en(cause);",
            "        if !c_txt.is_empty() && c_txt != head {",
            "            return format!(\"{head}. Cause: {c_txt}\");",
            "        }",
            "    }",
            "    head",
            "}",
        ])

    lines.append("")
    return "\n".join(lines)


def render_en_json(reg: dict[str, Any]) -> str:
    mp: dict[str, str] = {}
    for fb in reg["fallback_codes"]:
        mp[str(fb["code"])] = fb["templates"]["en"]
    for c in reg["concrete_codes"]:
        mp[str(c["code"])] = c["templates"]["en"]
    return json.dumps(mp, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def render_python(reg: dict[str, Any]) -> str:
    lines: list[str] = [
        '"""@generated by ferrostack/errcodes/gen.py from errcodes/registry.toml — DO NOT EDIT."""',
        "",
        "from __future__ import annotations",
        "",
        "from enum import IntEnum",
        "from typing import Any, Dict, Optional",
        "",
        "",
        "class Category(IntEnum):",
        "    BAD_ARGS = 1",
        "    NOT_FOUND = 2",
        "    CONFLICT = 3",
        "    RESOURCE_EXHAUSTED = 4",
        "    TIMEOUT = 5",
        "    CANCELED = 6",
        "    EXTERNAL = 7",
        "    INTERNAL = 8",
        "    UNSUPPORTED = 9",
        "",
        "",
        "def is_valid_code(code: Any) -> bool:",
        "    return isinstance(code, int) and not isinstance(code, bool) and 10_000_000 <= code <= 99_999_999",
        "",
        "",
        "def category_of(code: int) -> Category:",
        "    d = (int(code) // 1000) % 10",
        "    try:",
        "        return Category(d)",
        "    except ValueError:",
        "        return Category.INTERNAL",
        "",
        "",
        "def fallback_code(module: int, submodule: int, category: Category) -> int:",
        "    m = module if 10 <= module <= 99 else 10",
        "    s = submodule if 0 <= submodule <= 99 else 0",
        "    return m * 1_000_000 + s * 10_000 + int(category) * 1_000",
        "",
        "",
        "def fail(",
        "    code: int,",
        "    params: Optional[Dict[str, Any]] = None,",
        "    detail: str = \"\",",
        "    origin: str = \"lictor\",",
        "    cause: Optional[Dict[str, Any]] = None,",
        "):",
        "    \"\"\"Build a structured handler failure tuple `(1, None, dict)` understood by OperationScheduler.\"\"\"",
        "    payload: Dict[str, Any] = {",
        "        \"code\": int(code),",
        "        \"params\": {str(k): str(v) for k, v in (params or {}).items()},",
        "        \"origin\": origin,",
        "        \"detail\": str(detail or \"\"),",
        "    }",
        "    if cause is not None:",
        "        payload[\"cause\"] = cause",
        "    return (1, None, payload)",
        "",
        "",
        "# Concrete 8-digit error codes",
    ]
    for c in reg["concrete_codes"]:
        lines.append(f"{c['name']} = {c['code']}")
    lines.append("")
    lines.append("PARAMS_OF: Dict[int, tuple[str, ...]] = {")
    for c in reg["concrete_codes"]:
        if c["params"]:
            ps = ", ".join(repr(p) for p in c["params"]) + ("," if len(c["params"]) == 1 else "")
            lines.append(f"    {c['code']}: ({ps}),")
    lines.append("}")
    lines.append("")
    lines.append("EN_TEMPLATES: Dict[int, str] = {")
    all_en: dict[int, str] = {}
    for fb in reg["fallback_codes"]:
        all_en[fb["code"]] = fb["templates"]["en"]
    for c in reg["concrete_codes"]:
        all_en[c["code"]] = c["templates"]["en"]
    for code_num in sorted(all_en):
        lines.append(f"    {code_num}: {json.dumps(all_en[code_num], ensure_ascii=False)},")
    lines.append("}")
    lines.append("")
    lines.append("def render_en(code: int, params: Optional[Dict[str, Any]] = None, detail: str = \"\") -> str:")
    lines.append("    tpl = EN_TEMPLATES.get(int(code))")
    lines.append("    if not tpl:")
    lines.append("        return detail or f\"error {code}\"")
    lines.append("    out = tpl")
    lines.append("    for k, v in (params or {}).items():")
    lines.append("        out = out.replace('{' + str(k) + '}', str(v))")
    lines.append("    if int(code) % 1000 == 0 and detail:")
    lines.append("        return f\"{out}: {detail}\"")
    lines.append("    return out")
    lines.append("")
    return "\n".join(lines)


def render_js_lang(reg: dict[str, Any], lang: str) -> str:
    fb_lang = reg["fallback_lang"]
    entries: dict[str, str] = {}
    for fb in reg["fallback_codes"]:
        tpl = fb["templates"].get(lang) or fb["templates"][fb_lang]
        entries[f"err.{fb['code']}"] = tpl
    for c in reg["concrete_codes"]:
        tpl = c["templates"].get(lang) or c["templates"][fb_lang]
        entries[f"err.{c['code']}"] = tpl
    lines = [
        f"// @generated by ferrostack/errcodes/gen.py from errcodes/registry.toml ({lang}) — DO NOT EDIT.",
        "export default {",
    ]
    for k in sorted(entries):
        lines.append(f"  {json.dumps(k)}: {json.dumps(entries[k], ensure_ascii=False)},")
    lines.append("};")
    lines.append("")
    return "\n".join(lines)


def build_outputs(reg: dict[str, Any], root: Path) -> list[tuple[Path, str]]:
    outs: list[tuple[Path, str]] = [
        (root / "legatus/crates/legatus-core/src/errcodes.rs", render_rust(reg, with_en_renderer=False)),
        (root / "ferrovirt/src/errcodes.rs", render_rust(reg, with_en_renderer=True)),
        (root / "ferrovirt/src/errcodes.en.json", render_en_json(reg)),
        (root / "lictor/lictor/errcodes.py", render_python(reg)),
    ]
    for lang in reg["all_langs"]:
        outs.append((root / f"xvirt-client/src/i18n/errcodes.{lang}.js", render_js_lang(reg, lang)))
    return outs


def check_diff_guards(repo_dir: Path, base_ref: str = "HEAD~1") -> int:
    """C7 CI guard on newly added lines:
    1) Warn if CJK characters appear in `.detail(...)` or `detail=` calls.
    2) Fail if new uncoded `AppError::operation(format!(...))` is introduced in ferrovirt.
    """
    p = subprocess.run(
        ["git", "-C", str(repo_dir), "diff", "-U0", base_ref, "--", "src/", "crates/", "lictor/"],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        print(f"git diff skipped/failed for {repo_dir}: {p.stderr.strip()}", file=sys.stderr)
        return 0

    cur_file = ""
    cjk_warnings: list[str] = []
    uncoded_errors: list[str] = []
    is_ferrovirt = (repo_dir / "src/error.rs").exists()

    for line in p.stdout.splitlines():
        if line.startswith("+++ b/"):
            cur_file = line[6:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:]
        if ("detail(" in added or "detail=" in added) and CJK_RE.search(added):
            cjk_warnings.append(f"{cur_file}: CJK text in detail: {added.strip()}")
        if is_ferrovirt and cur_file != "src/error.rs" and "AppError::operation(format!(" in added:
            uncoded_errors.append(f"{cur_file}: new uncoded AppError::operation(format!(...)): {added.strip()}")

    for w in cjk_warnings:
        print(f"WARN  [errcodes-guard] {w}", file=sys.stderr)
    for e in uncoded_errors:
        print(f"ERROR [errcodes-guard] {e}", file=sys.stderr)
    return 1 if uncoded_errors else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate registry.toml and generate error-code artifacts.")
    ap.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--write", action="store_true", help="Write generated files to present sub-repos")
    ap.add_argument("--check", action="store_true", help="Check that present sub-repos match generated files")
    ap.add_argument("--validate-only", action="store_true", help="Validate registry.toml only")
    ap.add_argument("--check-diff", type=Path, default=None, help="Run C7 diff guard on a repository")
    ap.add_argument("--base-ref", default="HEAD~1", help="Base git ref for --check-diff")
    args = ap.parse_args()

    if args.check_diff is not None:
        return check_diff_guards(args.check_diff, args.base_ref)

    try:
        reg = load_and_validate(args.registry)
    except ValidationError as e:
        print(f"VALIDATION FAILED: {e}", file=sys.stderr)
        return 1

    print(
        f"Registry OK: {len(reg['modules'])} modules, {len(reg['submodules'])} submodules, "
        f"{len(reg['concrete_codes'])} concrete codes, {len(reg['fallback_codes'])} fallback codes, "
        f"languages={reg['all_langs']}"
    )
    if args.validate_only or (not args.write and not args.check):
        return 0

    outputs = build_outputs(reg, args.root)
    drifts: list[Path] = []
    written = 0
    checked = 0
    for path, content in outputs:
        repo_root = args.root / path.relative_to(args.root).parts[0]
        if not repo_root.is_dir():
            print(f"SKIP  {path.relative_to(args.root)} (repo not present)")
            continue
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            written += 1
            print(f"WRITE {path.relative_to(args.root)} ({len(content)} bytes)")
        elif args.check:
            checked += 1
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                drifts.append(path)
                print(f"DRIFT {path.relative_to(args.root)}", file=sys.stderr)
            else:
                print(f"OK    {path.relative_to(args.root)}")

    if args.check:
        if checked == 0:
            print("ERROR: no target repositories found to check", file=sys.stderr)
            return 1
        if drifts:
            print(
                f"ERROR: {len(drifts)} generated file(s) out of date; run `python3 errcodes/gen.py --write`",
                file=sys.stderr,
            )
            return 1
    if args.write:
        print(f"Generated {written} file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

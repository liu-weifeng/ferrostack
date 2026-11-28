#!/usr/bin/env python3
"""架构审计指标采集。

只读源码、只用标准库，可在开发机上跑。两种用法：

    collect.py                      采集并打印 Markdown 汇总
    collect.py --json out.json      同时写出完整结果（含逐条位置）
    collect.py --check baseline.json
                                    与基线比较：任何计数高于基线即退出码 1（供 CI 使用，
                                    存量问题进基线，只拦新增；基线只减不增）
    collect.py --write-baseline baseline.json

指标的含义与对应规则见 docs/architecture/audit-plan.md §4 与各组件 ARCHITECTURE.md。
计数是静态近似（Python 用 ast，Rust / C / JS 用文本匹配），用于看趋势和拦新增，
不能替代人工走读。
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FILE_LIMIT = 1500   # 单文件行数上限
FUNC_LIMIT = 150    # 单函数行数上限

# 组件 → (语言, 源码子目录, 包名或 None)
COMPONENTS = {
    "ferrovirt":    ("rust", "src", None),
    "hyper-agent":  ("python", "hyper_agent", "hyper_agent"),
    "lictor":       ("python", "lictor", "lictor"),
    "concilium":    ("c", "src", None),
    "xvirt-client": ("js", "src", None),
    "petrel":       ("rust", ".", None),
    "fulmar":       ("rust", ".", None),
    "kestrel":      ("rust", ".", None),
    "cdp":          ("rust", "cdplog", None),
    "aegis-sdk":    ("c", "src", None),
    "aegis-tools":  ("c", "src", None),
}

# Python 组件的分层：数字小的是上层，只允许上层 import 下层（规则 A-2 / L-4）
PY_LAYERS = {
    "hyper-agent": [("shell", 0), ("operation_server", 1), ("operation", 2), ("controller", 3),
                    ("vm", 4), ("support", 5), ("monitor", 5), ("xvirt_tools_client", 5),
                    ("metrics_exporter", 5), ("lictor_client", 6), ("concilium_client", 6),
                    ("event_publisher", 6), ("utils", 7), ("exception", 7)],
    "lictor":      [("shell", 0), ("cli", 0), ("operation_server", 1), ("operation", 2),
                    ("controller", 3), ("vm", 4), ("monitor", 5), ("xvirt_tools_client", 5),
                    ("support", 6), ("event_publisher", 6), ("utils", 7), ("exception", 7)],
}

SUBPROCESS_FUNCS = {"run", "call", "check_call", "check_output"}
SKIP_DIRS = {"node_modules", "target", "dist", "vendor", "third_party", "_design", ".git", "build"}


def tracked_files(repo, sub, exts):
    """git 跟踪的源码文件（不含测试目录由调用方过滤）。"""
    try:
        out = subprocess.run(["git", "-C", repo, "ls-files", sub], capture_output=True,
                             text=True, timeout=60, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    res = []
    for rel in out.splitlines():
        parts = rel.split("/")
        if any(p in SKIP_DIRS for p in parts):
            continue
        if rel.endswith(exts):
            res.append(rel)
    return res


def is_test_path(rel):
    parts = rel.split("/")
    base = parts[-1]
    return ("tests" in parts or "test" in parts or base.startswith("test_")
            or base.endswith(("_test.c", "_test.rs", ".test.mjs", ".test.js"))
            or base in ("tests.rs",))


class Result:
    def __init__(self):
        self.counts = {}
        self.sites = {}

    def add(self, key, site=None, n=1):
        self.counts[key] = self.counts.get(key, 0) + n
        if site is not None:
            self.sites.setdefault(key, []).append(site)


# ── Python ────────────────────────────────────────────────────────────────

def _call_name(node):
    f = node.func
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else None
        return base, f.attr
    if isinstance(f, ast.Name):
        return None, f.id
    return None, None


def _has_kw(node, name):
    return any(k.arg == name for k in node.keywords) or any(k.arg is None for k in node.keywords)


def _only_swallows(body):
    """except 体里只有 pass / continue / 裸 return / 字符串。"""
    for st in body:
        if isinstance(st, (ast.Pass, ast.Continue)):
            continue
        if isinstance(st, ast.Return) and st.value is None:
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
            continue
        return False
    return True


def _layer_of(layers, module_parts):
    if not module_parts:
        return None
    head = module_parts[0]
    for name, lvl in layers:
        if head == name:
            return lvl
    return None


def scan_python(comp, repo, sub, pkg, res):
    layers = PY_LAYERS.get(comp)
    for rel in tracked_files(repo, sub, (".py",)):
        if is_test_path(rel):
            continue
        path = os.path.join(repo, rel)
        try:
            src = open(path, encoding="utf-8", errors="replace").read()
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            res.add("py_parse_error", rel)
            continue
        nlines = src.count("\n") + 1
        res.add("lines", n=nlines)
        res.add("files")
        if nlines > FILE_LIMIT:
            res.add("file_over_limit", f"{rel} ({nlines})")
        mod_parts = rel[len(sub) + 1:-3].split("/") if sub != "." else rel[:-3].split("/")
        my_layer = _layer_of(layers, mod_parts) if layers else None

        # 函数内 import 的行号集合
        local_import_lines = set()
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (fn.end_lineno or fn.lineno) - fn.lineno + 1
                if length > FUNC_LIMIT:
                    res.add("func_over_limit", f"{rel}:{fn.lineno} {fn.name} ({length})")
                for sub_node in ast.walk(fn):
                    if isinstance(sub_node, (ast.Import, ast.ImportFrom)):
                        local_import_lines.add(sub_node.lineno)

        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and pkg:
                parts = node.module.split(".")
                if parts[0] == pkg:
                    if node.lineno in local_import_lines:
                        res.add("py_local_import_own_pkg", f"{rel}:{node.lineno}")
                    target = _layer_of(layers, parts[1:]) if layers else None
                    if my_layer is not None and target is not None and target < my_layer:
                        res.add("layer_violation", f"{rel}:{node.lineno} -> {node.module}")
                elif parts[0] in ("hyper_agent", "lictor") and parts[0] != pkg:
                    res.add("cross_component_import", f"{rel}:{node.lineno} -> {node.module}")
            elif isinstance(node, ast.Call):
                base, name = _call_name(node)
                site = f"{rel}:{node.lineno}"
                if base == "subprocess" and name in SUBPROCESS_FUNCS:
                    res.add("subprocess_calls")
                    if not _has_kw(node, "timeout"):
                        res.add("subprocess_no_timeout", site)
                elif base == "subprocess" and name == "Popen":
                    res.add("subprocess_popen", site)
                elif name == "run_command" or (name == "_run" and base is None):
                    res.add("subprocess_calls")
                    if not _has_kw(node, "timeout"):
                        res.add("subprocess_no_timeout", site)
                if any(k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True
                       for k in node.keywords):
                    res.add("shell_true", site)
                if base is None and name == "print":
                    res.add("py_print", site)
                if base == "time" and name == "sleep":
                    res.add("sleep_sites", site)
                if base == "os" and name in ("getenv",):
                    res.add("env_reads", site)
                if name == "execute" and isinstance(node.func, ast.Attribute) \
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "manager_sync":
                    res.add("qmp_execute")
                    if not _has_kw(node, "timeout"):
                        res.add("qmp_execute_default_timeout", site)
            elif isinstance(node, ast.ExceptHandler):
                site = f"{rel}:{node.lineno}"
                if node.type is None:
                    res.add("bare_except", site)
                if _only_swallows(node.body):
                    res.add("except_swallow", site)


# ── Rust ──────────────────────────────────────────────────────────────────

RUST_FN = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:extern\s+\"C\"\s+)?fn\s+(\w+)")


def _strip_rust_tests(lines):
    """去掉 #[cfg(test)] 标注的 mod 块（按花括号配对），返回 (行号, 文本) 列表。"""
    out, i, n = [], 0, len(lines)
    while i < n:
        if "#[cfg(test)]" in lines[i]:
            j = i + 1
            while j < n and lines[j].strip().startswith("#["):
                j += 1
            if j < n and re.match(r"\s*(pub\s+)?mod\s+\w+\s*\{?", lines[j]):
                depth, started = 0, False
                while j < n:
                    depth += lines[j].count("{") - lines[j].count("}")
                    started = started or "{" in lines[j]
                    j += 1
                    if started and depth <= 0:
                        break
                i = j
                continue
        out.append((i + 1, lines[i]))
        i += 1
    return out


def scan_rust(comp, repo, sub, res):
    for rel in tracked_files(repo, sub, (".rs",)):
        if is_test_path(rel):
            continue
        try:
            raw = open(os.path.join(repo, rel), encoding="utf-8", errors="replace").read().split("\n")
        except OSError:
            continue
        res.add("lines", n=len(raw))
        res.add("files")
        if len(raw) > FILE_LIMIT:
            res.add("file_over_limit", f"{rel} ({len(raw)})")
        code = _strip_rust_tests(raw)
        in_controller = "/controller/" in "/" + rel or rel.endswith("controller.rs")
        in_service = "/service/" in "/" + rel
        base = os.path.basename(rel)

        fn_name, fn_start, depth, fn_depth = None, 0, 0, None
        for ln, text in code:
            s = text.strip()
            if s.startswith("//"):
                continue
            site = f"{rel}:{ln}"
            m = RUST_FN.match(text)
            if m and fn_name is None and not s.endswith(";"):
                fn_name, fn_start, fn_depth = m.group(1), ln, depth
            depth += text.count("{") - text.count("}")
            if fn_name is not None and depth <= fn_depth and ("}" in text):
                length = ln - fn_start + 1
                if length > FUNC_LIMIT:
                    res.add("func_over_limit", f"{rel}:{fn_start} {fn_name} ({length})")
                fn_name = None

            res.add("rs_unwrap", n=text.count(".unwrap()"))
            if ".lock().unwrap()" in text or ".read().unwrap()" in text or ".write().unwrap()" in text:
                res.add("rs_lock_unwrap")
            if ".expect(" in text:
                res.add("rs_expect", site)
            if re.search(r"\b(panic|unreachable|todo|unimplemented)!\(", text):
                res.add("rs_panic_macros", site)
            if re.search(r"\blet\s+_\s*=", text):
                res.add("rs_let_underscore")
                if "sqlx::" in text or ".execute(" in text:
                    res.add("rs_let_underscore_db", site)
            if "unbounded_channel" in text or re.search(r"\bmpsc::channel\s*\(\s*\)", text) \
                    or "mpsc::channel::<" in text and "(" in text and re.search(r">\s*\(\s*\)", text):
                res.add("unbounded_channel", site)
            if "sqlx::query" in text:
                res.add("rs_sqlx_sites")
                if in_controller:
                    res.add("layer_violation", f"{site} sqlx in controller")
            if re.search(r"\buse\s+crate::controller\b", text) and not in_controller:
                res.add("layer_violation", f"{site} -> controller")
            if in_service and re.search(r"\buse\s+crate::(zmq|node_zmq)::", text) and base != "dispatch.rs":
                res.add("rs_service_uses_transport", site)
            if "Command::new(" in text:
                res.add("subprocess_calls")
                res.add("rs_command_new", site)
            if re.search(r"\b(interval|sleep)\(", text) and "Duration" in text:
                res.add("sleep_sites", site)
            if re.search(r"\.fetch_all\(", text):
                res.add("rs_fetch_all")
            if "unsafe " in text and "forbid(unsafe_code)" not in text:
                res.add("rs_unsafe")


# ── C ─────────────────────────────────────────────────────────────────────

def scan_c(comp, repo, sub, res):
    for rel in tracked_files(repo, sub, (".c", ".h")):
        if is_test_path(rel):
            continue
        try:
            raw = open(os.path.join(repo, rel), encoding="utf-8", errors="replace").read().split("\n")
        except OSError:
            continue
        res.add("lines", n=len(raw))
        res.add("files")
        if len(raw) > FILE_LIMIT:
            res.add("file_over_limit", f"{rel} ({len(raw)})")
        for ln, text in enumerate(raw, 1):
            s = text.strip()
            if s.startswith(("//", "*", "/*")):
                continue
            site = f"{rel}:{ln}"
            if re.search(r"\b(strcpy|strcat|sprintf|gets)\s*\(", text):
                res.add("c_unsafe_string", site)
            if re.search(r"\b(atoi|atol)\s*\(", text):
                res.add("c_atoi", site)
            if "CLOCK_REALTIME" in text:
                res.add("c_clock_realtime", site)
            if re.search(r"\b(fork|system|popen)\s*\(", text):
                res.add("subprocess_calls")
            if re.search(r"\b(sleep|usleep|nanosleep)\s*\(", text):
                res.add("sleep_sites", site)
            # 语句级调用、返回值被丢弃的常见系统调用
            if re.match(r"\s*(write|rename|chmod|setsockopt|pthread_create|fsync|close|unlink|ftruncate)\s*\(", text):
                res.add("c_unchecked_call", site)


# ── JS / JSX ──────────────────────────────────────────────────────────────

def scan_js(comp, repo, sub, res):
    for rel in tracked_files(repo, sub, (".js", ".jsx", ".ts", ".tsx")):
        if is_test_path(rel):
            continue
        try:
            raw = open(os.path.join(repo, rel), encoding="utf-8", errors="replace").read().split("\n")
        except OSError:
            continue
        res.add("lines", n=len(raw))
        res.add("files")
        if len(raw) > FILE_LIMIT:
            res.add("file_over_limit", f"{rel} ({len(raw)})")
        in_api = "/api/" in "/" + rel
        has_cjk = False
        for ln, text in enumerate(raw, 1):
            s = text.strip()
            if s.startswith(("//", "*", "/*")):
                continue
            site = f"{rel}:{ln}"
            if re.search(r"\bsetInterval\s*\(", text):
                res.add("js_set_interval", site)
            if re.search(r"(?<![\w.])(alert|confirm)\s*\(", text) or re.search(r"\bwindow\.(alert|confirm)\s*\(", text):
                res.add("js_native_dialog", site)
            if not in_api and re.search(r"(?<![\w.])fetch\s*\(|new\s+XMLHttpRequest", text):
                res.add("js_fetch_outside_api", site)
            if re.search(r"catch\s*(\([^)]*\))?\s*\{\s*\}", text):
                res.add("except_swallow", site)
            if "style={{" in text:
                res.add("js_inline_style")
            if re.search(r"[一-鿿]", text):
                has_cjk = True
        if has_cjk and rel.endswith((".jsx", ".tsx")):
            res.add("js_files_with_cjk")


SCANNERS = {"python": scan_python, "rust": scan_rust, "c": scan_c, "js": scan_js}

# 汇总表里展示的指标：键 → 表头。越小越好。
SUMMARY = [
    ("lines", "代码行"),
    ("file_over_limit", f"超 {FILE_LIMIT} 行的文件"),
    ("func_over_limit", f"超 {FUNC_LIMIT} 行的函数"),
    ("layer_violation", "分层违反"),
    ("cross_component_import", "跨组件 import"),
    ("subprocess_no_timeout", "子进程无超时"),
    ("shell_true", "shell=True"),
    ("except_swallow", "吞异常"),
    ("bare_except", "裸 except"),
    ("rs_unwrap", "unwrap()"),
    ("rs_let_underscore_db", "丢弃数据库结果"),
    ("unbounded_channel", "无界通道"),
    ("sleep_sites", "sleep / 定时器"),
]

# --check 时参与比较的指标（只拦新增）
GATED = ["file_over_limit", "func_over_limit", "layer_violation", "cross_component_import",
         "subprocess_no_timeout", "shell_true", "except_swallow", "bare_except", "py_print",
         "py_local_import_own_pkg", "qmp_execute_default_timeout", "rs_unwrap", "rs_expect",
         "rs_panic_macros", "rs_let_underscore_db", "unbounded_channel", "rs_command_new",
         "c_unsafe_string", "c_atoi", "c_clock_realtime", "c_unchecked_call",
         "js_native_dialog", "js_fetch_outside_api", "js_set_interval", "sleep_sites"]


def collect(only=None, root=None):
    base_root = root or ROOT
    out = {}
    for comp, (lang, sub, pkg) in COMPONENTS.items():
        if only and comp not in only:
            continue
        repo = os.path.join(base_root, comp)
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        res = Result()
        if lang == "python":
            scan_python(comp, repo, sub, pkg, res)
        else:
            SCANNERS[lang](comp, repo, sub, res)
        out[comp] = {"lang": lang, "counts": dict(sorted(res.counts.items())),
                     "sites": {k: v for k, v in sorted(res.sites.items())}}
    return out


def print_summary(data):
    comps = list(data)
    print("| 指标 | " + " | ".join(comps) + " |")
    print("|---|" + "---:|" * len(comps))
    for key, title in SUMMARY:
        row = [str(data[c]["counts"].get(key, 0)) if key in data[c]["counts"] else "–" for c in comps]
        if any(r != "–" for r in row):
            print(f"| {title} | " + " | ".join(row) + " |")


def check(data, baseline):
    worse = []
    for comp, cur in data.items():
        base = baseline.get(comp, {}).get("counts", {})
        for key in GATED:
            now, was = cur["counts"].get(key, 0), base.get(key, 0)
            if now > was:
                old_sites = set(baseline.get(comp, {}).get("sites", {}).get(key, []))
                new_sites = [s for s in cur["sites"].get(key, []) if s not in old_sites]
                worse.append((comp, key, was, now, new_sites[:10]))
    for comp, key, was, now, sites in worse:
        print(f"[回退] {comp} {key}: {was} -> {now}", file=sys.stderr)
        for s in sites:
            print(f"    {s}", file=sys.stderr)
    return 1 if worse else 0


def main():
    ap = argparse.ArgumentParser(description="架构审计指标采集")
    ap.add_argument("components", nargs="*", help="只采集这些组件（缺省全部）")
    ap.add_argument("--root", metavar="DIR", help="组件仓库根目录（缺省自动取脚本上两级目录）")
    ap.add_argument("--json", metavar="FILE", help="写出完整结果")
    ap.add_argument("--check", metavar="BASELINE", help="与基线比较，变差则退出码 1")
    ap.add_argument("--write-baseline", metavar="FILE", help="把当前结果写成基线")
    ap.add_argument("--sites", metavar="KEY", help="打印某个指标的逐条位置")
    args = ap.parse_args()

    data = collect(set(args.components) or None, root=args.root)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    if args.write_baseline:
        merged = {}
        if os.path.isfile(args.write_baseline):
            with open(args.write_baseline, encoding="utf-8") as f:
                merged = json.load(f)
        merged.update(data)
        with open(args.write_baseline, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=1, sort_keys=True)
    if args.sites:
        for comp, d in data.items():
            for s in d["sites"].get(args.sites, []):
                print(f"{comp}/{s}")
        return 0
    if args.check:
        with open(args.check, encoding="utf-8") as f:
            return check(data, json.load(f))
    print_summary(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())

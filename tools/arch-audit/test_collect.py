#!/usr/bin/env python3
"""Unit tests for tools/arch-audit/collect.py (RV-45 & RV-46 hardening)."""
import json
import os
import subprocess
import tempfile
import unittest

import collect


def _init_git_repo(root: str, comp: str, files: dict[str, str]) -> str:
    repo = os.path.join(root, comp)
    os.makedirs(repo, exist_ok=True)
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
    for rel, content in files.items():
        full = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
    subprocess.run(["git", "-C", repo, "add", "."], check=True)
    return repo


class TestCollectHardening(unittest.TestCase):
    def test_empty_or_wrong_root_fails_check(self):
        """RV-46: Non-existent or empty --root MUST return exit code 1, never 0."""
        with tempfile.TemporaryDirectory() as tmp:
            baseline_path = os.path.join(tmp, "baseline.json")
            with open(baseline_path, "w", encoding="utf-8") as f:
                json.dump({}, f)
            rc = collect.main(["--root", os.path.join(tmp, "does-not-exist"), "--check", baseline_path])
            self.assertEqual(rc, 1)
            rc_empty = collect.main(["--root", tmp, "--check", baseline_path])
            self.assertEqual(rc_empty, 1)

    def test_partial_checkout_missing_ci_component_fails(self):
        """RV-46: Missing any of the 10 CI_REQUIRED_COMPONENTS fails default --check."""
        with tempfile.TemporaryDirectory() as tmp:
            _init_git_repo(tmp, "concilium", {"src/a.c": "int f(void) { return 0; }\n"})
            baseline = {"concilium": {"lang": "c", "counts": {}, "sites": {}}}
            bpath = os.path.join(tmp, "baseline.json")
            with open(bpath, "w", encoding="utf-8") as f:
                json.dump(baseline, f)
            self.assertEqual(collect.main(["--root", tmp, "--check", bpath]), 1)
            # Explicit single-component check works when that component exists
            self.assertEqual(collect.main(["concilium", "--root", tmp, "--check", bpath]), 0)

    def test_cross_file_offsetting_detected(self):
        """RV-46: Fixing 1 violation in file A while adding 1 in file B must fail --check."""
        with tempfile.TemporaryDirectory() as tmp:
            _init_git_repo(tmp, "concilium", {
                "src/a.c": "void a(int fd) {\n    close(fd);\n}\n",
                "src/b.c": "int b(void) {\n    return 0;\n}\n",
            })
            bpath = os.path.join(tmp, "baseline.json")
            self.assertEqual(collect.main(["concilium", "--root", tmp, "--write-baseline", bpath]), 0)

            # Fix src/a.c (remove unchecked close), introduce unchecked close in src/b.c
            with open(os.path.join(tmp, "concilium", "src/a.c"), "w", encoding="utf-8") as f:
                f.write("int a(int fd) {\n    return close(fd);\n}\n")
            with open(os.path.join(tmp, "concilium", "src/b.c"), "w", encoding="utf-8") as f:
                f.write("void b(int fd) {\n    close(fd);\n}\n")

            # Component total is still 1, but src/b.c went 0 -> 1: must fail!
            self.assertEqual(collect.main(["concilium", "--root", tmp, "--check", bpath]), 1)

    def test_write_baseline_refuses_increase_and_drops_ghosts(self):
        """RV-46: --write-baseline refuses regressions unless --allow-increase and purges ghosts."""
        with tempfile.TemporaryDirectory() as tmp:
            for comp, (lang, sub, _pkg) in collect.COMPONENTS.items():
                ext = {"rust": "rs", "python": "py", "c": "c", "js": "js"}[lang]
                prefix = "" if sub == "." else f"{sub}/"
                _init_git_repo(tmp, comp, {f"{prefix}ok.{ext}": "// clean\n" if ext != "py" else "x = 1\n"})

            bpath = os.path.join(tmp, "baseline.json")
            with open(bpath, "w", encoding="utf-8") as f:
                json.dump({"ghost-comp": {"lang": "c", "counts": {}, "sites": {}}}, f)

            self.assertEqual(collect.main(["--root", tmp, "--write-baseline", bpath]), 0)
            with open(bpath, encoding="utf-8") as f:
                saved = json.load(f)
            self.assertNotIn("ghost-comp", saved)

            # Now introduce a new violation in concilium -> --write-baseline must refuse!
            with open(os.path.join(tmp, "concilium", "src/ok.c"), "w", encoding="utf-8") as f:
                f.write("void bad(int fd) {\n    close(fd);\n}\n")
            self.assertEqual(collect.main(["--root", tmp, "--write-baseline", bpath]), 1)
            self.assertEqual(collect.main(["--root", tmp, "--write-baseline", bpath, "--allow-increase"]), 0)

    def test_rv45_evasion_patterns_caught(self):
        """RV-45: Dummy Event().wait, poll(NULL,0,ms), empty if(close<0){}, split sleep(), and let _ = are caught."""
        with tempfile.TemporaryDirectory() as tmp:
            _init_git_repo(tmp, "lictor", {
                "lictor/mod.py": (
                    "import threading\n"
                    "_DUMMY = threading.Event()\n"
                    "_REAL = threading.Event()\n"
                    "def signal_it():\n"
                    "    _REAL.set()\n"
                    "def work():\n"
                    "    threading.Event().wait(0.5)\n"
                    "    _DUMMY.wait(1.0)\n"
                    "    _REAL.wait(1.0)\n"
                ),
            })
            _init_git_repo(tmp, "concilium", {
                "src/m.c": (
                    "void f(int fd) {\n"
                    "    if (close(fd) < 0) { /* ignore */ }\n"
                    "    (void)unlink(\"/tmp/x\");\n"
                    "    poll(NULL, 0, 100);\n"
                    "    if (fsync(fd) < 0) { log_err(); }\n"
                    "}\n"
                ),
            })
            _init_git_repo(tmp, "cdp", {
                "cdplog/a.rs": (
                    "pub async fn f() {\n"
                    "    let d = std::time::Duration::from_millis(50);\n"
                    "    tokio::time::sleep(d).await;\n"
                    "    let _ = do_something();\n"
                    "}\n"
                ),
            })

            data = collect.collect({"lictor", "concilium", "cdp"}, root=tmp)
            # Python: inline Event().wait + never-set _DUMMY.wait == 2; _REAL.wait (has .set()) is NOT flagged!
            self.assertEqual(data["lictor"]["counts"].get("sleep_sites"), 2)
            # C: noop if(close<0){/* ignore */} + (void)unlink == 2 (fsync with log_err() is NOT flagged); poll(NULL,0,100) == 1 sleep_site
            self.assertEqual(data["concilium"]["counts"].get("c_unchecked_call"), 2)
            self.assertEqual(data["concilium"]["counts"].get("sleep_sites"), 1)
            # Rust: tokio::time::sleep(d) without same-line Duration + gated rs_let_underscore
            self.assertEqual(data["cdp"]["counts"].get("sleep_sites"), 1)
            self.assertEqual(data["cdp"]["counts"].get("rs_let_underscore"), 1)
            self.assertIn("rs_let_underscore", collect.GATED)


if __name__ == "__main__":
    unittest.main()

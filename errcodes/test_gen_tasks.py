#!/usr/bin/env python3
"""Unit tests for errcodes/gen_tasks.py and errcodes/tasks.toml (task-name N1 CI gate).

Run from errcodes/:  python3 -m unittest test_gen_tasks -v
"""

import os
import re
import tempfile
import unittest
from pathlib import Path

import gen_tasks as g

LANG_REG = g.DEFAULT_LANG_REGISTRY
# CI checks ferrovirt out next to ferrostack and points FERROVIRT_DIR at it.
FERROVIRT = Path(os.environ.get("FERROVIRT_DIR") or (g.ROOT / "ferrovirt"))

BASE = """
[unknown]
en = "Task"
zh = "任务"
ja = "タスク"
ko = "작업"
"""

GOOD = """
[[task]]
kind   = "migrateVm"
object = "vm"
params = ["vm", "host"]
en = "Migrate VM {vm} to {host}"
zh = "迁移虚拟机 {vm} 到 {host}"
ja = "仮想マシン {vm} を {host} に移行"
ko = "가상 머신 {vm} → {host} 마이그레이션"
"""


def load_text(text: str):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "tasks.toml"
        p.write_text(BASE + text, encoding="utf-8")
        return g.load_and_validate(p, LANG_REG)


class TestRealRegistry(unittest.TestCase):
    def setUp(self):
        self.reg = g.load_and_validate(g.DEFAULT_TASKS, LANG_REG)

    def test_validates_with_shared_languages(self):
        self.assertEqual(self.reg["required"], ["en", "zh", "ja", "ko"])
        self.assertGreaterEqual(len(self.reg["tasks"]), 50)

    def test_every_required_language_present(self):
        for t in self.reg["tasks"]:
            for lang in self.reg["required"]:
                self.assertIn(lang, t["templates"], t["kind"])

    @unittest.skipUnless((FERROVIRT / "src").is_dir(), "ferrovirt not checked out")
    def test_literal_kinds_in_ferrovirt_are_registered(self):
        kinds = {t["kind"] for t in self.reg["tasks"]}
        pat = re.compile(r'\.create\(\s*"[a-z_]+"\s*,\s*"([A-Za-z0-9_]+)"')
        missing = set()
        for p in (FERROVIRT / "src").rglob("*.rs"):
            for m in pat.finditer(p.read_text(encoding="utf-8", errors="replace")):
                if m.group(1) not in kinds:
                    missing.add(m.group(1))
        self.assertEqual(missing, set())

    @unittest.skipUnless((FERROVIRT / "src").is_dir(), "ferrovirt not checked out")
    def test_registered_kinds_are_used_in_ferrovirt(self):
        self.assertEqual(g.scan_unused(self.reg, FERROVIRT), [])

    def test_outputs_render(self):
        outs = dict((p.name, c) for p, c in g.build_outputs(self.reg, Path("/nonexistent")))
        self.assertIn("task_kinds.rs", outs)
        rs = outs["task_kinds.rs"]
        self.assertIn("pub enum TaskKind", rs)
        self.assertIn('TaskKind::MigrateVm => "migrateVm"', rs)
        self.assertIn('(TaskKind::MigrateVm, "ja") => Some("仮想マシン {vm} を {host} に移行")', rs)
        for lang in self.reg["all_langs"]:
            js = outs[f"tasks.{lang}.js"]
            self.assertIn('"task.unknown"', js)
            self.assertIn('"task.migrateVm"', js)
        self.assertIn('migrateVm: {"object": "vm", "params": ["vm", "host"]', outs["tasks.meta.js"])


class TestValidation(unittest.TestCase):
    def test_good_entry(self):
        reg = load_text(GOOD)
        self.assertEqual(reg["tasks"][0]["params"], ["vm", "host"])

    def assert_rejects(self, text: str, needle: str):
        with self.assertRaises(g.ValidationError) as ctx:
            load_text(text)
        self.assertIn(needle, str(ctx.exception))

    def test_missing_language(self):
        self.assert_rejects(GOOD.replace('ko = "가상 머신 {vm} → {host} 마이그레이션"\n', ""), "'ko'")

    def test_placeholder_mismatch(self):
        self.assert_rejects(GOOD.replace("到 {host}", "到 {dest}"), "placeholders")

    def test_too_long_english(self):
        self.assert_rejects(
            GOOD.replace('"Migrate VM {vm} to {host}"',
                         '"Migrate virtual machine {vm} to destination {host}"'),
            "too long")

    def test_too_long_cjk(self):
        self.assert_rejects(
            GOOD.replace('"迁移虚拟机 {vm} 到 {host}"', '"将虚拟机 {vm} 在线热迁移到目标主机 {host} 上去"'),
            "too long")

    def test_cjk_in_english(self):
        self.assert_rejects(GOOD.replace('"Migrate VM {vm} to {host}"', '"迁移 VM {vm} to {host}"'), "CJK")

    def test_duplicate_kind(self):
        self.assert_rejects(GOOD + GOOD, "duplicate kind")

    def test_bad_object(self):
        self.assert_rejects(GOOD.replace('object = "vm"', 'object = "vms"'), "object")

    def test_too_many_params(self):
        text = GOOD.replace('params = ["vm", "host"]', 'params = ["a", "b", "c", "d"]')
        self.assert_rejects(text, "at most")

    def test_bad_kind_name(self):
        self.assert_rejects(GOOD.replace('"migrateVm"', '"Migrate-Vm"'), "lowerCamelCase")

    def test_missing_unknown_language(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tasks.toml"
            p.write_text(BASE.replace('ko = "작업"\n', "") + GOOD, encoding="utf-8")
            with self.assertRaises(g.ValidationError):
                g.load_and_validate(p, LANG_REG)

    def test_width(self):
        self.assertEqual(g.template_width("Start VM {vm}"), len("Start VM"))
        self.assertEqual(g.template_width("启动虚拟机 {vm}"), 10)


if __name__ == "__main__":
    unittest.main()

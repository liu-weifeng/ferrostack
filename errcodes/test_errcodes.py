#!/usr/bin/env python3
"""Unit tests for errcodes/gen.py and errcodes/registry.toml (C1 CI gate)."""

import tempfile
import unittest
from pathlib import Path

import gen


class TestErrCodesRegistry(unittest.TestCase):
    def test_real_registry_validates_cleanly(self):
        reg = gen.load_and_validate(gen.DEFAULT_REGISTRY)
        self.assertEqual(reg["required"], ["en", "zh", "ja", "ko"])
        self.assertGreaterEqual(len(reg["modules"]), 12)
        self.assertGreaterEqual(len(reg["concrete_codes"]), 60)
        self.assertEqual(len(reg["fallback_codes"]), len(reg["submodules"]) * 9)

    def test_rejects_missing_required_language(self):
        bad = gen.DEFAULT_REGISTRY.read_text(encoding="utf-8") + """
[[code]]
code = 10001999
name = "TEST_MISSING_KO"
params = []
en = "Test"
zh = "测试"
ja = "テスト"
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "registry.toml"
            p.write_text(bad, encoding="utf-8")
            with self.assertRaises(gen.ValidationError) as ctx:
                gen.load_and_validate(p)
            self.assertIn("ko", str(ctx.exception))

    def test_rejects_placeholder_mismatch(self):
        bad = gen.DEFAULT_REGISTRY.read_text(encoding="utf-8") + """
[[code]]
code = 10001998
name = "TEST_BAD_PARAM"
params = ["disk"]
en = "Disk {disk} error"
zh = "磁盘 {wrong_name} 错误"
ja = "ディスク {disk} エラー"
ko = "디스크 {disk} 오류"
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "registry.toml"
            p.write_text(bad, encoding="utf-8")
            with self.assertRaises(gen.ValidationError) as ctx:
                gen.load_and_validate(p)
            self.assertIn("placeholders", str(ctx.exception))

    def test_rejects_duplicate_code(self):
        bad = gen.DEFAULT_REGISTRY.read_text(encoding="utf-8") + """
[[code]]
code = 10006001
name = "DUP_CANCEL"
params = []
en = "Dup"
zh = "重复"
ja = "重複"
ko = "중복"
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "registry.toml"
            p.write_text(bad, encoding="utf-8")
            with self.assertRaises(gen.ValidationError) as ctx:
                gen.load_and_validate(p)
            self.assertIn("duplicate code", str(ctx.exception))

    def test_rejects_cjk_in_english_template(self):
        bad = gen.DEFAULT_REGISTRY.read_text(encoding="utf-8") + """
[[code]]
code = 10001997
name = "TEST_CJK_EN"
params = []
en = "Bad 英文"
zh = "坏"
ja = "悪"
ko = "나쁨"
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "registry.toml"
            p.write_text(bad, encoding="utf-8")
            with self.assertRaises(gen.ValidationError) as ctx:
                gen.load_and_validate(p)
            self.assertIn("CJK", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

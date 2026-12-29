#!/usr/bin/env python3
"""静态 JSON API 生成测试。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_api  # noqa: E402


class TestBuildApi(unittest.TestCase):
    def test_build_deterministic_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "api"
            stats1 = build_api.build(ROOT, out)
            text1 = (out / "index.json").read_text(encoding="utf-8")
            stats2 = build_api.build(ROOT, out)
            text2 = (out / "index.json").read_text(encoding="utf-8")
            self.assertEqual(text1, text2)
            self.assertEqual(stats1["files"], stats2["files"])
            index = json.loads(text1)
            self.assertEqual(index["schema_version"], "1.0.0")
            self.assertEqual(index["counts"]["tracks"], 8)
            self.assertEqual(index["counts"]["nodes"], 81)
            self.assertTrue((out / "tracks.json").exists())
            self.assertTrue((out / "tracks" / "ai-server-packaging.json").exists())
            self.assertTrue((out / "nodes" / "ai-hbm.json").exists())
            self.assertTrue((out / "companies.json").exists())
            self.assertTrue((out / "signals" / "latest.json").exists())
            self.assertTrue((out / "signals" / "by-type" / "funding.json").exists())
            months = index.get("months") or []
            self.assertTrue(months)
            self.assertTrue((out / "signals" / "by-month" / f"{months[0]}.json").exists())
            # 键排序
            self.assertEqual(text1, json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)

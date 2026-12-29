#!/usr/bin/env python3
"""四类硬信号准入规则单元测试（纯标准库 unittest）。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import signal_rules as sr  # noqa: E402

KW = json.loads((ROOT / "data" / "node_keywords.json").read_text(encoding="utf-8"))
INDEX = sr.load_keyword_index(KW)


def _item(**kwargs):
    base = {
        "title": "SK hynix starts HBM4E mass production",
        "summary": "The company said HBM4E volume production has started.",
        "sourceUrl": "https://example.com/news/hbm4e-mass-production",
        "sourceName": "Example News",
        "date": "2026-12-28",
        "nodeId": "ai-hbm",
        "trackId": "ai-server-packaging",
    }
    base.update(kwargs)
    return base


class TestClassify(unittest.TestCase):
    def test_four_types_accept(self):
        self.assertEqual(sr.classify_signal_type("某固态电池公司完成B轮融资")[0], "funding")
        self.assertEqual(sr.classify_signal_type("SK hynix starts HBM4E mass production")[0], "mass_production_or_design_win")
        self.assertEqual(sr.classify_signal_type("国产光刻胶实现关键突破")[0], "tech_breakthrough")
        self.assertEqual(sr.classify_signal_type("工信部印发工业软件高质量发展通知")[0], "policy")

    def test_ambiguous_type_rejected(self):
        sig, why = sr.classify_signal_type("公司完成融资并宣布量产")
        self.assertIsNone(sig)
        self.assertEqual(why, "ambiguous")

    def test_unclassified_rejected(self):
        sig, why = sr.classify_signal_type("I tamed my AMD Ryzen PC with this command-line tool")
        self.assertIsNone(sig)
        self.assertEqual(why, "unclassified")

    def test_promo_deal_rejected_ma_deal_not_promo(self):
        sig, why = sr.classify_signal_type("Best GPU deals this week: save $200")
        self.assertIsNone(sig)
        self.assertEqual(why, "promo")
        self.assertTrue(sr.is_promo_not_ma("Best GPU deals this week: save $200"))
        self.assertFalse(sr.is_promo_not_ma("Chipmaker announces $2 billion acquisition deal to buy rival"))
        sig2, why2 = sr.classify_signal_type("Chipmaker announces $2 billion acquisition deal to buy rival")
        self.assertIsNone(sig2)
        self.assertEqual(why2, "unclassified")
        sig3, why3 = sr.classify_signal_type("公司完成并购并同步完成定增融资")
        self.assertEqual(sig3, "funding")
        self.assertEqual(why3, "ok")

    def test_chips_act_is_policy_not_generic_chips(self):
        self.assertEqual(sr.classify_signal_type("US CHIPS Act export review expands")[0], "policy")
        self.assertIsNone(sr.classify_signal_type("AMD Ryzen AI Max chips are very powerful")[0])


class TestAdmit(unittest.TestCase):
    def test_accept_complete_signal(self):
        r = sr.admit_new_signal(_item(), INDEX)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["signal_type"], "mass_production_or_design_win")

    def test_missing_date_rejected(self):
        r = sr.admit_new_signal(_item(date=""), INDEX)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "missing_date")
        r2 = sr.admit_new_signal(_item(date="not-a-date"), INDEX)
        self.assertFalse(r2["ok"])
        self.assertEqual(r2["reason"], "missing_date")

    def test_missing_url_rejected(self):
        r = sr.admit_new_signal(_item(sourceUrl=""), INDEX)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "missing_url")

    def test_missing_node_match_rejected(self):
        r = sr.admit_new_signal(
            _item(
                title="Neighborhood bakery starts mass production of croissants",
                summary="A local shop increased pastry output this week.",
                nodeId="",
                trackId="",
            ),
            INDEX,
        )
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "missing_node")

    def test_ambiguous_admit_rejected(self):
        r = sr.admit_new_signal(_item(title="HBM 厂商完成融资并宣布量产", summary="同时披露融资与量产计划"), INDEX)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "ambiguous")

    def test_inferred_numbers_rejected(self):
        r = sr.admit_new_signal(
            _item(title="SK hynix starts HBM4E mass production of 12000 wafers", summary="volume production"),
            INDEX,
            source_title="SK hynix starts HBM4E mass production",
            source_summary="volume production has started",
        )
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "inferred_numbers")

    def test_verbatim_numbers_accepted(self):
        r = sr.admit_new_signal(
            _item(
                title="Follow the Money: BEO Raises $47.1M for Industrial Batteries",
                summary="BEO Raises $47.1M for industrial batteries.",
                nodeId="ssm-cell",
                trackId="solid-state-materials",
            ),
            INDEX,
            source_title="Follow the Money: BEO Raises $47.1M for Industrial Batteries",
            source_summary="BEO Raises $47.1M for industrial batteries.",
        )
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["signal_type"], "funding")

    def test_company_name_maps_without_node_id(self):
        r = sr.admit_new_signal(
            _item(title="中芯国际宣布新产线量产", summary="公司披露量产进展", nodeId="", trackId=""),
            INDEX,
        )
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["match"]["match"], "company")


class TestMergeAndLegacy(unittest.TestCase):
    def test_merge_independent_outlets_within_48h(self):
        a = _item(sourceUrl="https://reuters.example/a", sourceName="Reuters", date="2026-12-28")
        b = _item(
            title="SK hynix starts HBM4E mass production ahead of rivals",
            sourceUrl="https://bloomberg.example/b",
            sourceName="Bloomberg",
            date="2026-12-29",
        )
        self.assertTrue(sr.same_event_within_48h(a, b))
        self.assertTrue(sr.independent_outlet(a, b))
        merged = sr.merge_into_existing(dict(a), b)
        self.assertEqual(merged["source_count"], 2)
        self.assertEqual(len(merged["sources"]), 2)

    def test_existing_confident_vs_legacy(self):
        good = sr.classify_existing_signal(_item(), INDEX)
        self.assertTrue(good["confident"])
        self.assertEqual(good["signal_type"], "mass_production_or_design_win")
        bad = sr.classify_existing_signal(
            _item(title="I tamed my AMD Ryzen PC with this command-line tool", summary="noise"),
            INDEX,
        )
        self.assertFalse(bad["confident"])
        self.assertTrue(bad["legacy"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

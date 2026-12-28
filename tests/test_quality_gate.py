"""L1 质量门禁单测（R37 · V2）。

坏样例逐类断言被 fail/warn 命中；合格五段样例放行。任何人 `python -m unittest` 可复算。

跑法：
    python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from council import quality_gate, _qualified  # noqa: E402

GOOD = (
    "## 一、判断逐条判定\nJ1｜成立｜依据：现行条款可查，口径与地方执行一致。\n\n"
    "## 二、成本收益\n表格：路径｜支出｜权益｜净收益｜关键前提。\n\n"
    "## 三、可行性结论\n有条件可行；三条硬理由：政策口径明确、现金可覆盖、止损线清晰。\n\n"
    "## 四、争议清单分级\n🟡 地方执行口径需向经办机构书面核实。\n\n"
    "## 五、补充盲区\n1. 补贴资格年限需复核。\n"
)


class TestQualityGate(unittest.TestCase):
    def test_empty_fails(self):
        q = quality_gate("")
        self.assertFalse(q["pass"])
        self.assertIn("empty", q["fails"])

    def test_short_fails(self):
        q = quality_gate("可行。")
        self.assertFalse(q["pass"])
        self.assertIn("short", q["fails"])

    def test_english_fails_language(self):
        q = quality_gate(
            "Let me analyze the requirement. The user asks about policy. I will structure "
            "the answer per the requested format and list assumptions.")
        self.assertFalse(q["pass"])
        self.assertIn("language", q["fails"])

    def test_meta_fails(self):
        q = quality_gate(
            "用户要求我逐条判定每一项，我需要先理解材料背景，按照输出格式给出判断，"
            "本席专属部分再补充政策依据。我先把问题重新读一遍。")
        self.assertFalse(q["pass"])
        self.assertIn("meta", q["fails"])

    def test_repetition_fails(self):
        q = quality_gate("止损线。\n止损线。\n止损线。\n止损线。\n止损线。")
        self.assertFalse(q["pass"])
        self.assertIn("repetition", q["fails"])

    def test_truncated_is_warn_only(self):
        q = quality_gate(GOOD, finish_reason="length")
        self.assertTrue(q["pass"])  # 截断是 warn，不淘汰
        self.assertIn("truncated", q["warns"])

    def test_missing_structure_is_warn_only(self):
        text = "这是一段缺少五段标题的中文说明，内容足够长，但没有按一到五分段列出判断、收益、结论、争议与盲区。" * 3
        q = quality_gate(text)
        self.assertTrue(q["pass"])
        self.assertIn("structure", q["warns"])

    def test_good_passes(self):
        q = quality_gate(GOOD)
        self.assertTrue(q["pass"])
        self.assertEqual(q["fails"], [])

    def test_qualified_helper(self):
        good = {"ok": True, "quality": {"pass": True}}
        bad_ok = {"ok": True, "quality": {"pass": False, "fails": ["short"]}}
        not_ok = {"ok": False, "quality": {"pass": True}}
        self.assertTrue(_qualified(good))
        self.assertFalse(_qualified(bad_ok))
        self.assertFalse(_qualified(not_ok))


if __name__ == "__main__":
    unittest.main()

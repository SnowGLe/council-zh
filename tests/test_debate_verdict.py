"""F14 P0/P1 三档收口判定单测（可复算版）。

2026-12-10 verify 时补：原证据只有一份输出记录 unittest_debate_verdict.txt，
没有落成可重跑的测试文件，等于"结论在、判据不在"。本文件把 5 个既有用例
加 3 个边界用例固化下来，任何人 python -m unittest 即可复算。

跑法：
    python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from council import _debate_verdict, _first_anchor, _gap_text  # noqa: E402

NOANCHOR = "无锚点，待核"
ANCHOR = "〔ref: 条款3.2〕"


def r(round_no, side, rebut, anchor):
    return {"round": round_no, "side": side, "rebut": rebut, "anchor": anchor}


class TestDebateVerdict(unittest.TestCase):
    def test_empty_rounds_is_partial(self):
        self.assertEqual(_debate_verdict([]), "partial")

    def test_no_anchor_pro_is_counter_unresolved(self):
        rounds = [
            r(1, "counter", "条款3.2 写了等待期90天，原判断漏了", ANCHOR),
            r(1, "pro", "我仍认为可行", NOANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "counter_unresolved")

    def test_pro_accept_anchored_is_pro_rebutted(self):
        rounds = [
            r(1, "counter", "条款3.2 写了等待期90天", ANCHOR),
            r(1, "pro", "接受该反驳，无法证伪", ANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "pro_rebutted")

    def test_counter_no_anchor_is_partial(self):
        rounds = [
            r(1, "counter", "我觉得不太行", NOANCHOR),
            r(1, "pro", "接受（但攻击方无锚点）", NOANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "partial")

    def test_counter_no_anchor_pro_anchored_is_partial(self):
        rounds = [
            r(1, "counter", "我觉得不太行", NOANCHOR),
            r(1, "pro", "原文条款在这儿", ANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "partial")

    def test_not_accept_is_not_rebutted(self):
        """「不接受」里的「接受」不得被当成屈服——这是 v1 的真实坑。"""
        rounds = [
            r(1, "counter", "条款3.2 写了等待期90天", ANCHOR),
            r(1, "pro", "不接受该反驳，条款另有一条豁免", ANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "partial")

    def test_only_last_round_counts(self):
        """只看末轮：第一轮被驳倒、第二轮顶住了，不能算 pro_rebutted。"""
        rounds = [
            r(1, "counter", "条款3.2", ANCHOR),
            r(1, "pro", "接受", ANCHOR),
            r(2, "counter", "还是不对", ANCHOR),
            r(2, "pro", "条款4.1 有豁免", ANCHOR),
        ]
        self.assertEqual(_debate_verdict(rounds), "partial")


class TestAnchorAndGap(unittest.TestCase):
    def test_first_anchor_none(self):
        self.assertEqual(_first_anchor("没有标注的句子"), NOANCHOR)

    def test_first_anchor_hit(self):
        self.assertNotEqual(_first_anchor("见〔ref: 条款3.2〕"), NOANCHOR)

    def test_gap_text_three_branches(self):
        self.assertIn("无带锚点证据", _gap_text([], "partial"))
        self.assertIn("须改判", _gap_text([ANCHOR], "pro_rebutted"))
        self.assertIn("争议仍在", _gap_text([ANCHOR], "counter_unresolved"))
        self.assertIn("部分对上", _gap_text([ANCHOR], "partial"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
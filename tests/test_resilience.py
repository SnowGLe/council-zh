"""L0 选链逻辑单测（R37 · V1/V3）。

固化：主链可达走主链；主链不可达、Ollama 可达走 Ollama；均不可达为 none。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from council import _select_chain  # noqa: E402


def h(primary=False, ollama=False):
    return {"primary": {"reachable": primary}, "ollama": {"reachable": ollama}}


class TestSelectChain(unittest.TestCase):
    def test_primary_preferred(self):
        self.assertEqual(_select_chain(h(primary=True, ollama=True)), "primary")

    def test_fall_through_to_ollama(self):
        self.assertEqual(_select_chain(h(primary=False, ollama=True)), "ollama")

    def test_none_when_both_down(self):
        self.assertEqual(_select_chain(h(primary=False, ollama=False)), "none")


if __name__ == "__main__":
    unittest.main()

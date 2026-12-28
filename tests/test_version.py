"""版本号单源与 --version 冒烟。"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import council  # noqa: E402


class TestVersion(unittest.TestCase):
    def test_version_format(self):
        parts = council.__version__.split(".")
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(p.isdigit() for p in parts))

    def test_cli_version_flag(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "council.py"), "--version"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0)
        self.assertIn(council.__version__, r.stdout)


if __name__ == "__main__":
    unittest.main()
"""配置加载回归（R37 · WB 复核缺陷修复）。

固化：配置文件里的 fallback 段必须被合并进最终配置——min_chars /
ollama_endpoint / pool_api_key 等可被文件覆盖；未在文件中出现的 fallback
字段保留内置默认（浅合并不丢字段）。
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from council import load_config  # noqa: E402


class TestConfigLoadFallback(unittest.TestCase):
    def _load(self, data):
        fd, path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            return load_config(path)
        finally:
            os.remove(path)

    def test_fallback_section_merged_from_file(self):
        cfg = self._load({
            "gateway": {"endpoint": "http://127.0.0.1:8080/v1/chat/completions"},
            "fallback": {
                "min_chars": 99,
                "ollama_endpoint": "http://127.0.0.1:11434/test/v1/chat/completions",
                "pool_api_key": "test-key-pool",
            },
        })
        self.assertEqual(cfg["fallback"]["min_chars"], 99)
        self.assertEqual(cfg["fallback"]["ollama_endpoint"],
                         "http://127.0.0.1:11434/test/v1/chat/completions")
        self.assertEqual(cfg["fallback"]["pool_api_key"], "test-key-pool")
        # 文件未覆盖的 fallback 字段保留内置默认
        self.assertEqual(cfg["fallback"]["cn_ratio_min"], 0.5)
        self.assertTrue(cfg["fallback"]["enable_ollama"])
        self.assertEqual(cfg["fallback"]["ollama_model"], "qwen2.5:7b")
        # gateway 段仍正常合并（对照，未被 fallback 修复破坏）
        self.assertEqual(cfg["gateway"]["endpoint"],
                         "http://127.0.0.1:8080/v1/chat/completions")

    def test_fallback_absent_keeps_defaults(self):
        cfg = self._load({"gateway": {"timeout": 120}})
        self.assertEqual(cfg["fallback"]["min_chars"], 40)
        self.assertEqual(cfg["fallback"]["pool_api_key"], None)
        self.assertEqual(cfg["gateway"]["timeout"], 120)


if __name__ == "__main__":
    unittest.main()

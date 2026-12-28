# Changelog

本项目的公开版本记录。版本号唯一源：`council.py` 顶部的 `__version__`（`python council.py --version` 可查）。

## [2.4.0] — 2026-12-28

**R37 可靠性加固**

- L0 三通道探活矩阵（主网关 / 备用池 / 本地 Ollama）：记录可达性、错误类型、延迟，按可达性自动选链
- L1 输出质量门禁：拦空正文 / 过短 / 英文占比高 / 元讨论复述 / 无限重复；缺段与截断仅 warn
- 合格席 `qualified_seats` / 合格来源 `qualified_sources` 单独计数（按 `actual_model` 去重），低质席不进共识、互评、对抗
- L2 降级链：主网关 → 本地 Ollama 同框架席 → 人工席 → 保底缺口报告；每席记 `via` / `quality` / `upstream` / 延迟
- L3 全挂保底报告：探活矩阵 + 材料原样 + 「未采信任何模型判断」声明 + 待补动作，不崩、不编结论
- 配置文件 `fallback` 段浅合并（文件字段覆盖内置默认，环境变量优先）
- 新增 4 组单元测试（`tests/`，24 例）+ Windows 测试入口 `run_tests.cmd` + GitHub Actions CI

**采信门槛**：`qualified_seats` / `qualified_sources` < 3 时结论只能标"参考"，不得进 `adopted`。

## [2.0.0] — 2026-09-29

**首次开源（P0–P2 去个人化重构）**

- 零第三方依赖（纯标准库 + urllib，Python >= 3.9）
- 配置外部化：`config.yaml` / 环境变量 `COUNCIL_*`；`--mock` 无网关离线演示
- 六席立场矩阵 + 统一五段输出骨架；降级检测（`upstream == expected_upstream`）与有效席位
- 判定共识 / 封驳、结论生命周期（candidate → reviewed → adopted → rolled_back）
- F1 匿名互评轮（`--review-round`）、F2 证据锚点、F3 分歧表、F4 人工席（`--manual-seat` / `--import-manual`）、F5 对抗轮（`--debate`）
- 中英文 README、SECURITY.md、MIT LICENSE

[2.4.0]: https://github.com/SnowGLe/council-zh/releases/tag/v2.4.0
[2.0.0]: https://github.com/SnowGLe/council-zh
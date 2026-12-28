# council-zh · 中文多模型议政厅

**v2.4.0**（2026-12-28） · [更新日志 CHANGELOG.md](CHANGELOG.md) · Python ≥ 3.9

> 多模型交叉评审 CLI：把你的个人重要决策（保险/社保/职业/大额支出/经营判断）交给多个 LLM 席位从不同角度独立评审，再人工收敛。
> **零第三方依赖 · 任意 OpenAI 兼容端点 · 无网关也可演示（--mock）**
> English: [README.en.md](README.en.md)

源自个人实战项目（6 席评审中实测 3 席偷偷降级到同一模型、付费旗舰算错算式、免费模型答错政策）——单模型单轮输出对重要决策不可信，必须走结构化交叉验证。

---

## 为什么需要它

| 痛点 | 本工具的做法 |
|---|---|
| 单模型会顺着你的判断附和 | devil's advocate：把你的判断 J1..Jn 列出来，要求逐条证伪 |
| 多模型"各答一遍"仍可能同质化 | 六席立场矩阵：政策经办/财务决策/风险反脆弱/落地执行/独立复核/反方辩护，各占一角 |
| 模型偷偷降级到同一个 | **降级检测**：按 `upstream == 期望上游` 判定，输出「有效席位」数与采信权重提示 |
| 模型算错数字 | 数字铁律：每个数字标依据类型，人工只聚焦「推算需验算」项复算 |
| 分类漏项/重叠 | 结构铁律（MECE 自检）+ 六帽覆盖度表（白/黄/黑/红/绿/蓝思考模式是否齐） |
| 评审结论怎么落地 | 判定共识/封驳（任一席判错误→不可直接采纳）+ 结论生命周期（candidate→reviewed→applied→rolled-back） |

## 快速开始（5 分钟 · 无需任何 API）

```bash
python council.py --mock                            # 完整演示（六帽/分歧/封驳/生命周期）
python council.py --mock --review-round             # 再加匿名互评轮演示
python council.py --mock --debate                   # 再加对抗轮演示（封驳项二轮交锋，纯本地不联网）
python council.py --version                         # 查看版本号（council-zh 2.4.0）
python -m unittest discover -s tests -v             # 26 个单测，纯标准库，<1s
```

## 真实评审（配置任意 OpenAI 兼容端点）

```bash
# 1) 复制配置模板并填写
cp config.example.yaml config.yaml    # 填 gateway.endpoint（自建网关/OpenRouter/vLLM/Ollama 均可）
                                      # 填 seats 里每个 model 为你端点可用的模型名

# 2) 跑评审
python council.py --case examples/case_generic.md --judge examples/judge_generic.md
python council.py --case examples/case_generic.md --judge examples/judge_generic.md --review-round   # 开匿名互评轮
python council.py --case examples/case_generic.md --judge examples/judge_generic.md --manual-seat "独立复核"
# 人工席流程：生成 manual/独立复核.txt → 粘贴到网页旗舰模型 → 回复存 manual/独立复核.reply.md → 重跑：
python council.py --case examples/case_generic.md --judge examples/judge_generic.md --import-manual --manual-seat "独立复核"
```

或用环境变量（免配置文件）：

```bash
export COUNCIL_GW="http://127.0.0.1:8080/v1/chat/completions"   # 以你的网关端口为准
export COUNCIL_API_KEY="sk-xxx"          # 无鉴权端点可省略
python council.py --case case.md --judge judge.md
```

## 席位表（方法论资产 · 可自由改）

| 席位 | 立场 | 专属增补段 |
|---|---|---|
| 政策精算 | 经办机构视角（能不能办成） | 政策依据表：法规条款号 + 国家/地方口径区分 |
| 财务建模 | 决策者视角（值不值、何时回本） | 敏感性分析 ±10/20%、盈亏临界点 |
| 风险反脆弱 | 最坏情况假设者 | 事前验尸：3 段失败叙事 + 触发信号 + 止损线 |
| 落地执行 | 执行者视角（第一步做什么） | 首 30 天行动清单 + 里程碑 + 卡点预案 |
| 独立复核 | 独立顾问（找论证链断点） | 三角复核：红帽直觉 + SCAMPER 变体 + MECE 复核 |
| 反方辩护 | 反对者（失败最可能在哪） | 鱼骨图六类枚举 + 5Why 深挖 |

共享统一五段输出骨架（判断逐条判定/成本收益/可行性结论/争议清单分级/补充盲区），差异只在立场与增补段。

## 配置项速查

| 环境变量 | 作用 |
|---|---|
| `COUNCIL_GW` | 网关端点（OpenAI 兼容 /v1/chat/completions） |
| `COUNCIL_API_KEY` | 可选 Bearer key |
| `COUNCIL_TIMEOUT` / `COUNCIL_MAX_TOKENS` / `COUNCIL_WORKERS` / `COUNCIL_RETRY_ROUNDS` | 运行时参数 |
| `COUNCIL_OLLAMA_ENDPOINT` / `COUNCIL_OLLAMA_MODEL` / `COUNCIL_OLLAMA_KEY` | L2 本地 Ollama 旁路（主链失败/低质时同框架席换端点重试） |
| `COUNCIL_POOL_KEY` | 8317 免费池 key（未配置时探活记 no_key，不进自动选链） |
| `COUNCIL_MIN_CHARS` | 质量门最短字数阈值（默认 40） |
| `COUNCIL_ALERT_WEBHOOK` | 告警 webhook（降级/合格席位过低时推送，任意兼容格式） |

配置文件：`config.yaml` 的 `fallback` 段可设置上述兜底参数（`enable_ollama / ollama_endpoint / ollama_api_key / ollama_model / pool_endpoint / pool_api_key / min_chars / cn_ratio_min / probe_timeout`）；合并为字段级浅覆盖，文件未出现的字段保留内置默认，环境变量优先于配置文件。

### 可靠性降级链（R37）

评审前先跑三通道探活矩阵（主网关 / 8317 / 本地 Ollama），按可达性自动选链：
**主网关 → 本地 Ollama 同框架席 → 人工席 → 保底缺口报告**。

- 每席记录 `via`（primary / ollama / manual / fallback）、`upstream`、`quality`、延迟；低质席不进共识/互评/对抗。
- 质量门拦截空正文、过短、英文占比高、元讨论复述、无限重复；缺段与截断仅 warn 标红提示。
- 全部不可达时仍落结构化保底报告：探活矩阵、材料原样、"未采信任何模型判断"声明、待补动作；不生成新结论、不补编数字。

参数建议：`workers=3`（勿设 6，并发打满易触发上游降级）、`max_tokens=4000`（8000 易压垮长请求上游）。

## 安全规范（重要）

- **脱敏不可跳过**：送外部模型前剔除姓名/证件号/金额/住址/主体名称，只留决策必需的参数与约束。
- **密钥不入库**：config.example.yaml 只含占位值；`COUNCIL_API_KEY` 走环境变量。
- 输出中的外部论断默认视为「来源主张」，采用前自行核验（政府官网/一手文件）。

## Roadmap（P1 已实现 ✅）

- [x] F1 匿名互评轮：`--review-round`（评审席匿名点评其他席输出并排名；默认评审席 独立复核+反方辩护，`--review-seats` 可改；互评轮不评自己，匿名编号随机）
- [x] F2 证据锚点：输出规范强制每条纠正带 〔ref: 条款号|URL|文件锚点〕；摘要自动生成「证据锚点核验」表（锚点数/无锚点纠正提示）
- [x] F3 分歧表：摘要新增「分歧表」，各席可行性结论 + 🔴必核/🟡先推进项逐席汇总——人工只盯分歧行收敛
- [x] F4 clipboard 人工席：`--manual-seat` 生成提示文件、跳过 API；`--import-manual` 读回网页旗舰模型回复入席（无 API 用户也可参与评审）
- [x] F5 对抗轮：`--debate`（只对 🔴 封驳 / 🟡 需复核 判断项开二轮交锋，攻击=反方辩护、回应=政策精算+落地执行，`--debate-reply-seats` 可改、轮次上限 2；每条交锋必带 〔ref: ...〕，无锚点标「无锚点，待核」且不计入共识；结果落 JSON `debate_round` 字段 + 摘要「对抗轮」一节，给出 `counter_unresolved / pro_rebutted / partial` 收口判定与「是否须人工核实」；`--mock` 下为纯本地 dry-run，不发起任何网络请求）
- [ ] F5 真实网关 CI 冒烟（对抗轮已用本地假网关双分支验证，尚缺真实上游链路冒烟）
- [x] R37 可靠性加固：L0 三通道探活矩阵与自动选链；L1 输出质量门禁 + 合格席/合格来源单独计数；L2 主链→Ollama 同框架席→人工席降级；L3 全挂保底缺口报告（不崩、不编结论）

## 说明

- 由个人多模型评审系统去个人化而来；由个人维护，按需演进。
- License：MIT（见 LICENSE）。
- 语言：中文（方法论场景面向中文个人决策；欢迎英文 issue）。

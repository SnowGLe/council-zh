#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""council-zh · 中文多模型议政厅执行器（v2.4.0）

由个人多模型评审系统去个人化重构（v1.6 → 开源版）：
- 零第三方依赖：纯标准库 + urllib（Python >= 3.9）
- 配置全部外部化：config.json / config.yaml（同目录或 --config），或环境变量 COUNCIL_*
- --mock：无需任何网关/API，用 mock/manifest.json 预置输出跑通全部流程（演示/测试/CI）
- 核心治理保留：降级检测/有效席位、六帽覆盖度、判定共识/封驳、结论生命周期
- 告警插件化：COUNCIL_ALERT_WEBHOOK（通用 webhook，可选）

用法示例：
    python council.py --mock                              # 无网关演示全流程
    python council.py --case case.md --judge judge.md     # 真实评审（需配置网关）
    python council.py --case case.md --judge judge.md --config my.json
"""
import argparse, json, os, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

__version__ = "2.4.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ── 内置默认席位表（全占位，无个人痕迹；方法论资产可自由改）──────────────────
DEFAULT_SEATS = [
    ("政策精算", "your-model-1", "政策精算审计官：逐条验证判断的政策与算式正确性", "upstream-1",
     "立场：政策经办机构视角——从'能不能办成'而非'理论上可行'核对每项判断",
     "【本席专属·政策依据表】输出判断一/二/三所依据的现行法规名称+条款号，逐条区分国家规定与地方执行口径，无法确认的标待核实。"),
    ("财务建模", "your-model-2", "财务建模官：完整成本收益模型、临界点、争议分级", "upstream-2",
     "立场：决策者视角——以'这笔投入是否值得、什么时候回本'为唯一标尺",
     "【本席专属·敏感性分析】挑 3 个最关键变量，分别 ±10% 与 ±20% 测算对净收益的影响，标出盈亏临界点与回本区间。"),
    ("风险反脆弱", "your-model-3", "风险与反脆弱官：最坏情况、隐藏成本、不可逆的坑", "upstream-3",
     "立场：最坏情况假设者视角——假设一切顺利是幻觉，先问'哪里会崩'",
     "【本席专属·事前验尸】假设该方案已在 2 年后失败，从未来回看写 3 段失败叙事（每段 2-3 句：“当时是怎么一步步走到这里的”），各附：触发信号、影响程度、提前止损线。"),
    ("落地执行", "your-model-4", "落地路径官：可执行的步骤与岗位/渠道清单", "upstream-4",
     "立场：执行者视角——从'第一步具体做什么'反推方案可行性",
     "【本席专属·执行分解】输出首 30 天行动清单（具体到周），标出 3 个关键里程碑与各自的卡点预案。"),
    ("独立复核", "your-model-5", "第二意见：独立复核，专挑逻辑漏洞", "upstream-5",
     "立场：独立顾问视角——不站任何一方，只找论证链断点",
     "【本席专属·三角复核】①红帽直觉：抛开数字与法规，作为个人决策者你的直觉倾向与价值观判断是什么？哪些非理性因素（情绪/面子/家庭/风险偏好）会影响真实执行？②SCAMPER 变体：对现有方案做 2 个可比较的替代变形（替代/结合/调整/放大/缩小/其他用途/消除/重排中任选），说明与现方案的本质差异与代价。③MECE 复核：检查其他席位各段的分类是否互斥且穷尽，指出漏掉或重叠的类别。"),
    ("反方辩护", "your-model-6", "反方辩护人：专职攻击判断，不做政策事实判断", "upstream-6",
     "立场：反对者视角——若最终采纳此方案而失败，最可能是哪里出了问题",
     "【本席专属·鱼骨图推翻】按 目标设定/路径设计/资金测算/执行落地/外部环境/时间窗口 六类枚举失败原因（每类至少 1 条，类别互斥且尽量穷尽）；再对最重要的 2 条各追问“为什么”×2 层直到系统级根因，每层附一句证伪方法。"),
]

DEFAULT_CFG = {
    "gateway": {"endpoint": None, "api_key": None, "timeout": 150, "max_tokens": 4000,
                "temperature": 0.3, "workers": 3, "retry_rounds": 2, "retry_timeout": 200},
    # 可靠性兜底（R37）：主网关不可达时依次走本地 Ollama 旁路 → 人工席 → 保底缺口报告。
    # 全部 0 元、本机已有资源；不接付费模型。密钥走环境变量/配置，不写进示例文件。
    "fallback": {"enable_ollama": True,
                 "ollama_endpoint": "http://127.0.0.1:11434/v1/chat/completions",
                 "ollama_api_key": "ollama", "ollama_model": "qwen2.5:7b",
                 "pool_endpoint": "http://127.0.0.1:8317/v1/chat/completions", "pool_api_key": None,
                 "min_chars": 40, "cn_ratio_min": 0.5, "probe_timeout": 10},
    "alert": {"webhook": None},
    "mock": {"manifest": "mock/manifest.json"},
}

SYSTEM = ("你是资深的中国大陆政策精算与决策顾问。回答必须基于现行法规，"
          "区分「国家规定」与「地方执行口径」，不确定处明确标注为待核实。"
          "不预设评审人的方案是对的：必须同时列出支持与反对该方案的理由，"
          "并主动指出评审人没提到、但可能致命的反对点；不确定就标待核实，不圆场、不附和。"
          "不要输出思考过程，直接给结论。用简体中文。")

OUTPUT_SPEC = """
【篇幅约束】全文控制在 2500 字以内，宁简勿繁。表格优先，不要写套话和过渡句。
【数字铁律】每个关键数字或判断后必须标注依据类型：〔条款可查〕（现行法规/文件，可查证）/
〔数据可查〕（公开数据/系统记录，可查证）/〔推算需验算〕（模型测算，人工必须复算）。
【证据锚点铁律】每条纠正或关键数字必须带锚点 〔ref: URL|条款号|文件锚点〕；无锚点的纠正标「无锚点，待核」。
【结构铁律】每段输出内的分类清单必须过 MECE 自检：类别互斥（不重叠）+ 合起来穷尽（不漏项）；无法自检的标注「未穷尽」。
【输出格式（严格遵守，中文，不要输出思考过程）】
## 一、判断逐条判定
逐条：编号｜判定（成立/部分成立/错误）｜依据或纠正｜若错误，正确结论是什么

## 二、成本收益
表格：路径｜个人支出｜单位/主体支出｜个人实际到手权益｜净收益｜关键前提

## 三、可行性结论
可行 / 有条件可行 / 不可行。一句话结论 + 3 条最硬的理由 + 触发条件。

## 四、争议清单分级
三档表格（🔴必须书面核实 / 🟡影响成本可先推进 / ⚪已有定论）：
编号｜争议项｜档位｜去哪个部门问｜怎么问｜要什么形式的证据（书面答复/系统截图/文件字号）

## 五、补充盲区
我没想到的点，最多 5 条，按重要性排序。
"""

CONTROVERSY_SPEC = """
【争议与待确定事项】请补充遗漏项、去重，并按三档分级输出。
每项必须给出：应当去哪个部门、问什么问题、要什么形式的答复（书面/系统截图/文件字号）。
"""

REVIEW_PROMPT = """你是本次多模型议政厅的评审官。以下是本次评审中其他 {n} 个席位（匿名编号，仅随机编号、不代表真实身份）对同一决策方案的输出摘录。

请以最苛刻的标准独立评审每一份输出：
1) 对每个匿名席输出给出：一句话优点、最致命的 1 个缺陷、证据强度（强/中/弱）、缺陷是否有锚点〔ref: ...〕
2) 最后给出你的综合排名（第 1 到第 {n} 名）及一句话理由。
不要输出思考过程，用简体中文，表格优先。

【席位输出】
{body}
"""

DEBATE_COUNTER_PROMPT = """你是本次议政厅的【反方辩护】席，现进入对抗轮第 {round} 轮（攻击方）。

【争议判断】{judgement}
【首轮各席判定摘要】
{context}
【你上一轮的攻击（首轮为空）】
{prev}

要求：
1) 只打这一条判断，给出 1-2 个最致命漏洞，必须是上一轮没提过的新论据；
2) 每条必须带锚点 〔ref: 条款号|URL|文件锚点|数据源〕，拿不出锚点就写「无锚点，待核」，不得伪装成结论；
3) 180 字以内，简体中文，不输出思考过程。
"""

DEBATE_REBUT_PROMPT = """你是本次议政厅的【{seat}】席，现为对抗轮第 {round} 轮的回应方。

【争议判断】{judgement}
【攻击方（反方辩护）本轮意见】
{counter}
【你方首轮立场摘录】
{own}

要求：
1) 逐条回应：接受 / 部分接受 / 不接受，每条给锚点 〔ref: ...〕，无锚点写「无锚点，待核」；
2) 不接受必须给可查证据或可算数字，给不出就写「无法证伪，接受保留」，不许硬顶；
3) 180 字以内，简体中文，不输出思考过程。
"""

HAT_KEYWORDS = {
    "⬜ 白帽·事实依据": ["政策依据", "条款可查", "数据可查", "口径"],
    "🟨 黄帽·价值收益": ["成本收益", "净收益", "敏感性", "回本", "盈亏"],
    "⬛ 黑帽·风险批判": ["失败", "风险", "止损", "推翻", "证伪", "最坏"],
    "🟥 红帽·直觉价值观": ["直觉", "价值观", "情绪", "非理性", "感受"],
    "🟩 绿帽·创造替代": ["SCAMPER", "变体", "替代变形", "替代方案"],
    "🟦 蓝帽·过程复核": ["复核", "断点", "MECE", "分歧", "独立"],
}


def load_config(path=None):
    """加载配置：显式/同目录 config.json 或 config.yaml → 环境变量 COUNCIL_* → 内置默认。
    YAML 需已安装 PyYAML（非必需）；无 PyYAML 时自动回退 JSON/内置。"""
    cfg = json.loads(json.dumps(DEFAULT_CFG))  # deep copy
    if path is None:
        for cand in ("config.json", "config.yaml", "config.yml"):
            p = os.path.join(BASE_DIR, cand)
            if os.path.exists(p):
                path = p
                break
    if path and os.path.exists(path):
        try:
            if path.endswith((".yaml", ".yml")):
                import yaml  # 可选依赖
                data = yaml.safe_load(open(path, encoding="utf-8")) or {}
            else:
                data = json.load(open(path, encoding="utf-8"))
            if "gateway" in data:
                cfg["gateway"].update(data["gateway"])
            if "alert" in data:
                cfg["alert"].update(data["alert"])
            if "mock" in data:
                cfg["mock"].update(data["mock"])
            if "fallback" in data:
                cfg["fallback"].update(data["fallback"])
            if "seats" in data:
                cfg["seats"] = data["seats"]
            print(f"[config] 已加载 {path}")
        except ImportError:
            print("[config] ⚠️ 检测到 .yaml 配置但未安装 PyYAML，跳过（改用环境变量/内置）")
        except Exception as e:
            print(f"[config] ⚠️ 配置解析失败({str(e)[:80]})，改用环境变量/内置")
    # 环境变量覆盖
    envmap = {"COUNCIL_GW": ("gateway", "endpoint"), "COUNCIL_API_KEY": ("gateway", "api_key"),
              "COUNCIL_TIMEOUT": ("gateway", "timeout"), "COUNCIL_MAX_TOKENS": ("gateway", "max_tokens"),
              "COUNCIL_WORKERS": ("gateway", "workers"), "COUNCIL_RETRY_ROUNDS": ("gateway", "retry_rounds"),
              "COUNCIL_ALERT_WEBHOOK": ("alert", "webhook"),
              "COUNCIL_OLLAMA_ENDPOINT": ("fallback", "ollama_endpoint"),
              "COUNCIL_OLLAMA_KEY": ("fallback", "ollama_api_key"),
              "COUNCIL_OLLAMA_MODEL": ("fallback", "ollama_model"),
              "COUNCIL_POOL_KEY": ("fallback", "pool_api_key"),
              "COUNCIL_MIN_CHARS": ("fallback", "min_chars")}
    for env, (sec, key) in envmap.items():
        v = os.environ.get(env)
        if v:
            try:
                cfg[sec][key] = int(v) if key in ("timeout", "max_tokens", "workers", "retry_rounds", "min_chars") else v
            except ValueError:
                cfg[sec][key] = v
    return cfg


def build_seats(cfg):
    """从配置构造席位元组列表。"""
    seats = cfg.get("seats")
    if seats:
        return [(s["name"], s["model"], s["role"], s.get("expected_upstream", ""),
                 s["stance"], s["extra"]) for s in seats]
    return list(DEFAULT_SEATS)


def read_mock(cfg):
    """读取 mock/manifest.json 预置输出，构造 results（不发起任何网络请求）。"""
    path = cfg["mock"].get("manifest") or "mock/manifest.json"
    if not os.path.isabs(path):
        path = os.path.join(BASE_DIR, path)
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    seats = build_seats(cfg)
    results = []
    for seat in seats:
        name = seat[0]
        entry = m.get("seats", {}).get(name)
        if entry is None:
            raise SystemExit(f"[mock] manifest 缺席位: {name}")
        results.append({
            "seat": name, "req_model": seat[1], "role": seat[2],
            "expected_upstream": "mock", "stance": seat[4], "extra": seat[5],
            "ok": True, "output": entry.get("output", ""),
            "actual_model": entry.get("actual_model", f"mock/{name}"),
            "upstream": "mock", "latency_ms": entry.get("latency_ms", 0),
            "via": "mock", "finish_reason": None,
            "quality": {"pass": True, "fails": [], "warns": [], "checks": {},
                        "reasons": ["mock 预置输出，质量门豁免"]},
        })
    print(f"[mock] 已加载 {len(results)} 席预置输出（无网络请求）")
    return results


# ── L1 输出质量门禁（R37）─────────────────────────────────────────────
# 移植自 six_masters.py 的 looks_meta / cn_ratio 思路，补 repetition/structure/empty/short/truncated。
# 设计要点：meta 只看前 200 字词表命中，不看行数——五段结构化输出天然 >9 行，行数阈值会误杀合格长输出。
META_WORDS = ["用户要求", "我需要", "让我", "等等，", "严格三段", "字数限制", "这很棘手",
              "重新读", "本席专属", "核心判断三句", "按照要求", "输出格式", "≤", "不允许", "不许",
              "我先", "作为AI", "我需要先", "按照以下"]
HEADINGS = ["一、", "二、", "三、", "四、", "五、"]


def _cn_ratio(t):
    t = t or ""
    if not t:
        return 0.0
    return sum(1 for ch in t if "一" <= ch <= "鿿") / len(t)


def _repetition_ratio(t):
    """同一句在全文出现占比过高即判重复。"""
    lines = [l.strip() for l in (t or "").splitlines() if l.strip()]
    if len(lines) < 3:
        return 0.0
    from collections import Counter
    c = Counter(lines)
    return max(c.values()) / len(lines)


def _structure_heads(t):
    import re as _re
    return [h for h in HEADINGS if _re.search(rf"^##\s*{_re.escape(h)}", t or "", _re.M)]


def quality_gate(output, finish_reason=None, min_chars=40, cn_min=0.5):
    """对单席输出跑规则集，返回 {pass, fails, warns, checks, reasons}。

    fail：empty / short / language / meta / repetition —— 不计入合格席，进重试/旁路。
    warn：structure / truncated —— 不淘汰，但摘要标红提示人工复核。
    """
    t = (output or "").strip()
    checks, reasons = {}, []

    if not t:
        checks["empty"] = True
        reasons.append("空正文")
    else:
        checks["empty"] = False

    if len(t) < min_chars:
        checks["short"] = True
        reasons.append(f"过短(<{min_chars}字)")
    else:
        checks["short"] = False

    if t and _cn_ratio(t) < cn_min:
        checks["language"] = True
        reasons.append("中文占比过低(疑似英文思考链)")
    else:
        checks["language"] = False

    head = t[:200]
    if any(w in head for w in META_WORDS):
        checks["meta"] = True
        reasons.append("元讨论/复述要求")
    else:
        checks["meta"] = False

    rep = _repetition_ratio(t)
    if rep >= 0.5:
        checks["repetition"] = True
        reasons.append(f"重复率过高({rep:.0%})")
    else:
        checks["repetition"] = False

    heads = _structure_heads(t)
    if len(t) >= min_chars and len(heads) <= len(HEADINGS) - 2:
        checks["structure"] = "warn"
        reasons.append(f"五段结构缺失(仅{len(heads)}段)")
    else:
        checks["structure"] = "ok"

    if finish_reason == "length":
        checks["truncated"] = "warn"
        reasons.append("finish_reason=length 截断")
    else:
        checks["truncated"] = "ok"

    fails = [k for k, v in checks.items() if v is True]
    warns = [k for k, v in checks.items() if v == "warn"]
    return {"pass": not fails, "fails": fails, "warns": warns,
            "checks": checks, "reasons": reasons}


def _qualified(r):
    """合格席：HTTP 成功且质量门放行。低质席不进共识/互评/对抗统计。"""
    return bool(r.get("ok")) and bool(r.get("quality", {}).get("pass", False))


def probe_endpoints(cfg):
    """L0 健康探活矩阵：主网关 / 8317 免费池 / 本地 Ollama 三通道短 ping。

    返回 {channel: {reachable, latency_ms, error_kind, model, endpoint}}。
    error_kind ∈ ok / conn_refused / 401 / http_5xx / http_4xx / timeout / parse_error / skipped。
    只记录可达性与错误类型，不在此处做采信判断；选链由 main() 据可达性决定。
    """
    fb = cfg["fallback"]
    gw = cfg["gateway"]
    channels = {
        "primary": {"endpoint": gw.get("endpoint"), "api_key": gw.get("api_key"), "model": None},
        "pool8317": {"endpoint": fb.get("pool_endpoint"), "api_key": fb.get("pool_api_key"), "model": None},
        "ollama": {"endpoint": fb.get("ollama_endpoint"), "api_key": fb.get("ollama_api_key"),
                   "model": fb.get("ollama_model")},
    }
    timeout = fb.get("probe_timeout", 10)
    health = {}
    for name, ch in channels.items():
        rec = {"reachable": False, "latency_ms": None, "error_kind": "skipped",
               "model": ch.get("model"), "endpoint": ch.get("endpoint")}
        if not ch.get("endpoint"):
            rec["error_kind"] = "skipped"
            health[name] = rec
            continue
        if name == "pool8317" and not ch.get("api_key"):
            rec["error_kind"] = "no_key"
            health[name] = rec
            continue
        t0 = time.time()
        try:
            if name == "ollama":
                # 轻量探活：GET /api/tags，避免短对话触发模型冷加载导致误判超时
                import urllib.parse as _up
                p = _up.urlparse(ch["endpoint"])
                tags_url = f"{p.scheme}://{p.netloc}/api/tags"
                req = urllib.request.Request(tags_url, headers={"Content-Type": "application/json"}, method="GET")
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    d = json.loads(r.read().decode())
                models = [m.get("name") for m in d.get("models", [])]
                if models:
                    rec["reachable"] = True
                    rec["error_kind"] = "ok"
                    if ch.get("model") in models:
                        rec["model"] = ch["model"]
                    else:
                        rec["model"] = models[0]
                else:
                    rec["error_kind"] = "parse_error"
            else:
                body = json.dumps({"model": ch.get("model") or "probe",
                                   "messages": [{"role": "user", "content": "回复：ok"}],
                                   "max_tokens": 16, "temperature": 0}, ensure_ascii=False).encode()
                headers = {"Content-Type": "application/json"}
                if ch.get("api_key"):
                    headers["Authorization"] = "Bearer " + ch["api_key"]
                req = urllib.request.Request(ch["endpoint"], data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read().decode()
                d = json.loads(raw)
                _ = d.get("choices", [{}])[0].get("message", {}).get("content")
                rec.update({"reachable": True, "error_kind": "ok"})
        except urllib.error.HTTPError as e:
            rec["error_kind"] = "401" if e.code == 401 else ("http_5xx" if 500 <= e.code < 600 else "http_4xx")
        except urllib.error.URLError as e:
            reason = str(getattr(e, "reason", e)).lower()
            if "refused" in reason or "10061" in reason:
                rec["error_kind"] = "conn_refused"
            elif "timeout" in reason or "timed out" in reason:
                rec["error_kind"] = "timeout"
            else:
                rec["error_kind"] = "conn_refused"
        except (ValueError, json.JSONDecodeError):
            rec["error_kind"] = "parse_error"
        except Exception as e:
            rec["error_kind"] = type(e).__name__
        rec["latency_ms"] = round((time.time() - t0) * 1000)
        health[name] = rec
    return health


def _select_chain(health):
    """按探活结果选自动链路：primary 可达走主链，否则 Ollama，都不可达为 none。"""
    if health.get("primary", {}).get("reachable"):
        return "primary"
    if health.get("ollama", {}).get("reachable"):
        return "ollama"
    return "none"


def probe_upstreams(cfg, seats):
    """评审前上游拥堵探测：对非空期望上游发短 ping（15s 超时）。"""
    gw = cfg["gateway"]["endpoint"]
    print("[probe] 评审前上游探测（短 ping · 15s 超时）...")
    issues = []
    for seat in seats:
        name, model, role, expected, stance, extra = seat
        if not expected:
            continue
        body = json.dumps({"model": model,
                           "messages": [{"role": "user", "content": "回复：ok"}],
                           "max_tokens": 16, "temperature": 0}, ensure_ascii=False).encode()
        req = urllib.request.Request(gw, data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode())
            up = d.get("_gateway", {}).get("upstream")
            lat = round((time.time() - t0) * 1000)
            ok = (up == expected)
            print(f"  {name:<9} {'✅' if ok else '⚠️降级->%s' % up} ({lat}ms)")
            if not ok:
                issues.append(name)
        except Exception as e:
            print(f"  {name:<9} ❌ {str(e)[:60]}")
            issues.append(name)
    if len(issues) >= 2:
        print(f"🚨 探测发现 {len(issues)} 席主上游异常（{', '.join(issues)}），建议错峰或 --skip-probe 强行继续。")
    elif issues:
        print(f"⚠️ 探测发现 {len(issues)} 席异常（{', '.join(issues)}），其余正常。")
    else:
        print("✅ 主上游全部正常，可跑评审。")
    return issues


def _attach_quality(cfg, base):
    fb = cfg["fallback"]
    base["quality"] = quality_gate(base.get("output", ""), finish_reason=base.get("finish_reason"),
                                    min_chars=fb.get("min_chars", 40), cn_min=fb.get("cn_ratio_min", 0.5))
    return base


def _call_once(cfg, seat, prompt, timeout, endpoint, api_key, model, via, upstream_label=None):
    name, role, expected, stance, extra = seat[0], seat[2], seat[3], seat[4], seat[5]
    g = cfg["gateway"]
    body = json.dumps({"model": model,
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": f"你的评审角色：{role}\n你的评估立场：{stance}\n\n{prompt}\n\n{extra}"}],
                       "max_tokens": g["max_tokens"], "temperature": g["temperature"]},
                      ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    t0 = time.time()
    base = {"seat": name, "req_model": model, "role": role, "expected_upstream": expected,
            "stance": stance, "extra": extra, "via": via, "finish_reason": None}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode())
        choice = d["choices"][0]
        content = choice["message"]["content"]
        gm = d.get("_gateway", {})
        base.update({"ok": True, "output": content,
                     "actual_model": gm.get("actual_model") or model,
                     "upstream": gm.get("upstream") or upstream_label or via,
                     "finish_reason": choice.get("finish_reason")})
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode()[:400]
        except Exception:
            detail = ""
        base.update({"ok": False, "output": f"HTTP {e.code}: " + detail})
    except urllib.error.URLError as e:
        base.update({"ok": False, "output": f"URLError: {str(getattr(e, 'reason', e))[:300]}"})
    except Exception as e:
        base.update({"ok": False, "output": f"{type(e).__name__}: {str(e)[:300]}"})
    base["latency_ms"] = round((time.time() - t0) * 1000)
    return _attach_quality(cfg, base)


def call(cfg, seat, prompt, timeout):
    """主链调用：走 cfg.gateway.endpoint。"""
    g = cfg["gateway"]
    return _call_once(cfg, seat, prompt, timeout, g["endpoint"], g.get("api_key"),
                      seat[1], "primary")


def call_ollama(cfg, seat, prompt, timeout):
    """L2 本地 Ollama 旁路：复用席位立场/增补段，只换端点与模型，角度不丢。"""
    fb = cfg["fallback"]
    return _call_once(cfg, seat, prompt, timeout, fb["ollama_endpoint"], fb.get("ollama_api_key"),
                      fb.get("ollama_model") or seat[1], "ollama", upstream_label="local_ollama")


def notify_alert(cfg, text, fallback_path):
    """告警（可选插件）：配置了 webhook 则推送，否则落盘 _council_alert.json。"""
    webhook = cfg["alert"].get("webhook")
    if webhook:
        payload = {"msg_type": "text", "content": {"text": text}}
        try:
            req = urllib.request.Request(webhook,
                                         data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as r:
                resp = r.read().decode()
            code = json.loads(resp).get("code", 0) if resp else 0
            if code == 0:
                print("[alert] ✅ 告警已发送（webhook）")
                return
            print(f"[alert] ⚠️ webhook 返回错误码 {code}，转落盘")
        except Exception as e:
            print(f"[alert] ⚠️ webhook 发送失败({str(e)[:80]})，转落盘")
    with open(fallback_path, "w", encoding="utf-8") as f:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "alert": text},
                  f, ensure_ascii=False, indent=1)
    print(f"[alert] ⚠️ 告警已落盘: {fallback_path}")


def _degraded(r):
    return (not r.get("ok")) or (r.get("upstream") != r.get("expected_upstream"))


def _split_sections(output):
    import re as _re
    pat = _re.compile(r'^##\s*([一二三四五六]、[^\n]*)', _re.M)
    heads = list(pat.finditer(output))
    if not heads:
        return {"全文": output.strip()[:600]}
    sections = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(output)
        sections[m.group(1).strip()] = output[m.end():end].strip()[:1200]
    return sections


def _extract_judgements(output):
    import re
    res = {}
    m = re.search(r'##\s*一、[^\n]*\n(.*?)(?=\n##|\Z)', output, re.S)
    seg = m.group(1) if m else output
    for line in seg.splitlines():
        line = line.strip()
        m2 = re.match(r'[|\-* \t]*J?\s*(\d+)\s*[|｜.，,:：*\s]+(成立|部分成立|不成立|错误|部分)', line)
        if m2:
            res['J%s' % m2.group(1)] = m2.group(2)
    return res


def _hat_coverage(ok_results):
    """六帽覆盖度检查：启发式扫描各席输出关键词，供人工核对思考模式是否齐全。"""
    coverage = {hat: [] for hat in HAT_KEYWORDS}
    for r in ok_results:
        out = r.get("output", "")
        for hat, kws in HAT_KEYWORDS.items():
            if any(kw in out for kw in kws):
                coverage[hat].append(r["seat"])
    return coverage


def _verdicts(ok_results):
    """汇总各席 Jn 判定 → {J: {mark, votes}}；mark 即封驳三档，也是对抗轮的触发条件。"""
    from collections import defaultdict
    table = defaultdict(dict)
    for r in ok_results:
        for j, v in _extract_judgements(r["output"]).items():
            table[j][r["seat"]] = v
    out = {}
    for j in sorted(table, key=lambda x: int(x[1:])):
        votes = table[j]
        if any(v in ("错误", "不成立") for v in votes.values()):
            mark = "🔴 封驳"
        elif any(v in ("部分成立", "部分") for v in votes.values()):
            mark = "🟡 需复核"
        elif all(v == "成立" for v in votes.values()):
            mark = "✅ 一致成立"
        else:
            mark = "⚠️ 解析不全"
        out[j] = {"mark": mark, "votes": votes}
    return out


def _write_consensus(lines, ok_results):
    verdicts = _verdicts(ok_results)
    if not verdicts:
        lines += ["### 判定共识（封驳检查）",
                  "⚠️ 各席输出格式不可自动解析（未提取到 Jn 判定行），请人工对照「一、判断逐条判定」。", ""]
        return
    lines += ["### 判定共识（封驳检查）",
              "> 封驳规则：任一席判定「错误」→ 🔴 该判断不可直接采纳，须人工核实；",
              "> 存在「部分成立」且无错误 → 🟡 需复核后采纳；全席「成立」→ ✅ 可直接采信（数字仍须复算）。", ""]
    lines.append("| 判断 | 六席判定 | 共识 |")
    lines.append("|---|---|---|")
    for j, v in verdicts.items():
        votes = v["votes"]
        judge_list = " · ".join(
            f"{s}:{val}{'(降级)' if _degraded(next((r for r in ok_results if r['seat'] == s), {})) else ''}"
            for s, val in votes.items())
        lines.append(f"| {j} | {judge_list} | {v['mark']} |")
    lines.append("")
    lines.append("---")
    lines.append("")


def _seat_tuple(seats, name):
    for s in seats:
        if s[0] == name:
            return s
    return None


def review_round(cfg, seats, results, review_seats):
    """F1 匿名互评轮：指定评审席对其他合格席输出做匿名评审与排名（互评轮不评自己）。"""
    ok = [r for r in results if _qualified(r)]
    if len(ok) < 2:
        print("[review] ⚠️ 有效席少于 2，跳过互评轮")
        return []
    reviewers = [r for r in ok if r["seat"] in review_seats]
    if not reviewers:
        print(f"[review] ⚠️ 评审席 {review_seats} 均无有效输出，跳过互评轮")
        return []
    import random
    reviews = []
    for rv in reviewers:
        others = [r for r in ok if r["seat"] != rv["seat"]]
        random.shuffle(others)
        labels = {r["seat"]: "席" + chr(65 + i) for i, r in enumerate(others)}
        body = "\n\n".join(f"【{labels[r['seat']]}】\n{r['output'][:1500]}" for r in others)
        prompt = REVIEW_PROMPT.format(n=len(others), body=body)
        st = _seat_tuple(seats, rv["seat"])
        r = call(cfg, st, prompt, timeout=cfg["gateway"]["retry_timeout"]) if st else {"ok": False, "output": "（席位缺失）"}
        reviews.append({"reviewer": rv["seat"], "ok": r.get("ok", False), "output": r.get("output", ""),
                        "upstream": r.get("upstream"), "actual_model": r.get("actual_model"),
                        "latency_ms": r.get("latency_ms", 0), "mapping": labels})
        print(f"[review] {rv['seat']} 互评完成 {'✅' if r.get('ok') else '❌'} ({r.get('latency_ms', 0)}ms)")
    return reviews


def read_mock_reviews(cfg, review_seats):
    """mock 模式下读取 mock/review.json 预置互评输出。"""
    base = os.path.join(BASE_DIR, "mock")
    with open(os.path.join(base, "review.json"), encoding="utf-8") as f:
        m = json.load(f)
    reviews = []
    for seat in review_seats:
        e = m.get("reviews", {}).get(seat)
        if e:
            reviews.append({"reviewer": seat, "ok": True, "output": e.get("output", ""),
                            "upstream": "mock", "actual_model": f"mock/{seat}", "latency_ms": 0,
                            "mapping": e.get("mapping", {})})
    print(f"[mock] 已加载 {len(reviews)} 席互评预置输出")
    return reviews


def _first_anchor(text):
    """取第一条锚点；没有则返回「无锚点，待核」（对抗轮每条交锋必须过这一关）。"""
    for a, b in _extract_anchors(text or ""):
        v = (a or b or "").strip()
        if v:
            return v
    return "无锚点，待核"


def _judge_line(output, j):
    """从某席输出里抠出 Jn 那一行，用于 mock 对抗轮拼结构（不新增内容）。"""
    import re
    for line in (output or "").splitlines():
        if re.match(rf'^\s*[|\-* \t]*{j}\s*[|｜.，,:：*\s]', line):
            return line.strip()[:400]
    return ""


def _debate_verdict(rounds):
    """对抗轮收口判定：只看末轮，避免空转。

    - pro_rebutted：回应方带锚点且明确接受/无法证伪 → 原判断被驳倒，须改判
    - counter_unresolved：攻击方带锚点、回应方末轮无带锚点反驳 → 争议仍在，交人工核实
    - partial：其余情况（末轮攻击无锚点，或双方只部分对上）
    """
    if not rounds:
        return "partial"
    last = max(r.get("round", 0) for r in rounds)
    cur = [r for r in rounds if r.get("round") == last and r.get("side") == "counter"]
    pro = [r for r in rounds if r.get("round") == last and r.get("side") == "pro"]
    cur_anch = any(r.get("anchor") and r["anchor"] != "无锚点，待核" for r in cur)
    pro_anch = any(r.get("anchor") and r["anchor"] != "无锚点，待核" for r in pro)
    pro_text = " ".join(r.get("rebut", "") for r in pro)
    # 先剔掉「不接受」再判接受态，否则「不接受」里的「接受」会被当成屈服
    pro_text = pro_text.replace("不接受", "").replace("不 接受", "")
    if pro_anch and any(k in pro_text for k in ("接受", "无法证伪", "改判")):
        return "pro_rebutted"
    if cur_anch and not pro_anch:
        return "counter_unresolved"
    return "partial"


def _gap_text(anchored, verdict):
    """残留断点文案：无锚点 / 被驳倒 / 未消解 三种口径，避免 dry-run 与真实路径说法不一致。"""
    if not anchored:
        return "交锋全轮无带锚点证据，争议原样保留，须人工核实后再定档"
    if verdict == "pro_rebutted":
        return f"已捕获 {len(anchored)} 条锚点，回应方接受攻击，原判断须改判"
    if verdict == "counter_unresolved":
        return f"已捕获 {len(anchored)} 条锚点，回应方未带锚点反驳，争议仍在"
    return f"已捕获 {len(anchored)} 条锚点，双方仅部分对上，须人工核实后再定档"


def debate_round(cfg, seats, results, verdicts, max_rounds=2, reply_seats=("政策精算", "落地执行")):
    """F5 对抗轮：只对 🔴/🟡 判断项开二轮交锋（攻击=反方辩护，回应=政策精算/落地执行）。

    设计稿口径：轮次上限 2；每条交锋必须带锚点，无锚点标「无锚点，待核」且不计入共识；
    交锋结果写回结果 JSON 的 debate_round 字段，🔴/🟡 项未经人工核实不得转 adopted。
    """
    ok = [r for r in results if _qualified(r)]
    if len(ok) < 2:
        print("[debate] ⚠️ 合格席少于 2，跳过对抗轮")
        return []
    targets = [(j, v) for j, v in verdicts.items() if v["mark"] in ("🔴 封驳", "🟡 需复核")]
    if not targets:
        print("[debate] 无 🔴/🟡 判断项，跳过对抗轮")
        return []
    by_seat = {r["seat"]: r for r in ok}
    counter_seat = "反方辩护"
    reps = [s for s in reply_seats if s in by_seat]
    if counter_seat not in by_seat or not reps:
        print("[debate] ⚠️ 攻击席或回应席缺位，跳过对抗轮")
        return []
    out = []
    for j, v in targets:
        rec = {"judgement": j, "mark": v["mark"], "votes": v["votes"],
               "rounds": [], "residual_gap": "", "verdict": "", "requires_human": True}
        ctx = "\n".join(f"- {s}：{t}" for s, t in v["votes"].items())
        prev = ""
        for rd in range(1, max_rounds + 1):
            cp = DEBATE_COUNTER_PROMPT.format(round=rd, judgement=j, context=ctx, prev=prev or "（首轮）")
            st = _seat_tuple(seats, counter_seat)
            r = call(cfg, st, cp, timeout=cfg["gateway"]["retry_timeout"]) if st else {"ok": False, "output": ""}
            claim = (r.get("output") or "").strip()[:600]
            rec["rounds"].append({"round": rd, "side": "counter", "seat": counter_seat,
                                  "claim": claim, "anchor": _first_anchor(claim),
                                  "ok": r.get("ok", False), "upstream": r.get("upstream")})
            print(f"[debate] {j} 第{rd}轮 攻击 {'✅' if r.get('ok') else '❌'}")
            if not r.get("ok"):
                break
            prev = claim
            for rs in reps:
                pp = DEBATE_REBUT_PROMPT.format(round=rd, seat=rs, judgement=j,
                                                counter=claim, own=by_seat[rs]["output"][:1500])
                st = _seat_tuple(seats, rs)
                rr = call(cfg, st, pp, timeout=cfg["gateway"]["retry_timeout"]) if st else {"ok": False, "output": ""}
                rebut = (rr.get("output") or "").strip()[:600]
                rec["rounds"].append({"round": rd, "side": "pro", "seat": rs,
                                      "rebut": rebut, "anchor": _first_anchor(rebut),
                                      "ok": rr.get("ok", False), "upstream": rr.get("upstream")})
                print(f"[debate] {j} 第{rd}轮 回应({rs}) {'✅' if rr.get('ok') else '❌'}")
            if _debate_verdict(rec["rounds"]) == "pro_rebutted":
                break
        rec["verdict"] = _debate_verdict(rec["rounds"])
        anchored = [x["anchor"] for x in rec["rounds"] if x["anchor"] != "无锚点，待核"]
        rec["residual_gap"] = _gap_text(anchored, rec["verdict"])
        rec["requires_human"] = rec["verdict"] != "pro_rebutted"
        out.append(rec)
        print(f"[debate] {j} {v['mark']} → {rec['verdict']}（{len(rec['rounds'])} 条交锋）")
    return out


def mock_debate(results, verdicts, max_rounds=2, reply_seats=("政策精算", "落地执行")):
    """--mock 下的对抗轮 dry-run（P1）：只解析既有 mock 输出拼结构，不发起任何网络请求。

    结构照设计稿，内容为占位：二轮标「〔mock 二轮·未接网关〕」，不伪造新论据。
    """
    by_seat = {r["seat"]: r for r in results if r.get("ok")}
    targets = [(j, v) for j, v in verdicts.items() if v["mark"] in ("🔴 封驳", "🟡 需复核")]
    counter = by_seat.get("反方辩护")
    reps = [(s, by_seat[s]) for s in reply_seats if s in by_seat]
    if not targets or not counter or not reps:
        print("[mock-debate] 无 🔴/🟡 项或缺席，跳过对抗轮")
        return []
    spec_all = {}
    spec_path = os.path.join(BASE_DIR, "mock", "debate.json")
    if os.path.exists(spec_path):
        with open(spec_path, encoding="utf-8") as f:
            spec_all = (json.load(f) or {}).get("judgements", {})
    out = []
    for j, v in targets:
        rec = {"judgement": j, "mark": v["mark"], "votes": v["votes"], "rounds": [],
               "residual_gap": "", "verdict": "", "requires_human": True, "mock": True}
        spec = spec_all.get(j, {})
        base_claim = _judge_line(counter["output"], j) or "（反方辩护首轮未就该判断表态）"
        if spec.get("counter_anchor"):
            base_claim = f"{base_claim} 〔ref: {spec['counter_anchor']}〕"
        for rd in range(1, max_rounds + 1):
            claim = base_claim if rd == 1 else f"{base_claim}〔mock 二轮·未接网关〕"
            rec["rounds"].append({"round": rd, "side": "counter", "seat": "反方辩护",
                                  "claim": claim, "anchor": _first_anchor(claim),
                                  "ok": True, "upstream": "mock"})
            for s, r in reps:
                rebut = _judge_line(r["output"], j) or "（该席首轮未就本判断表态）"
                if spec.get("pro_note"):
                    rebut = f"{rebut}（{spec['pro_note']}）"
                if spec.get("pro_anchor"):
                    rebut = f"{rebut} 〔ref: {spec['pro_anchor']}〕"
                if rd > 1:
                    rebut = f"{rebut}〔mock 二轮·未接网关〕"
                rec["rounds"].append({"round": rd, "side": "pro", "seat": s,
                                      "rebut": rebut, "anchor": _first_anchor(rebut),
                                      "ok": True, "upstream": "mock"})
            if _debate_verdict(rec["rounds"]) == "pro_rebutted":
                break
        rec["verdict"] = _debate_verdict(rec["rounds"])
        anchored = [x["anchor"] for x in rec["rounds"] if x["anchor"] != "无锚点，待核"]
        rec["residual_gap"] = _gap_text(anchored, rec["verdict"])
        rec["requires_human"] = rec["verdict"] != "pro_rebutted"
        out.append(rec)
        print(f"[mock-debate] {j} {v['mark']} → {rec['verdict']}（{len(rec['rounds'])} 条交锋）")
    return out


def _write_debate(lines, debates):
    """F5 对抗轮摘要段：逐判断项并列交锋，标锚点与残留断点。"""
    if not debates:
        return
    lines += ["## 对抗轮（F5 · 封驳项二轮交锋）", "",
              "> 只对 🔴 封驳 / 🟡 需复核项开轮，轮次上限 2；每条交锋须带锚点，无锚点标「无锚点，待核」，不计入共识；",
              "> 🔴/🟡 项未人工核实前，结论停在 candidate/reviewed，不转 adopted。", ""]
    for d in debates:
        lines.append(f"### {d['judgement']} {d['mark']} → {d['verdict']}")
        lines.append("")
        lines.append("| 轮 | 方 | 席位 | 内容 | 锚点 |")
        lines.append("|---|---|---|---|---|")
        for r in d.get("rounds", []):
            body = (r.get("claim") or r.get("rebut") or "").replace("|", "｜").replace("\n", " ")[:160]
            lines.append(f"| {r['round']} | {'攻' if r['side'] == 'counter' else '应'} | {r['seat']} | {body} | {r['anchor']} |")
        lines += ["", f"- 残留断点：{d['residual_gap']}",
                  f"- 是否须人工核实：{'是' if d.get('requires_human') else '否（攻击已被带锚点回应收口）'}",
                  "", "---", ""]


LIFECYCLE_FLOW = {
    "candidate": ("reviewed",),
    "reviewed": ("adopted", "rolled_back"),
    "adopted": (),
    "rolled_back": (),
}
LIFECYCLE_CLOSED = ("verified", "dismissed")


def new_lifecycle():
    return {"status": "candidate", "history": [], "reviewed_at": None,
            "adopted": None, "rolled_back": None, "open_controversies": []}


def _controversy_row(output, j, marks):
    """从某席「四、争议清单分级」里挑出该判断那一行，取去问谁/怎么问/要什么证据。"""
    segs = _split_sections(output)
    four = segs.get("四、争议清单分级") or segs.get("四、争议清单") or ""
    rows = []
    for line in four.splitlines():
        line = line.strip()
        if not any(m in line for m in marks):
            continue
        if j in line:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 6:
                return {"dispute": cells[1], "ask_where": cells[3],
                        "how_to_ask": cells[4], "evidence_required": cells[5]}
            if len(cells) >= 4:
                return {"dispute": cells[1], "ask_where": cells[2], "how_to_ask": cells[3],
                        "evidence_required": "书面答复/文件字号/系统截图"}
            if len(cells) >= 3:
                return {"dispute": cells[1]}
        rows.append(line)
    # 该席争议表用数字编号（不是 Jn）时，只有唯一一条同档位才敢借用来当描述
    if len(rows) == 1:
        cells = [c.strip() for c in rows[0].strip("|").split("|")]
        if len(cells) >= 6:
            return {"dispute": cells[1], "ask_where": cells[3],
                    "how_to_ask": cells[4], "evidence_required": cells[5]}
        if len(cells) >= 4:
            return {"dispute": cells[1], "ask_where": cells[2], "how_to_ask": cells[3],
                    "evidence_required": "书面答复/文件字号/系统截图"}
        if len(cells) >= 3:
            return {"dispute": cells[1]}
    return {}


def build_controversies(verdicts, ok_results):
    """封驳闭环（缺口 2）：🔴/🟡 判断项自动进 open_controversies，带编号与取证要求。"""
    out = []
    for i, (j, v) in enumerate(verdicts.items(), 1):
        if v["mark"] not in ("🔴 封驳", "🟡 需复核"):
            continue
        marks = ("🔴",) if v["mark"].startswith("🔴") else ("🟡",)
        row = {}
        for r in ok_results:
            row = _controversy_row(r.get("output", ""), j, marks)
            if row:
                break
        out.append({"id": f"C{i}", "judgement": j, "mark": v["mark"],
                    "dispute": row.get("dispute") or f"{j} 判定未收敛",
                    "ask_where": row.get("ask_where") or "待指定（经办机构/财务/上游）",
                    "how_to_ask": row.get("how_to_ask") or "按判断项逐条书面确认",
                    "evidence_required": row.get("evidence_required") or "书面答复/文件字号/系统截图",
                    "status": "open", "resolved_at": None, "verified_by": None, "basis": None})
    return out


def advance_lifecycle(lc, to, actor, basis):
    """生命周期状态机（缺口 3）：只许相邻迁移；留 actor/at/from/to/basis；执行者不自验。"""
    if not actor:
        raise ValueError("必须指定 --actor：状态迁移要留操作人，执行者不自验")
    cur = lc.get("status", "candidate")
    if to not in LIFECYCLE_FLOW.get(cur, ()):
        raise ValueError(f"非法迁移：{cur} → {to}（允许：{'/'.join(LIFECYCLE_FLOW.get(cur, ())) or '无'}）")
    if to == "adopted":
        if actor in ("council", "doubao"):
            raise ValueError("非收口人不得把结论直接推到 adopted（执行者不自验，交 user/dsh/wb）")
        open_items = [c for c in lc.get("open_controversies", []) if c.get("status") not in LIFECYCLE_CLOSED]
        if open_items:
            raise ValueError("还有未核实的争议项：" + "、".join(f"{c['id']}{c['judgement']}" for c in open_items) + "，不能转 adopted")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    lc.setdefault("history", []).append({"actor": actor, "at": now, "from": cur, "to": to, "basis": basis or ""})
    lc["status"] = to
    if to == "reviewed":
        lc["reviewed_at"] = now
    elif to == "adopted":
        lc["adopted"] = now
    elif to == "rolled_back":
        lc["rolled_back"] = now
    return lc


def resolve_controversy(lc, cid, actor, basis, verdict="verified"):
    """人工核实回填：verified=核实通过并按结论修正 / dismissed=核实后判定不成立。"""
    if verdict not in LIFECYCLE_CLOSED:
        raise ValueError(f"非法结案档：{verdict}（只收 {'/'.join(LIFECYCLE_CLOSED)}）")
    if not actor or not basis:
        raise ValueError("结案要留 actor 与依据（--basis）")
    for c in lc.get("open_controversies", []):
        if c["id"] == cid or c["judgement"] == cid:
            c["status"] = verdict
            c["verified_by"] = actor
            c["basis"] = basis
            c["resolved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            return c
    raise ValueError(f"找不到争议项：{cid}")


def _lifecycle_cli(a):
    """--on <结果.json> 模式：只改生命周期，不重跑评审。"""
    path = os.path.abspath(a.on)
    if not os.path.exists(path):
        print(f"❌ 找不到结果文件：{path}")
        sys.exit(3)
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    lc = d.get("lifecycle") or new_lifecycle()
    try:
        if a.resolve:
            c = resolve_controversy(lc, a.resolve, a.actor, a.basis, a.verdict)
            print(f"[lifecycle] {c['id']} {c['judgement']} → {c['status']}（{a.actor}｜{a.basis}）")
        else:
            advance_lifecycle(lc, a.advance, a.actor, a.basis)
            print(f"[lifecycle] → {lc['status']}（{a.actor}）")
    except ValueError as e:
        print(f"❌ {e}")
        sys.exit(3)
    d["lifecycle"] = lc
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    print(json.dumps({"status": lc["status"],
                      "open": [c["id"] + c["judgement"] for c in lc.get("open_controversies", [])
                               if c["status"] not in LIFECYCLE_CLOSED]}, ensure_ascii=False))


def _write_lifecycle(lines, lc):
    if not lc:
        return
    lines += ["### 生命周期与封驳闭环（缺口 2/3）", "",
              f"- 状态：**{lc.get('status')}**｜复核 {lc.get('reviewed_at') or '—'}｜"
              f"采纳 {lc.get('adopted') or '—'}｜推翻 {lc.get('rolled_back') or '—'}",
              "", "| 编号 | 判断 | 档位 | 争议 | 去问谁 | 要什么证据 | 状态 |",
              "|---|---|---|---|---|---|---|"]
    for c in lc.get("open_controversies", []):
        lines.append(f"| {c['id']} | {c['judgement']} | {c['mark']} | {c['dispute'][:24]} | "
                     f"{c['ask_where'][:18]} | {c['evidence_required'][:18]} | {c['status']} |")
    lines += ["", "> 转档：`python council.py --on <结果.json> --advance reviewed --actor user --basis \"…\"`；",
              "> 结案：`--resolve C1 --actor user --basis \"已拿到书面答复\"`；🔴/🟡 未结案不得转 adopted（执行者不自验）。",
              "", "---", ""]


def _extract_anchors(output):
    import re
    return re.findall(r'〔ref:\s*([^〕]+)〕|\[ref:\s*([^\]]+)\]', output)


def _write_anchors(lines, ok_results):
    """F2 证据锚点核验：统计每席锚点数与无锚点纠正提示。"""
    lines += ["### 证据锚点核验（F2）", ""]
    lines.append("| 席位 | 锚点数 | 无锚点纠正 |")
    lines.append("|---|---|---|")
    for r in ok_results:
        out = r.get("output", "")
        anchors = [a or b for a, b in _extract_anchors(out)]
        flag = "⚠️" if ("无锚点" in out or "待核" in out) else ""
        lines.append(f"| {r['seat']} | {len(anchors)} | {flag} |")
    lines += ["", "> 锚点 = 〔ref: 条款号|URL|文件锚点〕；无锚点纠正须人工补证。", "", "---", ""]


def _extract_flag(four, flag):
    """从争议清单段提取含指定档位符号的行摘要。"""
    items = []
    for line in four.splitlines():
        line = line.strip()
        if flag in line:
            if "|" in line:
                parts = [p.strip() for p in line.strip("|").split("|")]
                item = parts[1] if len(parts) > 1 else line
            else:
                item = line
            items.append(item[:36])
    return "、".join(items[:3]) or "—"


def _write_divergence(lines, ok_results):
    """F3 分歧表：汇总各席可行性结论与争议档位，人工只盯分歧行。"""
    lines += ["### 分歧表（人工盯分歧行）", ""]
    lines.append("| 席位 | 可行性结论 | 🔴必核项 | 🟡先推进项 |")
    lines.append("|---|---|---|---|")
    for r in ok_results:
        segs = _split_sections(r["output"])
        c = (segs.get("三、可行性结论") or segs.get("三、可行性") or "").splitlines()
        first = c[0][:40] if c else "（未输出）"
        four = segs.get("四、争议清单分级") or ""
        red = _extract_flag(four, "🔴")
        yel = _extract_flag(four, "🟡")
        lines.append(f"| {r['seat']} | {first} | {red} | {yel} |")
    lines += ["", "> 逐行核实 🔴 项后再收敛；🟡 项可先推进但须记录。", "", "---", ""]


def _write_reviews(lines, reviews):
    """F1 互评轮摘要段：每评审席输出全文并列。"""
    if not reviews:
        return
    lines += ["## 互评轮（F1 · 匿名互评）", "",
              "> 各评审席对其他席输出匿名点评并排名；排名是信号不是裁决，人工结合分歧表收敛。", ""]
    for rv in reviews:
        flag = "✅" if rv.get("ok") else "❌"
        mp = rv.get("mapping") or {}
        map_str = " · ".join(f"{k}={v}" for k, v in mp.items()) if mp else "（随机匿名，身份映射仅人工可查）"
        lines.append(f"### [评审官 {rv['reviewer']}] {flag} ({rv.get('upstream')})")
        lines.append(f"> 匿名映射：{map_str}")
        lines.append(rv.get("output", "（无输出）"))
        lines.append("")
    lines.append("---")
    lines.append("")


def _render_health(lines, health):
    """L0 探活矩阵摘要段：三通道可达性、错误类型、延迟。"""
    if not health:
        return
    lines += ["### 通道探活矩阵（L0）", ""]
    lines.append("| 通道 | 可达 | 错误类型 | 延迟 | 模型/端点 |")
    lines.append("|---|---|---|---|---|")
    for name, rec in health.items():
        lat = rec.get("latency_ms")
        lat_str = f"{lat}ms" if lat is not None else "—"
        lines.append(f"| {name} | {'✅' if rec.get('reachable') else '❌'} | {rec.get('error_kind')} | "
                     f"{lat_str} | {rec.get('model') or rec.get('endpoint')} |")
    lines.append("")


def _write_fallback_report(lines, health, chain, materials, results):
    """L3 保底缺口报告：无合格模型输出时仍落结构化报告，不编新结论/新数字。"""
    lines += ["## ⚠️ 保底缺口报告（无合格模型输出）", "",
              "> 本次没有通过质量门禁的模型席位，**未采信任何模型判断，结论不可采纳**。",
              "> 本报告不生成新结论、不补编数字；下列材料原样保留，待通道恢复或人工补席后重跑。", ""]
    _render_health(lines, health)
    lines += [f"- 自动运行链：**{chain or 'unknown'}**", ""]
    lines += ["### 各席状态", ""]
    lines.append("| 席位 | 状态 | via | 失败/拦截原因 |")
    lines.append("|---|---|---|---|")
    for r in results:
        q = r.get("quality", {})
        reason = "；".join(q.get("reasons", [])) or str(r.get("output", ""))[:40]
        lines.append(f"| {r.get('seat')} | {'拦截' if r.get('ok') else '失败'} | {r.get('via')} | {reason[:60]} |")
    lines.append("")
    if materials:
        lines += ["### 已提交材料（原样留存）", "", "**背景材料**：", "```",
                  (materials.get("case") or "（缺）")[:2000], "```",
                  "**待审判断**：", "```", (materials.get("judge") or "（缺）")[:2000], "```", ""]
    lines += ["### 待补动作", "",
              "1. 恢复主网关进程或确认其地址/端口；",
              "2. 检查 8317 免费池密钥是否就位；",
              "3. 确认本地 Ollama（11434）在线且兜底模型已加载；",
              "4. 人工补席：把网页旗舰模型回复粘贴到 manual/<席>.reply.md 后 --import-manual 重跑；",
              "5. 通道恢复后重跑本评审；合格席达到门槛前结论停留在 candidate/reviewed，不得转 adopted。", ""]


def _write_summary(results, out, reviews=None, debates=None, lifecycle=None,
                   health=None, chain="", qualified=None, materials=None):
    base_dir = os.path.dirname(os.path.abspath(out))
    summary_path = os.path.join(base_dir, "_council_summary.md")
    health = health or {}
    materials = materials or {}
    if qualified is None:
        qualified = [r for r in results if _qualified(r)]
    low = [r for r in results if r.get("ok") and not _qualified(r)]
    total = len(results)
    lines = [f"# 中文多模型议政厅 · 席位对照摘要（{time.strftime('%Y-%m-%d %H:%M:%S')}）", "",
             "> 用途：人工收敛辅助。各席对同一段的输出并列对照，先看分歧再看结论。",
             "> ⚠️ 未做自动裁决：每席均可能是错的，'一致'不代表正确，请结合数字铁律复核。", "",
             f"- 运行链：**{chain or '—'}**｜合格席位：**{len(qualified)}/{total}**｜质量拦截：{len(low)}", ""]
    _render_health(lines, health)
    if not qualified:
        _write_fallback_report(lines, health, chain, materials, results)
    else:
        if low:
            lines += ["### 质量拦截席（不进共识/互评/对抗，仅列原因）", ""]
            lines.append("| 席位 | via | 拦截原因 |")
            lines.append("|---|---|---|")
            for r in low:
                q = r.get("quality", {})
                lines.append(f"| {r['seat']} | {r.get('via')} | {'；'.join(q.get('reasons', []))} |")
            lines += ["", "---", ""]
    ok_results = qualified
    if not ok_results:
        pass
    else:
        # 0) 六帽覆盖度
        cov = _hat_coverage(ok_results)
        lines += ["### 六帽覆盖度（思考模式自检）", ""]
        lines.append("| 帽子 | 覆盖席位 | 提示 |")
        lines.append("|---|---|---|")
        for hat, seats in cov.items():
            if not seats:
                tip = "❌ 缺角：人工须补问该视角"
            elif hat.startswith("🟥") or hat.startswith("🟩"):
                tip = "✅ v1.6 新增维度已覆盖"
            else:
                tip = ""
            lines.append(f"| {hat} | {'、'.join(seats) if seats else '—'} | {tip} |")
        lines += ["", "> 红帽（直觉/价值观）与绿帽（创造/替代）为新增思考维度；无席覆盖即本次评审缺角，人工收敛时须补问。",
                  "", "---", ""]
        # 1.5) 证据锚点核验（F2）
        _write_anchors(lines, ok_results)
        # 1.6) 分歧表（F3）
        _write_divergence(lines, ok_results)
        # 1) 判定共识
        _write_consensus(lines, ok_results)
        # 2) 可行性结论速览
        lines += ["### 可行性结论速览", ""]
        for r in ok_results:
            segs = _split_sections(r["output"])
            c = segs.get("三、可行性结论") or segs.get("三、可行性") or "（未输出）"
            first_line = c.splitlines()[0][:60] if c else "（未输出）"
            lines.append(f"- **{r['seat']}**（{r.get('upstream')}）：{first_line}")
        lines += ["", "---", ""]
        # 3) 各段六席并列
        skeleton = list(_split_sections(ok_results[0]["output"]).keys())
        for sec in skeleton:
            lines.append(f"## {sec}")
            for r in ok_results:
                segs = _split_sections(r["output"])
                text = segs.get(sec, "（本席未输出该段）")
                flag = "✅" if not _degraded(r) else "⚠️降级"
                lines.append(f"### [{r['seat']}] {flag} ({r.get('upstream')})")
                lines.append(text)
                lines.append("")
            lines.append("---")
            lines.append("")
        # 对抗轮（F5）先于互评轮展示：先看封驳项有没有被驳倒
        _write_lifecycle(lines, lifecycle)
        _write_debate(lines, debates or [])
        # 互评轮（F1）最后展示
        _write_reviews(lines, reviews or [])
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[summary] 席位对照摘要已生成: {summary_path}")


def main():
    ap = argparse.ArgumentParser(description="council-zh · 中文多模型议政厅（多模型交叉评审）")
    ap.add_argument("--version", action="version", version=f"council-zh {__version__}")
    ap.add_argument("--case", help="脱敏背景材料文件（--mock 时可选）")
    ap.add_argument("--judge", help="已形成的判断 J1..Jn 文件（--mock 时可选）")
    ap.add_argument("--out", default="", help="结果 JSON 输出路径（默认当前目录）")
    ap.add_argument("--workers", type=int, default=None, help="并发席数（默认取配置，勿设 6）")
    ap.add_argument("--skip-probe", action="store_true", help="跳过评审前上游拥堵探测")
    ap.add_argument("--mock", action="store_true", help="演示模式：读 mock/manifest.json，不发起任何网络请求")
    ap.add_argument("--config", default="", help="配置文件路径（config.json 或 config.yaml）")
    ap.add_argument("--review-round", action="store_true", help="F1 匿名互评轮：评审席匿名点评其他席输出并排名")
    ap.add_argument("--review-seats", default="独立复核,反方辩护", help="互评轮评审席（逗号分隔，默认 独立复核,反方辩护）")
    ap.add_argument("--manual-seat", default="", help="F4 人工席：指定席跳过 API，生成 manual/<name>.txt 提示文件（逗号分隔）")
    ap.add_argument("--import-manual", action="store_true", help="F4 读回 manual/<name>.reply.md 填充人工席输出")
    ap.add_argument("--debate", action="store_true", help="F5 对抗轮：对 🔴/🟡 判断项开二轮交锋（攻击=反方辩护，回应=政策精算/落地执行）")
    ap.add_argument("--debate-rounds", type=int, default=2, help="对抗轮轮次上限（默认 2，勿调大）")
    ap.add_argument("--debate-reply-seats", default="政策精算,落地执行", help="对抗轮回应席（逗号分隔）")
    ap.add_argument("--on", default="", help="生命周期模式：在已有结果 JSON 上转档/结案，不重跑评审")
    ap.add_argument("--advance", default="", help="目标状态：reviewed / adopted / rolled_back（只许相邻迁移）")
    ap.add_argument("--resolve", default="", help="结案争议项：C1 或 J2")
    ap.add_argument("--verdict", default="verified", help="结案档：verified / dismissed")
    ap.add_argument("--actor", default="", help="操作人（user/dsh/wb…），状态迁移必填：执行者不自验")
    ap.add_argument("--basis", default="", help="迁移/结案依据")
    a = ap.parse_args()

    if a.on:
        _lifecycle_cli(a)
        return

    cfg = load_config(a.config or None)
    if a.workers:
        cfg["gateway"]["workers"] = a.workers
    seats = build_seats(cfg)
    health, chain, materials = {}, "mock", {}

    if a.mock:
        results = read_mock(cfg)
        out = a.out or os.path.join(BASE_DIR, "council_mock_result.json")
        review_rounds = []
        if a.review_round:
            review_rounds = read_mock_reviews(cfg, [s.strip() for s in a.review_seats.split(",") if s.strip()])
    else:
        gw = cfg["gateway"].get("endpoint")
        if not gw:
            print("❌ 未配置网关端点。两种方式：\n"
                  "  ① 复制 config.example.yaml 为 config.yaml 并填写 endpoint\n"
                  "  ② 设环境变量 COUNCIL_GW\n"
                  "  或先体验演示：python council.py --mock")
            sys.exit(2)
        if not (a.case and a.judge):
            print("❌ 真实评审需要 --case 与 --judge（或使用 --mock 演示）")
            sys.exit(2)
        case = open(a.case, encoding="utf-8").read()
        judge = open(a.judge, encoding="utf-8").read()
        prompt = f"{case}\n\n{judge}\n{CONTROVERSY_SPEC}\n{OUTPUT_SPEC}"
        materials = {"case": case, "judge": judge}

        # L0 探活矩阵（主网关 / 8317 免费池 / 本地 Ollama），用于自动选链
        health = {}
        try:
            health = probe_endpoints(cfg)
            for name, rec in health.items():
                print(f"  [probe:{name}] {'✅' if rec['reachable'] else '❌'} "
                      f"{rec['error_kind']} {rec['latency_ms']}ms")
            chain = _select_chain(health)
            print(f"[chain] 自动选链 -> {chain}")
        except Exception as e:
            print(f"[probe] ⚠️ 探活异常({str(e)[:60]})，按主链继续")
            health, chain = {}, "primary"
        if not a.skip_probe:
            try:
                probe_upstreams(cfg, seats)
            except Exception as e:
                print(f"[probe] ⚠️ 上游拥堵探测异常({str(e)[:60]})，继续评审")

        out = a.out or f"council_result_{time.strftime('%Y%m%d_%H%M%S')}.json"
        out = os.path.abspath(out)
        # F4 人工席：拆分 API 席与人工席
        manual_names = [s.strip() for s in a.manual_seat.split(",") if s.strip()] if a.manual_seat else []
        manual_dir = os.path.join(os.path.dirname(os.path.abspath(out)) or ".", "manual")
        os.makedirs(manual_dir, exist_ok=True)
        run_seats = [s for s in seats if s[0] not in manual_names]
        pending = [s for s in seats if s[0] in manual_names]

        def _first_call(s, timeout):
            return call_ollama(cfg, s, prompt, timeout) if chain == "ollama" else call(cfg, s, prompt, timeout)

        with ThreadPoolExecutor(max_workers=min(cfg["gateway"]["workers"], len(run_seats))) as ex:
            futs = [ex.submit(_first_call, s, cfg["gateway"]["timeout"]) for s in run_seats]
            results = [f.result() for f in futs]
        # 同端点重试（对象改为非合格席：HTTP 失败或质量门 fail）
        for attempt in range(cfg["gateway"]["retry_rounds"]):
            bad_idx = [i for i, r in enumerate(results) if not _qualified(r)]
            if not bad_idx:
                break
            print(f"\n第 {attempt + 1} 轮重试 {len(bad_idx)} 席（串行 timeout={cfg['gateway']['retry_timeout']}s）："
                  f"{[results[i]['seat'] for i in bad_idx]}")
            for i in bad_idx:
                r = _first_call(run_seats[i], timeout=cfg["gateway"]["retry_timeout"])
                r["retries"] = attempt + 1
                results[i] = r
                print(f"  {'✅' if _qualified(r) else '❌'} {r['seat']:<9} via={r.get('via')} "
                      f"upstream={r.get('upstream')}")
        # L2 旁路：主链下仍非合格的席，走本地 Ollama 同框架席重试一次（只换端点/模型，立场不丢）
        if (chain == "primary" and cfg["fallback"].get("enable_ollama")
                and health.get("ollama", {}).get("reachable")):
            for i, r in enumerate(results):
                if not _qualified(r):
                    ol = call_ollama(cfg, run_seats[i], prompt, timeout=cfg["gateway"]["retry_timeout"])
                    ol["retries"] = (r.get("retries") or 0) + 1
                    ol["fallback"] = "ollama"
                    results[i] = ol
                    print(f"  [ollama 旁路] {ol['seat']:<9} {'✅合格' if _qualified(ol) else '❌仍不合格'}")
        # F4 人工席：读回 reply 或生成提示文件（pending 席不参与 API 重试）
        for s in pending:
            reply_path = os.path.join(manual_dir, s[0] + ".reply.md")
            if a.import_manual and os.path.exists(reply_path):
                with open(reply_path, encoding="utf-8") as f:
                    content = f.read()
                results.append({"seat": s[0], "req_model": "manual", "role": s[2], "expected_upstream": "manual",
                                "stance": s[4], "extra": s[5], "ok": True, "output": content,
                                "actual_model": "manual/" + s[0], "upstream": "manual", "latency_ms": 0,
                                "via": "manual", "finish_reason": None,
                                "quality": {"pass": True, "fails": [], "warns": [], "checks": {},
                                            "reasons": ["人工席读回，质量门豁免"]}})
                print(f"[manual] ✅ 已读回 {s[0]}（manual/{s[0]}.reply.md）")
            else:
                tip_path = os.path.join(manual_dir, s[0] + ".txt")
                with open(tip_path, "w", encoding="utf-8") as f:
                    f.write(f"【系统】{SYSTEM}\n\n【你的评审角色】{s[2]}\n【你的评估立场】{s[4]}\n\n{prompt}\n\n【本席专属要求】{s[5]}")
                results.append({"seat": s[0], "req_model": "manual", "role": s[2], "expected_upstream": "manual",
                                "stance": s[4], "extra": s[5], "ok": False,
                                "output": "（待人工填写：把模型回复粘贴到 manual/<name>.reply.md，重跑时加 --import-manual）",
                                "actual_model": None, "upstream": None, "latency_ms": 0, "manual_pending": True,
                                "via": "manual", "finish_reason": None, "quality": quality_gate("", None)})
                print(f"[manual] ⚠️ 已生成提示文件 manual/{s[0]}.txt；请把回复粘贴到 manual/{s[0]}.reply.md 后重跑 --import-manual")
        # F1 匿名互评轮（评审席仅取有效席，天然排除 pending/降级席）
        review_rounds = []
        if a.review_round:
            review_rounds = review_round(cfg, run_seats, results,
                                         [s.strip() for s in a.review_seats.split(",") if s.strip()])

    # 有效/合格席位统计：effective 为旧口径（HTTP 成功按模型去重）；qualified 为质量门放行口径
    qualified = [r for r in results if _qualified(r)]
    qualified_seats = len(qualified)
    qualified_sources = len({r.get("actual_model") for r in qualified if r.get("actual_model")})
    tally = {}
    for r in results:
        if r.get("ok"):
            tally[r.get("actual_model")] = tally.get(r.get("actual_model"), 0) + 1
    effective = len([k for k in tally])
    warned = [k for k, v in tally.items() if v >= 3]
    for r in results:
        q = r.get("quality", {})
        qtag = "✅合格" if _qualified(r) else ("⚠️质量拦截" if r.get("ok") else "❌失败")
        print(f"[{r['seat']:<9}] {qtag} via={r.get('via')} lat={r['latency_ms']:>6}ms "
              f"req={r['req_model']:<22} upstream={r.get('upstream')} actual={r.get('actual_model')} "
              f"fails={','.join(q.get('fails', [])) or '-'}")
    print(f"\n合格席位 = {qualified_seats}/{len(seats)}（合格来源 {qualified_sources}）；"
          f"旧口径有效席 = {effective}/{len(seats)}")
    if warned:
        print(f"⚠️ 降级告警：{warned} 各占 >=3 席，本次采信权重需下调")

    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    # F5 对抗轮：只对 🔴/🟡 项开轮；mock 走纯本地 dry-run，不碰网关；输入仅取合格席
    verdicts = _verdicts(qualified)
    debates = []
    if a.debate:
        reply_seats = tuple(s.strip() for s in a.debate_reply_seats.split(",") if s.strip())
        rounds_cap = max(1, min(2, a.debate_rounds))
        if a.mock:
            debates = mock_debate(results, verdicts, rounds_cap, reply_seats)
        else:
            debates = debate_round(cfg, seats, results, verdicts, rounds_cap, reply_seats)
    lifecycle = new_lifecycle()
    lifecycle["open_controversies"] = build_controversies(verdicts, qualified)
    fallback_report = (qualified_seats == 0 and not a.mock)
    json.dump({
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "chain": chain,
        "endpoint_health": health,
        "qualified_seats": qualified_seats,
        "qualified_sources": qualified_sources,
        "effective_seats": effective,
        "degraded_warning": warned,
        "fallback_report": fallback_report,
        "materials": materials,
        "results": results,
        "review_round": review_rounds,
        "debate_round": debates,
        "lifecycle": lifecycle,
    }, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n结果 -> {out}")
    if qualified_seats <= 3:
        print("🚨 合格席位 <=3，结论不可直接采信。请检查网关/上游状态或补人工席。")

    # 告警（可选）：触发条件纳入合格席不足与全挂保底
    if warned or qualified_seats <= 3 or fallback_report:
        alert_text = (f"【议政厅告警】\n时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                      f"运行链：{chain}｜合格席位：{qualified_seats}/{len(seats)}｜旧口径有效席：{effective}/{len(seats)}\n"
                      f"降级模型：{', '.join(warned) if warned else '无（合格席位过低）'}\n"
                      f"席位明细：\n" + "\n".join(
                          f"  {r['seat']}: {'✅合格' if _qualified(r) else '⚠️拦截/失败'} "
                          f"via={r.get('via')} req={r['req_model']} upstream={r.get('upstream')} "
                          f"actual={r.get('actual_model')} {r['latency_ms']}ms "
                          f"fails={','.join(r.get('quality', {}).get('fails', [])) or '-'}" for r in results))
        fallback = os.path.join(os.path.dirname(os.path.abspath(out)), "_council_alert.json")
        notify_alert(cfg, alert_text, fallback)

    try:
        _write_summary(results, out, review_rounds, debates, lifecycle,
                       health=health, chain=chain, qualified=qualified, materials=materials)
    except Exception as e:
        print(f"[summary] ⚠️ 摘要生成失败({str(e)[:80]})，不影响主结果")


if __name__ == "__main__":
    main()

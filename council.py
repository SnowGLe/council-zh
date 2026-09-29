#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""council-zh · 中文多模型议政厅执行器（开源版 P0）

从个人项目 beichen-council v1.6 去个人化重构：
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
    "alert": {"webhook": None},
    "mock": {"manifest": "mock/manifest.json"},
}

SYSTEM = ("你是资深的中国大陆政策精算与决策顾问。回答必须基于现行法规，"
          "区分「国家规定」与「地方执行口径」，不确定处明确标注为待核实。"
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
              "COUNCIL_ALERT_WEBHOOK": ("alert", "webhook")}
    for env, (sec, key) in envmap.items():
        v = os.environ.get(env)
        if v:
            try:
                cfg[sec][key] = int(v) if key in ("timeout", "max_tokens", "workers", "retry_rounds") else v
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
        })
    print(f"[mock] 已加载 {len(results)} 席预置输出（无网络请求）")
    return results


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


def call(cfg, seat, prompt, timeout):
    name, model, role, expected, stance, extra = seat
    g = cfg["gateway"]
    body = json.dumps({"model": model,
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": f"你的评审角色：{role}\n你的评估立场：{stance}\n\n{prompt}\n\n{extra}"}],
                       "max_tokens": g["max_tokens"], "temperature": g["temperature"]},
                      ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if g.get("api_key"):
        headers["Authorization"] = "Bearer " + g["api_key"]
    req = urllib.request.Request(g["endpoint"], data=body, headers=headers, method="POST")
    t0 = time.time()
    base = {"seat": name, "req_model": model, "role": role, "expected_upstream": expected,
            "stance": stance, "extra": extra}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode())
        gm = d.get("_gateway", {})
        base.update({"ok": True, "output": d["choices"][0]["message"]["content"],
                     "actual_model": gm.get("actual_model"), "upstream": gm.get("upstream")})
    except urllib.error.HTTPError as e:
        base.update({"ok": False, "output": f"HTTP {e.code}: " + e.read().decode()[:400]})
    except Exception as e:
        base.update({"ok": False, "output": f"{type(e).__name__}: {str(e)[:300]}"})
    base["latency_ms"] = round((time.time() - t0) * 1000)
    return base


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


def _write_consensus(lines, ok_results):
    from collections import defaultdict
    table = defaultdict(dict)
    for r in ok_results:
        for j, v in _extract_judgements(r["output"]).items():
            table[j][r["seat"]] = v
    if not table:
        lines += ["### 判定共识（封驳检查）",
                  "⚠️ 各席输出格式不可自动解析（未提取到 Jn 判定行），请人工对照「一、判断逐条判定」。", ""]
        return
    lines += ["### 判定共识（封驳检查）",
              "> 封驳规则：任一席判定「错误」→ 🔴 该判断不可直接采纳，须人工核实；",
              "> 存在「部分成立」且无错误 → 🟡 需复核后采纳；全席「成立」→ ✅ 可直接采信（数字仍须复算）。", ""]
    lines.append("| 判断 | 六席判定 | 共识 |")
    lines.append("|---|---|---|")
    for j in sorted(table, key=lambda x: int(x[1:])):
        votes = table[j]
        judge_list = " · ".join(
            f"{s}:{v}{'(降级)' if _degraded(next((r for r in ok_results if r['seat'] == s), {})) else ''}"
            for s, v in votes.items())
        if any(v in ("错误", "不成立") for v in votes.values()):
            mark = "🔴 封驳"
        elif any(v in ("部分成立", "部分") for v in votes.values()):
            mark = "🟡 需复核"
        elif all(v == "成立" for v in votes.values()):
            mark = "✅ 一致成立"
        else:
            mark = "⚠️ 解析不全"
        lines.append(f"| {j} | {judge_list} | {mark} |")
    lines.append("")
    lines.append("---")
    lines.append("")


def _seat_tuple(seats, name):
    for s in seats:
        if s[0] == name:
            return s
    return None


def review_round(cfg, seats, results, review_seats):
    """F1 匿名互评轮：指定评审席对其他有效席输出做匿名评审与排名（互评轮不评自己）。"""
    ok = [r for r in results if r.get("ok") and not _degraded(r)]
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


def _write_summary(results, out, reviews=None):
    base_dir = os.path.dirname(os.path.abspath(out))
    summary_path = os.path.join(base_dir, "_council_summary.md")
    lines = [f"# 中文多模型议政厅 · 席位对照摘要（{time.strftime('%Y-%m-%d %H:%M:%S')}）", "",
             "> 用途：人工收敛辅助。各席对同一段的输出并列对照，先看分歧再看结论。",
             "> ⚠️ 未做自动裁决：每席均可能是错的，'一致'不代表正确，请结合数字铁律复核。", ""]
    ok_results = [r for r in results if r.get("ok")]
    if not ok_results:
        lines += ["（无有效输出）", ""]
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
        # 互评轮（F1）最后展示
        _write_reviews(lines, reviews or [])
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[summary] 席位对照摘要已生成: {summary_path}")


def main():
    ap = argparse.ArgumentParser(description="council-zh · 中文多模型议政厅（多模型交叉评审）")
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
    a = ap.parse_args()

    cfg = load_config(a.config or None)
    if a.workers:
        cfg["gateway"]["workers"] = a.workers
    seats = build_seats(cfg)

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
        if not a.skip_probe:
            try:
                probe_upstreams(cfg, seats)
            except Exception as e:
                print(f"[probe] ⚠️ 探测异常({str(e)[:60]})，继续评审")
        out = a.out or f"council_result_{time.strftime('%Y%m%d_%H%M%S')}.json"
        out = os.path.abspath(out)
        t0 = time.time()
        # F4 人工席：拆分 API 席与人工席
        manual_names = [s.strip() for s in a.manual_seat.split(",") if s.strip()] if a.manual_seat else []
        manual_dir = os.path.join(os.path.dirname(os.path.abspath(out)) or ".", "manual")
        os.makedirs(manual_dir, exist_ok=True)
        run_seats = [s for s in seats if s[0] not in manual_names]
        pending = [s for s in seats if s[0] in manual_names]
        with ThreadPoolExecutor(max_workers=min(cfg["gateway"]["workers"], len(run_seats))) as ex:
            futs = [ex.submit(call, cfg, s, prompt, cfg["gateway"]["timeout"]) for s in run_seats]
            results = [f.result() for f in futs]
        # 失败/降级自动重试
        for attempt in range(cfg["gateway"]["retry_rounds"]):
            bad_idx = [i for i, r in enumerate(results) if _degraded(r)]
            if not bad_idx:
                break
            print(f"\n第 {attempt + 1} 轮重试 {len(bad_idx)} 席（串行 timeout={cfg['gateway']['retry_timeout']}s）："
                  f"{[results[i]['seat'] for i in bad_idx]}")
            for i in bad_idx:
                r = call(cfg, run_seats[i], prompt, timeout=cfg["gateway"]["retry_timeout"])
                r["retries"] = attempt + 1
                if r.get("ok") and r.get("upstream") == r.get("expected_upstream"):
                    results[i] = r
                    print(f"  ✅ {r['seat']:<9} 恢复 -> {r.get('upstream')}/{r.get('actual_model')} ({r['latency_ms']}ms)")
                elif r.get("ok") and not results[i].get("ok"):
                    results[i] = r
                    print(f"  🟡 {r['seat']:<9} 有输出但仍降级 -> {r.get('upstream')}/{r.get('actual_model')}")
                else:
                    print(f"  ❌ {r['seat']:<9} 仍失败/降级")
        # F4 人工席：读回 reply 或生成提示文件（pending 席不参与 API 重试）
        for s in pending:
            reply_path = os.path.join(manual_dir, s[0] + ".reply.md")
            if a.import_manual and os.path.exists(reply_path):
                with open(reply_path, encoding="utf-8") as f:
                    content = f.read()
                results.append({"seat": s[0], "req_model": "manual", "role": s[2], "expected_upstream": "manual",
                                "stance": s[4], "extra": s[5], "ok": True, "output": content,
                                "actual_model": "manual/" + s[0], "upstream": "manual", "latency_ms": 0})
                print(f"[manual] ✅ 已读回 {s[0]}（manual/{s[0]}.reply.md）")
            else:
                tip_path = os.path.join(manual_dir, s[0] + ".txt")
                with open(tip_path, "w", encoding="utf-8") as f:
                    f.write(f"【系统】{SYSTEM}\n\n【你的评审角色】{s[2]}\n【你的评估立场】{s[4]}\n\n{prompt}\n\n【本席专属要求】{s[5]}")
                results.append({"seat": s[0], "req_model": "manual", "role": s[2], "expected_upstream": "manual",
                                "stance": s[4], "extra": s[5], "ok": False,
                                "output": "（待人工填写：把模型回复粘贴到 manual/<name>.reply.md，重跑时加 --import-manual）",
                                "actual_model": None, "upstream": None, "latency_ms": 0, "manual_pending": True})
                print(f"[manual] ⚠️ 已生成提示文件 manual/{s[0]}.txt；请把回复粘贴到 manual/{s[0]}.reply.md 后重跑 --import-manual")
        # F1 匿名互评轮（评审席仅取有效席，天然排除 pending/降级席）
        review_rounds = []
        if a.review_round:
            review_rounds = review_round(cfg, run_seats, results,
                                         [s.strip() for s in a.review_seats.split(",") if s.strip()])

    # 降级检测
    tally = {}
    for r in results:
        if r.get("ok"):
            tally[r.get("actual_model")] = tally.get(r.get("actual_model"), 0) + 1
    effective = len([k for k in tally])
    warned = [k for k, v in tally.items() if v >= 3]
    for r in results:
        flag = "  ⚠️降级" if _degraded(r) else ""
        print(f"[{r['seat']:<9}] ok={r['ok']} lat={r['latency_ms']:>6}ms "
              f"req={r['req_model']:<22} upstream={r.get('upstream')} actual={r.get('actual_model')}{flag}")
    print(f"\n有效席位（不同 actual_model）= {effective}/{len(seats)}")
    if warned:
        print(f"⚠️ 降级告警：{warned} 各占 >=3 席，本次采信权重需下调")

    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    json.dump({
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "effective_seats": effective,
        "degraded_warning": warned,
        "results": results,
        "review_round": review_rounds,
        "lifecycle": {"status": "candidate", "reviewed_at": None, "adopted": None,
                      "rolled_back": None, "open_controversies": []},
    }, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n结果 -> {out}")
    if effective <= 3:
        print("🚨 有效席位 <=3，结论不可直接采信。请检查网关/上游状态。")

    # 告警（可选）
    if warned or effective <= 3:
        alert_text = (f"【议政厅告警】\n时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                      f"有效席位：{effective}/{len(seats)}\n"
                      f"降级模型：{', '.join(warned) if warned else '无（有效席位过低）'}\n"
                      f"席位明细：\n" + "\n".join(
                          f"  {r['seat']}: {'✅' if not _degraded(r) else '⚠️降级'} "
                          f"req={r['req_model']} upstream={r.get('upstream')} "
                          f"actual={r.get('actual_model')} {r['latency_ms']}ms" for r in results))
        fallback = os.path.join(os.path.dirname(os.path.abspath(out)), "_council_alert.json")
        notify_alert(cfg, alert_text, fallback)

    try:
        _write_summary(results, out, review_rounds)
    except Exception as e:
        print(f"[summary] ⚠️ 摘要生成失败({str(e)[:80]})，不影响主结果")


if __name__ == "__main__":
    main()

# council-zh · Multi-Model Council for Personal Decisions (CLI)

> Cross-examine your important personal decisions (insurance / social security / career / large purchases / business judgment) across multiple LLM seats with different perspectives, then converge manually.
> **Zero third-party dependencies · Any OpenAI-compatible endpoint · Works without any API via `--mock`**

Built from a production personal project where, in one 6-seat review, 3 seats silently degraded to the same model, a paid flagship miscalculated an equation, and a free model got policy wrong — single-model single-pass output is not trustworthy for high-stakes decisions.

---

## Why

| Problem | What council-zh does |
|---|---|
| A single model tends to agree with your judgment | Devil's advocate: list your judgments J1..Jn and require per-item falsification |
| "Multiple models answering once" can still be homogeneous | **6-seat stance matrix**: policy desk / finance modeling / risk antifragility / execution / independent audit / devil's advocate |
| Models silently degrade to the same upstream | **Degradation detection**: judge by `upstream == expected_upstream`; report `effective seats` and credibility weight |
| Models miscalculate | **Number discipline**: every number tagged with evidence type; humans re-verify only the "needs recompute" items |
| Missing/overlapping categories | **MECE structure rule** + **Six-thinking-hats coverage table** (white/yellow/black/red/green/blue) |
| How to turn conclusions into action | **Judgment consensus / veto** (any seat says "wrong" → 🔴 not directly adoptable) + **conclusion lifecycle** (candidate→reviewed→applied→rolled-back) |

## Quick start (5 minutes · no API needed)

```bash
python council.py --mock                          # full demo: hats/divergence/veto/lifecycle
python council.py --mock --review-round           # plus anonymous peer-review round
```

## Real review (any OpenAI-compatible endpoint)

```bash
cp config.example.yaml config.yaml    # fill gateway.endpoint + per-seat model names

python council.py --case examples/case_generic.md --judge examples/judge_generic.md
python council.py --case examples/case_generic.md --judge examples/judge_generic.md --review-round
```

Or via env vars (no config file):

```bash
export COUNCIL_GW="http://127.0.0.1:8080/v1/chat/completions"   # your gateway port
export COUNCIL_API_KEY="sk-xxx"
python council.py --case case.md --judge judge.md
```

## Seat matrix (methodology asset · editable)

| Seat | Stance | Extra depth segment |
|---|---|---|
| Policy desk | Agency view (can it actually be done) | Regulation evidence table: statute numbers + national/local interpretation split |
| Finance | Decision-maker view (worth it? payback?) | Sensitivity analysis ±10/20%, break-even |
| Risk | Worst-case assumer | Pre-mortem: 3 failure narratives + trigger signals + stop-loss line |
| Execution | Doer view (what is step one) | First-30-days checklist + milestones + blockers |
| Independent audit | Outside advisor (find broken links) | Triangle review: red-hat intuition + SCAMPER variants + MECE check |
| Devil's advocate | Opponent (where failure is most likely) | Fishbone 6-category enumeration + 5-Why drill-down |

All seats share one 5-section output skeleton (judgment-by-judgment / cost-benefit / feasibility / controversy tiers / blind spots), differing only in stance and extra depth.

## Features (P1 ✅)

- **F1 Anonymous peer review** — `--review-round`: designated reviewer seats anonymously rate other seats' outputs and rank them (reviewers never rate themselves; anonymous labels are shuffled). Default reviewers: `独立复核,反方辩护`; override with `--review-seats`.
- **F2 Evidence anchors** — output spec requires 〔ref: statute|URL|file anchor〕 per correction; summary auto-generates an anchor-verification table.
- **F3 Divergence table** — summary lists each seat's feasibility verdict plus 🔴 must-verify / 🟡 may-proceed items; humans only need to stare at the divergence rows.
- **F4 Clipboard human seat** — `--manual-seat` writes a prompt file and skips the API; paste it into any web flagship model; save the reply to `manual/<seat>.reply.md`; rerun with `--import-manual` to bring it into the review. No API = you can still participate.
- **F5** Real-gateway CI smoke test (planned).

## Config env vars

| Variable | Meaning |
|---|---|
| `COUNCIL_GW` | Endpoint (OpenAI-compatible /v1/chat/completions) |
| `COUNCIL_API_KEY` | Optional Bearer key |
| `COUNCIL_TIMEOUT` / `COUNCIL_MAX_TOKENS` / `COUNCIL_WORKERS` / `COUNCIL_RETRY_ROUNDS` | Runtime params |
| `COUNCIL_ALERT_WEBHOOK` | Optional alert webhook on degradation / too-few-seats |

Recommended: `workers=3` (never 6 — saturating concurrency triggers upstream degradation), `max_tokens=4000` (8000 crushes long-request upstreams).

## Security

- **Sanitize before sending**: strip names/IDs/amounts/addresses/entity names from any material sent to external models (see SECURITY.md).
- **Keys never in the repo**: `config.example.yaml` is all placeholders; use env vars.
- External claims are treated as "claims from sources" — verify before adopting (official sites / primary documents).

## Roadmap

- [x] F1 anonymous peer review
- [x] F2 evidence anchors
- [x] F3 divergence table
- [x] F4 clipboard human seat
- [ ] F5 real-gateway CI smoke test

## Notes

- Derived from a personal multi-model review system, de-personalized for open source; maintained by an individual, evolving on demand.
- Language: primary Chinese (methodology targets Chinese-language personal decisions); English issues welcome.
- License: MIT (see LICENSE).

See also: [中文版 README (zh-CN)](README.md)

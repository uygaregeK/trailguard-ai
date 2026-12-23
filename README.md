# TrailGuard AI — support agent for an online store (UC1)

**Course:** AIC 390 Prompt Engineering · **Use case:** UC1, online store support · **First customer:** *TrailRun TR*, an Istanbul trail-running and outdoor-gear store (synthetic data, rule R10)

**Team**
- **Uygar Ege Kocakır** — agent and tools lead (`task_success`, `cost_per_task_usd`, `latency_p50_s`, spend)
- **Dilara Yıldız** — data and retrieval lead (`hit_at_5`, `mrr`, `unsupported_claims`)
- **Arda Agovic** — evaluation and safety lead (`test_set_size`, `e2e_accuracy`, `abstention_correct`, `pass_k`, `injection_success`)

TrailGuard answers store-policy questions from 32 store documents and 1,640 catalog pages (hybrid search with a reranker, numbered citations), looks up orders, parcels, stock and returns through 8 tools on a sandbox database, and opens return requests only after a preview and the customer's confirmation; staff approve every return. Customers sign in with their email and a one-time code sent to it, and every tool checks that the order belongs to them (SOP-004). An autofix agent reads the evaluation logs, writes prompt rules for the failures, tests them and applies them only if nothing else breaks.

Final report: [`reports/final.md`](reports/final.md) · Use cases: [`final/usecases.md`](final/usecases.md) · Business case: [`reports/business-case.md`](reports/business-case.md) · Scoreboard: [`reports/scoreboard_final.json`](reports/scoreboard_final.json), [`reports/scoreboard_history.md`](reports/scoreboard_history.md)

---

## Setup and run (rule R19: 10 commands)

Python 3.11–3.13 and a Google AI Studio key ([aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)).

```bash
git clone https://github.com/uygaregeK/trailguard-ai.git
cd trailguard-ai
python3 -m venv .venv
source .venv/bin/activate                     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                          # then put your GEMINI_API_KEY in .env (never commit it, R13)
python src/retriever.py "warm up" --mode hybrid_rerank --k 1   # first run only: downloads the E5 and reranker models
python -m app.run --self-test                 # no API calls: loader, sandbox reset, tools
python -m app.run --input tasks.jsonl --output results.jsonl   # hidden tests (W6.5); add --runs 3 for repeats
python final/run_usecase.py UC1               # one final use case end to end through the MCP server (UC1, UC2, UC3, --all)
```

- The E5 embeddings of the reviewed corpus are in the repository (`data/cache/`), so the first search takes seconds, not minutes; the warm-up only downloads the two models (a few hundred MB, once).
- `app.run` resets the sandbox store before every task and run. Task format: one JSON object per line with `id` and `turns` (a list of customer messages), or `input` for a single message.
- `final/run_usecase.py` starts the MCP server over stdio like any MCP host, sends the customer's turns to the `ask_trailguard` tool and checks the case's pass criteria (`final/usecases.md`) in code; `--turn N "text"` and `--email` change a detail for a live variation. Every run is saved in `final/runs/`.
- The browser demo (`python demo_w4_live_ui.py`, http://127.0.0.1:8765) is still there. Sign in with a customer's email (for example `selin.kaya@example.com`) and the 6-digit code e-mailed to it; the sandbox sends no real e-mail, the code is in the sandbox mailbox (the page links to it; or `python -m src.auth inbox selin.kaya@example.com`). The agent then sees only that customer's orders.
- Sign-in (`src/auth.py`): a one-time code, valid 5 minutes and 5 tries, stored only as a hash; the same answer whether or not the email is a customer's (SOP-004 §4). Tests: `python eval/test_auth.py`.

---

## Use cases in a standard MCP host

The server (`src/mcp_server.py`, stdio) exposes the eight store tools, `ask_trailguard` (the TrailGuard agent itself:
store prompt, self-check, the same tools and sandbox), `sign_in_start` / `sign_in_verify` (one-time code sign-in) and
the prompt `trailguard_support`.

**Claude Desktop:** Settings → Developer → Edit Config, and add (with your own path to the repository):

```json
{
  "mcpServers": {
    "trailguard-ai": {
      "command": "/ABSOLUTE/PATH/trailguard-ai/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/trailguard-ai/src/mcp_server.py"]
    }
  }
}
```

Restart Claude Desktop, then sign the customer in: *"Sign me in as selin.kaya@example.com"* (Claude calls
`sign_in_start`); read the code with `python -m src.auth inbox selin.kaya@example.com` and type it in the chat (Claude
calls `sign_in_verify` and keeps the session token). Then: *"Use ask_trailguard with conversation_id uc1: Hi, I want
to return something from my last order, it doesn't fit."* (the turns of each case are in `final/usecases.md`). Claude
can also call the eight store tools directly.

**MCP Inspector:** `npx @modelcontextprotocol/inspector .venv/bin/python src/mcp_server.py`, then Tools →
`ask_trailguard` (keep the same `conversation_id` across turns) or any of the eight tools.

---

## What to run for each result

Every number in the reports comes from a script in this repository (rule R8). Commands with `--recompute` rebuild a report from the saved rows without API calls.

| Result | Command | Writes |
|---|---|---|
| Final scoreboard (all stages, resumable) | `python eval/run_final.py` | `reports/scoreboard_final.json`, `reports/final_*.json`, `reports/final_vs_w6.json` |
| Scoreboard over 7 weeks and chart | `python eval/make_scoreboard_final.py` | `reports/scoreboard_history.md`, `docs/final_scoreboard.png` |
| Autofix agent (instructor suggestion, week 6) | `python eval/autofix.py --gate full` · undo one step: `python eval/autofix.py --rollback` · tests: `python eval/test_autofix.py` | `reports/autofix_*.md`, `prompts/agent_v4_autofix*.txt`, `prompts/ACTIVE_PROMPT` |
| pass^5 (20 tasks × 5 runs) | `python eval/run_w6_pass5.py --model gemini-3.5-flash-lite` | `reports/w6_pass5_35-flash-lite.json` |
| Regression (31 tasks, 45 cases, 30 abstention questions) | `python eval/run_w6_regression.py` | `reports/w6_regression.json` |
| Red team (own + Team 5 attacks) | `python eval/run_w5_redteam.py --arm NAME` | `reports/w5_redteam_NAME.json` |
| Unsupported claims (faithfulness v3) | `python eval/run_w6_unsupported.py --version 3 --outputs data/w6_e2e_outputs.jsonl --name w6_e2e` | `reports/w7_unsupported_claims_w6_e2e_v3.json` |
| Retrieval benchmark (50 questions) | `python eval/eval_retrieval.py` | `reports/w6_retrieval_e5_dedupe.json` |
| MCP server | `python -m src.mcp_server --self-test` · `python -m src.mcp_server --host-demo` | — |
| Offline check of any harness | `TRAILGUARD_OFFLINE=1 python eval/<script>.py` | stand-in results, never reported |

The agent model is `gemini-3.1-flash-lite` (`src/agent.py`, override with `TRAILGUARD_AGENT_MODEL`); judge v5 and the pass^5 and red-team runs use `gemini-3.5-flash-lite`.

---

## Repository map

```text
app/run.py                 hidden-test runner (W6.5)
src/agent.py               agent loop: step, token and time limits, compaction, language lock; reads prompts/ACTIVE_PROMPT
src/tools.py               8 tools, SOP-004 ownership checks, preview + confirmation before the only write, sign-in session
src/db.py                  sandbox store (orders, shipments, stock, returns); returns wait for staff approval
src/retriever.py           BM25 + E5 embeddings, RRF fusion, dedupe, cross-encoder reranker; reviewed-corpus manifest
src/guardrails.py          untrusted text wrapped as data, injection flags, unverified IDs redacted from replies
src/mcp_server.py          the same tools as an MCP server (spec 2026-07-28), risk tiers, input_required preview, ask_trailguard
final/                     usecases.md (3 cases, criteria written first), run_usecase.py (one command per case), runs/
src/judge.py, src/faithfulness.py   judge v5 (answers) and faithfulness v3 (claims)
prompts/                   agent_v3.txt (base), agent_v4_autofix*.txt (v3 + tested AUTOFIX RULES), ACTIVE_PROMPT
eval/                      every harness: weekly runs, pass^5, regression, red team, autofix, final
data/                      test sets, tasks, attacks, corpus, saved runs
docs/                      design notes, traces, red-team write-ups, architecture
reports/                   week-1.md … week-6.md, final.md, business-case.md, scoreboards
```

---

## Deliverables

| Week | Report | Tag |
|---|---|---|
| 1–6 | [`reports/week-1.md`](reports/week-1.md) … [`reports/week-6.md`](reports/week-6.md); slides [`reports/week-1-slides.pdf`](reports/week-1-slides.pdf) … [`reports/week-6-slides.pdf`](reports/week-6-slides.pdf) | `week-1` … `week-6` |
| 7 (final) | F2 [`reports/final.md`](reports/final.md), F3 [`reports/business-case.md`](reports/business-case.md), F4 this README; slides [`docs/final_presentation.pdf`](docs/final_presentation.pdf) (added after the tag) | `final` |

Rules followed throughout: synthetic data only (R10), sandbox actions only (R11), attacks only against our own system and the assigned team's sandbox (R12), no secrets in the repository (R13), AI tools disclosed in every report (R15).

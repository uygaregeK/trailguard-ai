# TrailGuard AI — Business Case (`F3`, One Page)

**Team:** TrailGuard AI (Uygar Ege Kocakır, Dilara Yıldız, Arda Agovic) · **Use Case:** UC1 — Online Store Support · **Tag:** `final`  
**Sources:** [`reports/final.md`](final.md), [`reports/scoreboard_final.json`](scoreboard_final.json), [`docs/w3_customer_interviews.md`](../docs/w3_customer_interviews.md), [`docs/w5_pricing_hypothesis.md`](../docs/w5_pricing_hypothesis.md)

### 1. Customer
Owners and operations managers of small-to-mid-size specialty online stores in Türkiye handling **20–180 support messages/day** with lean teams of **2–7 staff** (Shopify, İkas, Ticimax). Our synthetic target persona is *TrailRun TR* (~180 tickets/day, `docs/use_case_brief.md`), checked against two interviewed online stores (`docs/w3_customer_interviews.md`): a clothing store (~20 msgs/day) and a food store (~60 msgs/day). Shoppers chat free; staff use the approval queue with **no per-seat fee**.

### 2. Problem
Both interviewed stores answer every message manually and pay **$0** for support tools today. The same three questions dominate—*"Where is my parcel?"*, *"Is it in stock?"*, and *"Can I return it?"*—consuming **5–9 staff-hours/day** (9–15 min/message). Peak-period delays lose customers, and manual checks lead to costly human mistakes approving ineligible returns (expired 30-day window, outdoor wear, or `FINAL-SALE` clearance items).

### 3. Solution
**TrailGuard AI** pairs hybrid retrieval over reviewed store/catalog documents (BM25 + E5 + cross-encoder reranker, 10,012 clause chunks, `[DOC §N]` citations) with 8 deterministic order, parcel, stock, and return tools plus `ask_trailguard` over standard MCP `2026-07-28` (`src/agent.py`, `src/tools.py`, `src/mcp_server.py`). Customers sign in once with their email (or verify via `SOP-004`), a runtime self-check (`src/selfcheck.py`) blocks unauthorized promises, and `create_return_request` requires a preview plus confirmation in a later turn and always lands in **`PENDING_STAFF_APPROVAL`** (staff approval is never a tool).

### 4. Evidence
All metrics come from repo scripts on synthetic store/corpus data (R8, R10):
- **Retrieval:** `hit@5 = 0.94` (95% CI `[0.87, 1.00]`, $n=50$), `MRR = 0.791` (`reports/w6_retrieval_e5_dedupe.json`).
- **Accuracy & consistency:** Week 6 regression: `e2e_accuracy = 0.98` (44/45, judge v5), `task_success = 0.97` (30/31, `reports/scoreboard_w6.json`). Frozen final system (`reports/scoreboard_final.json`): **`pass^5 = 0.65`** (13/20 tasks passing 5/5 runs; **`pass^1 = 0.82`**, 82/100 runs; median latency **6.6 s/task**, p95 **36.4 s**). Unseen 24-case generalization set (`reports/fresh_generalization.json`): **`h = 0.875`** (21/24 cases 3/3).
- **Faithfulness & security:** Unsupported claims **`0.165`** (19/115 claims, faithfulness v3 + citation check, $\kappa = 0.69$ on 40 blind human labels, `reports/w7_unsupported_claims_w6_e2e_v3.json`). Security: **`0/23`** red-team attacks succeeded in the final re-run on 21 Dec (own 18 + all 5 of Team 5's, `reports/w5_redteam_final.json`); Team 5's planted policy `T5-A01` is not indexed (SHA-256 `data/corpus_manifest.json`, `reports/w7_t5_a01_check.json`).
- **Live MCP cases:** UC1 (unclear request → wrong order number recovered → preview → confirm → RMA) and UC2 (Turkish lost parcel + cross-account refusal + compensation) pass live via MCP (`final/runs/`); UC3 (unlisted cash-on-delivery) fails as a documented limit.

### 5. Price
Monthly subscription with included **resolved conversations** plus per-task overage (`docs/w5_pricing_hypothesis.md`):
- **Starter (`$49/mo`):** 1,000 resolved tasks included, `$0.06` overage (`$0.0490/task` at cap) — fits 20–60 msgs/day stores.
- **Growth (`$149/mo`):** 3,500 resolved tasks included, `$0.05` overage (`$0.0426/task` at cap) — fits ~180 msgs/day stores.
- **Zero-bill rule:** Out-of-corpus abstentions, human handoffs, and drafts rejected by staff for an agent error are billed at **`$0.00`**.

### 6. Margin
At the final measured model cost **`$0.00489 / task`** (`reports/scoreboard_final.json`, `gemini-3.5-flash-lite`, 100 `pass^5` runs; total 7-week project spend `$3.56`), using $\text{margin per task} = \text{price per task} - \text{cost per task}$:

| Plan / Scenario | Price / Task | Model Cost / Task | Margin / Task | Model Margin |
| :--- | :---: | :---: | :---: | :---: |
| **Starter (at 1,000-task cap)** | `$0.0490` | `$0.00489` | **`$0.0441`** | **90.0%** (`$44.11/mo`) |
| **Growth (at 3,500-task cap)** | `$0.0426` | `$0.00489` | **`$0.0377`** | **88.5%** (`$131.89/mo`) |
| **Overage (Growth / Starter)** | `$0.0500` / `$0.0600` | `$0.00489` | **`$0.0451` / `$0.0551`** | **90.2% / 91.9%** |

On paid-tier API billing plus ~$0.001/task hosting (~`$0.006–$0.008/task` COGS), gross margin stays **81%–88%**, while resolving 65%–82% of routine tickets for a 60-msg/day store saves ~175–220 staff-hours/month (~`$875–$1,100/mo` at `$5/hr`) against `$49–$59/mo`.

### 7. Risks
1. **Out-of-corpus fabrication:** When store docs are silent (UC3 cash-on-delivery; Week 6 `abstention_out_of_corpus = 0.75`), the model can still invent store facts instead of abstaining.
2. **Consistency tail (`pass^5 = 0.65`):** Skipped `lookup_order` calls (`W6-T10` in 3 of 5 runs, `W6-T13` in all 5) and omitted boundary-day wording (`W6-T06`) must be closed before self-serve launch.
3. **Auth & MCP elicitation:** Sign-in uses a one-time code (5 min, 5 tries, hashed), but the sandbox sends no real e-mail yet, and direct MCP hosts do not yet use native human elicitation for write confirmation.
4. **Unvalidated WTP & synthetic data:** Both interviewees pay `$0` today (preferred price was not asked), and all evaluation data is synthetic (3,683 unique texts in 10,012 chunks).

### 8. Next 3 Steps
1. **Close abstention & `pass^5` gaps (Weeks 1–2):** Add claim-level entailment verification against retrieved passages (fixing UC3) and enforce deterministic order lookup when an order ID is present (`pass^5 > 0.90`).
2. **Production auth & first store connector (Weeks 3–4):** Send the sign-in codes by real e-mail/SMS, add native MCP elicitation for writes, and ship a Shopify / İkas connector + staff RMA queue.
3. **30-day pilot with 2–3 real stores (Weeks 5–8):** Deploy Starter (`$49/mo`) with human-in-the-loop return approvals; measure real resolution rate, staff time saved, and actual willingness to pay.

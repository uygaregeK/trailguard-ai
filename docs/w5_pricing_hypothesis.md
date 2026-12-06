# Week 5 Product Track — Pricing Hypothesis and Unit Economics

**Owner:** Uygar Ege Kocakır (*Agent and tools lead*)  
**Handbook reference:** Week 5 Product Track & Section 11 (*From project to product*, page 28)  
**Formula (Section 11):** $\text{margin per task} = \text{price per task} - \text{cost per task}$

---

## 1. Evidence Inputs Used

All figures below come from committed measurements and interview notes in this repository:

1. **Measured model cost (`reports/scoreboard_w4.json`, `reports/w4_agent.json`):**
   - **Week 1 single-call baseline (`reports/scoreboard_w1.json`):** `$0.000362` per request.
   - **Week 4 multi-step agent (`gemini-3.1-flash-lite`, compaction on, $n = 31$ tasks):** **`cost_per_task_usd = $0.002221`** (median `$0.0017`, maximum `$0.0095` on the 6-turn task `W4-T16`; average `3.7` model calls, `2.4` tool calls, `7,681` input tokens and `200` output tokens per task).
2. **Customer interviews (`docs/w3_customer_interviews.md`):**
   - **Interviewee 1 (small online clothing store):** ~20 messages/day (~600/month), ~15 minutes/message (~5 hours/day by hand), pays **`$0`** for support software today, lost money on wrong human return approvals, fears wrong AI answers.
   - **Interviewee 2 (online food store, team of 7):** ~60 messages/day (~1,800/month), ~9 minutes/message (~9 hours/day by hand), pays **`$0`** for support software today, same top three questions (*"Where is my parcel?"*, *"Is it in stock?"*, *"Can I return it?"*).
   - **Target persona store (*TrailRun TR*, `docs/use_case_brief.md`):** ~180 tickets/day (~5,400/month), ~6 minutes/ticket (~18 hours/day across staff).

---

## 2. Pricing Hypothesis: Who Pays, How, and How Much

### Who pays (and who uses it)
- **Buyer:** The owner or e-commerce operations manager of a small-to-mid-size online retail store (20–250 support requests/day on Shopify, İkas, or Ticimax), or an e-commerce agency managing several stores (`UC1`, Handbook page 20).
- **Users:** Shoppers interact with the chat widget free of charge; store staff review `PENDING_STAFF_APPROVAL` return drafts in the approval queue with **no per-seat fee** (per-seat pricing penalizes small teams of 2–7 where everyone shares support).

### How we charge and how much
Because neither interviewed store currently pays for a helpdesk tool (`docs/w3_customer_interviews.md`) and both fear paying for wrong AI answers, we propose a **base monthly store subscription with an included bundle of resolved conversations, plus a per-resolved-task overage**:

| Plan | Target Store Size | Monthly Base Price | Included Resolved Tasks | Overage per Resolved Task | Implied Price per Task (at cap) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Starter** | Small store (Interviewees 1–2: 20–60 msgs/day) | **`$49 / month`** | **1,000 / month** | **`$0.06 / task`** | **`$0.0490`** |
| **Growth** | Mid-size specialty store (*TrailRun TR*: ~180 msgs/day) | **`$149 / month`** | **3,500 / month** | **`$0.05 / task`** | **`$0.0426`** |

**Billing rule ("pay only for resolved work"):**
A conversation counts as a billable **resolved task** only when TrailGuard either (a) answers a policy, stock, or tracking question with cited evidence and no human takeover, or (b) validates return rules and submits a complete `PENDING_STAFF_APPROVAL` RMA draft after customer confirmation. Out-of-corpus abstentions, unverified-email handoffs, and drafts rejected by staff for an agent error are **billed at `$0.00`**.

---

## 3. Comparison with Scoreboard `cost_per_task_usd` (Section 11 Unit Economics)

Using the measured scoreboard cost **`cost_per_task_usd = $0.002221`** (`reports/scoreboard_w4.json`):

$$\text{margin per task} = \text{price per task} - \$0.002221$$

| Scenario | Monthly Volume (Total $\rightarrow$ Resolved at 65%*) | Monthly Price Paid by Store | Effective Price / Task | Model Cost / Task (`scoreboard_w4`) | Margin / Task ($\text{price} - \text{cost}$) | Monthly Margin (before hosting & support) | Gross Margin % (model calls only) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Interviewee 1** (Starter, ~20/day) | $600 \rightarrow 390$ tasks | `$49.00` | `$0.125641` | `$0.002221` | **`$0.123420`** | **`$48.13 / mo`** (`$0.87` model cost) | **98.2%** |
| **Interviewee 2** (Starter + overage, ~60/day) | $1,800 \rightarrow 1,170$ tasks | `$59.20` (`$49 + 170 \times \$0.06`) | `$0.050598` | `$0.002221` | **`$0.048377`** | **`$56.60 / mo`** (`$2.60` model cost) | **95.6%** |
| **TrailRun TR** (Growth, ~180/day) | $5,400 \rightarrow 3,510$ tasks | `$149.50` (`$149 + 10 \times \$0.05`) | `$0.042593` | `$0.002221` | **`$0.040372`** | **`$141.70 / mo`** (`$7.80` model cost) | **94.8%** |
| **Single Overage Task** (Growth) | 1 resolved task | `$0.05` | `$0.050000` | `$0.002221` | **`$0.047779`** | — | **95.6%** |

*\*65% resolution rate uses our strict Week 4 scoreboard `task_success = 0.6452` (`20/31`) rather than an optimistic assumption.*

### Stress Tests on Cost Side
1. **Long 6-turn conversations (`W4-T16` = `$0.0095/task`):** Even if every single conversation were a 6-turn multi-order session (`$0.0095` with compaction on), $\text{margin per overage task} = \$0.0500 - \$0.0095 = \$0.0405$ (**81.0% margin**). Without history compaction (`compact_history=False`), input tokens at turn 6 are 36% higher (`4,319` vs `3,170`), showing why `W4.3` compaction directly protects unit margin.
2. **Paid-tier model switch (`gemini-2.5-flash` at `$0.30/1M` input, `$2.50/1M` output):** In production, free-tier rate limits (`20 RPD` on `2.5-flash`) require paid API billing. At `7,681` input + `200` output tokens, paid `gemini-2.5-flash` costs $\$0.002304 + \$0.000500 = \$0.002804/\text{task}$, plus ~`$0.0007/task` for vector hosting and logging (`~$0.0035/task` total COGS), still leaving **`$0.039–$0.046/task` (`>91%` gross margin)**.

---

## 4. Why a Store Paying `$0` Today Would Accept `$49–$149/month`

- **Time saved vs. subscription price:** Interviewee 1 spends ~150 hours/month ($600 \times 15\text{ min}$) and Interviewee 2 spends ~270 hours/month ($1,800 \times 9\text{ min}$) answering repetitive messages by hand. Even at a conservative `$5/hour` loaded staff cost in Türkiye, resolving 65% of routine tracking, stock, and return-intake questions saves **`$487/month`** (Interviewee 1) to **`$877/month`** (Interviewee 2) against a `$49–$59/month` fee (~10×–15× return), while cutting peak-period response delays that both interviewees said lose customers.
- **Risk control matches customer fear:** Because every return remains `PENDING_STAFF_APPROVAL` until a human clicks approve (`src/db.py`), the store never loses money on an automatic wrong return approval — addressing the exact failure both interviewees experienced by hand.

---

## 5. Limitations of This Hypothesis

1. **Willingness to pay is untested:** Preferred pricing was marked *"not asked"* in both Week 3 interviews (`docs/w3_customer_interviews.md`), so `$49 / $149` is a hypothesis to test with store owners, not validated demand.
2. **Reliability gates retention (Section 11):** As Section 11 notes, `task_success` (`0.6452` in Week 4, improved in Week 5) and `pass^5` consistency (measured in Week 6, `W6.3`) matter more than model cost — one leaked order (`SOP-004`) or bad policy promise costs more than a month's subscription.

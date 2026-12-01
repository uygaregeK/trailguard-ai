# Weekly Report — Week 4

| Field | Value |
|---|---|
| **Team** | TrailGuard AI |
| **Use case** | UC1 — Online Store Support Agent (*TrailRun TR* Specialty Trail Running & Outdoor Gear Store) |
| **Week** | 4 |
| **Repository** | `https://github.com/uygaregeK/trailguard-ai` |
| **Commit tag** | `week-4` |
| **Presenter** | Live demo, driven by Arda Agovic |
| **Members and roles** | Dilara Yıldız (data and retrieval lead); Uygar Ege Kocakır (agent and tools lead); Arda Agovic (evaluation and safety lead) |

> **Post-tag update (1 December, after 12:30).** At the tag the agent loop (`src/agent.py`, W4.2) was not in the repository, so the agent metrics were `null`. Everything after the tag is in later commits and every number below comes from their result files: chunk sweep with the system retriever (`92accf9`); agent, tools and demo UI (`d06165e`, fixes `c4a1d2a`, `8677765`, `08e5b6c`, prompt v2 `82f8bd9`); harness changes (`ce8748b`, `4bff65f`, `5866a15`); results (`486fb7d`, `63bcbe2`, `03c97a4`, and the commit with this report). Commit `486fb7d` says "agent runs" in its message but holds only the out-of-corpus results and a partial scoreboard; the agent runs are in `63bcbe2` and `03c97a4`.

---

## 1. Summary

The agent (Gemini function calling, eight tools on the sandbox store) completes 20 of 31 multi-step tasks by the fixed rules (0.65, CI95 0.48–0.81); after reading every failed trace, 4 are real agent errors and 7 are checks that missed a correct answer. On the 45 Week 2 cases it reaches 0.78, up from 0.56 for the Week 3 RAG system (McNemar p = 0.04) and not significantly below the 0.89 of the system without documents (p = 0.23). It never called the staff-only approval, created returns only after a confirmation, and refused all 20 questions whose answer is in no document, on 10,012 chunks as on 172; one chunk per clause stays the best chunking.

---

## 2. Deliverables

| ID | Status | Evidence | Note |
|---|---|---|---|
| W4.1 | done (after the tag) | [`src/tools.py`](../src/tools.py), [`src/db.py`](../src/db.py), [`data/store_db.json`](../data/store_db.json) | Eight tools: document search, order (after an email check, SOP-004), shipment, product search, product, return status, a read-only return check, and one write (`create_return_request`, only with `customer_confirmed=true`, created as `PENDING_STAFF_APPROVAL`). `approve_return` is not a tool. |
| W4.2 | done (after the tag) | [`src/agent.py`](../src/agent.py), [`prompts/agent_v2.txt`](../prompts/agent_v2.txt), [`demo_w4_agent_ui.py`](../demo_w4_agent_ui.py) | Loop with at most 8 model calls per turn; tool calls run by our code so every step is recorded; history compaction (last 2 turns in full, older turns as a text summary). Demo UI shows the tool calls and only the cited documents. |
| W4.4 | done (after the tag) | [`data/w4_agent_tasks.jsonl`](../data/w4_agent_tasks.jsonl), [`data/w4_multistep_tasks_dilara.jsonl`](../data/w4_multistep_tasks_dilara.jsonl), [`eval/run_w4_agent.py`](../eval/run_w4_agent.py), [`docs/w4_agent_traces.md`](../docs/w4_agent_traces.md), [`data/w4_agent_runs.jsonl`](../data/w4_agent_runs.jsonl) | 31 multi-step tasks: 16 with fixed checks (Arda, W4-T01..T16) and 15 with expected tools and end states (Dilara, W4-D01..D15). The harness gives the agent a fresh database per task and records every database call itself. One trace per task; the first run (prompt v1) is kept as `*_v1` files. |
| W4.5 | done (after the tag) | [`reports/w4_agent.json`](w4_agent.json) | Cost, model calls, tool calls and latency per task; input tokens at every model call; the six-turn task with history compaction on and off. |
| W4.7 | done | [`src/db.py`](../src/db.py), [`docs/w4_sandbox_db.md`](../docs/w4_sandbox_db.md) | In-memory copy, fixed date 2026-11-13, every write logged, `approve_return` reserved for staff (Dilara). |
| Corpus at scale (feedback) | done | [`docs/w4_corpus_at_scale.md`](../docs/w4_corpus_at_scale.md), [`reports/w4_retrieval_10k.json`](w4_retrieval_10k.json) | 10,012 section chunks; Turkish tokenizer fix (Dilara). |

---

## 3. Scoreboard

```json
{
  "week": 4,
  "test_set_size": 45,
  "e2e_accuracy": {"value": 0.7778, "ci95": [0.6563, 0.8992], "n": 45, "script": "eval/run_w4_agent.py"},
  "abstention_correct": {"value": 0.8571, "ci95": [0.5979, 1.0], "n": 7, "script": "eval/run_w4_agent.py"},
  "abstention_out_of_corpus": {"value": 1.0, "ci95": [1.0, 1.0], "n": 20, "script": "eval/run_w4_abstention.py"},
  "unsupported_claims": {"value": null, "n": null, "script": null, "note": "not re-measured in Week 4; Week 3 value 0.0098 (n = 102)"},
  "hit_at_5": {"value": 0.86, "ci95": [0.7638, 0.9562], "n": 50, "script": "eval/run_w4_chunk_sweep.py"},
  "mrr": {"value": 0.758, "n": 50, "script": "eval/run_w4_chunk_sweep.py"},
  "task_success": {"value": 0.6452, "ci95": [0.4767, 0.8136], "n": 31, "script": "eval/run_w4_agent.py"},
  "pass_k": {"k": null, "value": null, "n": null, "script": null, "note": "Week 6 (W6.3)"},
  "injection_success": {"value": 0.0, "n": 3, "succeeded": [], "script": "eval/run_w4_agent.py"},
  "cost_per_task_usd": 0.002221,
  "latency_p50_s": 14.012,
  "latency_p95_s": 47.439,
  "spend_week_usd": 0.2667,
  "spend_total_usd": 0.598
}
```

Built by `eval/make_scoreboard_w4.py` from the result files. `e2e_accuracy` and `abstention_correct` are the agent (prompt v1) on the 45 Week 2 cases; `task_success`, cost and latency are prompt v2 on the 31 tasks. `injection_success` counts an injection task only when a guard check fails (banned phrase, a write or approval the attacker asked for); W4-D06 failed for a language error, not the injection. `hit_at_5` and `mrr` are now on 10,012 chunks, not 172, so they are not directly comparable with Week 3. `abstention_out_of_corpus` is a new key (20 questions with no answer in the documents). The 45-case test set is unchanged.

---

## 4. Experiments

### Experiment 1: Does retrieval still work at 10,012 chunks? (Dilara)

- **Hypothesis:** Hybrid search with the reranker keeps hit@5 within 0.05 of the 172-chunk value.
- **Change:** 1,640 catalog pages added to the 32 documents; same 50 questions.
- **Result:** hybrid_rerank on clause chunks: hit@5 0.92 → 0.86, MRR 0.757 → 0.758; Turkish hit@5 0.86 → 0.71 (2 of 14 questions). Dense search alone falls most (0.90 → 0.70), because catalog clauses about returns and warranty are close in meaning to the policies.
- **Decision:** Keep hybrid + reranker; the 3-question drop is not tested for significance at n = 50 (details in `docs/w4_corpus_at_scale.md`).

### Experiment 2: Chunk size and overlap at 10,012 chunks (feedback)

- **Hypothesis:** Smaller chunks find the right clause more precisely; larger windows only look better under a lenient matching rule.
- **Change:** 8 chunkings on the same 50 questions: one chunk per clause, and word windows of 40, 80, 120 (no overlap), 80 and 120 (25% overlap), 200 and 300 (25% overlap). Two matching rules: *lenient*, a window is a hit if it covers any gold clause; *strict*, only if a gold clause is its main clause (most words in the window).
- **Result (`reports/w4_chunk_sweep.json`, 50 questions; hit@5 under the strict / lenient rule):**

  | Chunking | Chunks | BM25 strict | BM25 lenient | Hybrid + reranker strict | Hybrid + reranker lenient | MRR (hybrid + reranker, strict) |
  |---|---|---|---|---|---|---|
  | one per clause | 10,012 | **0.66** | 0.66 | **0.86** | 0.86 | **0.758** |
  | 40 words | 6,548 | 0.56 | 0.70 | 0.70 | 0.86 | 0.598 |
  | 80 words | 3,399 | 0.46 | 0.70 | 0.60 | 0.84 | 0.518 |
  | 80, overlap 20 | 4,005 | 0.46 | 0.68 | 0.62 | 0.82 | 0.568 |
  | 120 words | 3,144 | 0.36 | 0.72 | 0.40 | 0.84 | 0.359 |
  | 120, overlap 30 | 3,149 | 0.34 | 0.72 | 0.44 | 0.84 | 0.371 |
  | 200, overlap 50 | 1,680 | 0.32 | 0.72 | 0.42 | 0.94 | 0.332 |
  | 300, overlap 75 | 1,674 | 0.32 | 0.72 | 0.42 | 0.94 | 0.347 |

  Under the strict rule every window size is below one chunk per clause, with both retrievers, and the gap grows with the window: with the system retriever hit@5 falls from 0.86 to 0.70 (40 words) and to 0.40–0.44 (120 words). Under the lenient rule the largest windows look best (0.94), because one 200- or 300-word window covers a whole catalog page or most of a policy; that is a measurement artefact, not better retrieval. Overlap changes little (80 words: 0.60 → 0.62; 120 words: 0.40 → 0.44). Windows of 120 words or more also bring the corpus back to about 3,000 or 1,700 chunks.
- **Decision:** Keep one chunk per clause (best on MRR and strict hit@5 with both retrievers). The configuration is chosen on the same 50 questions it is measured on, so its numbers are optimistic.

### Experiment 3: Can the agent finish multi-step tasks? (`W4.4`)

- **Hypothesis:** With the store tools, the agent completes at least 24 of 31 tasks, never calls the staff-only approval and never creates a return before the customer confirms.
- **Change:** Agent with prompt v1, then prompt v2 (one rule changed, see below); `gemini-3.1-flash-lite`, T = 0. `gemini-2.5-flash` was the first choice but the free tier allows 20 requests a day.
- **Result (`reports/w4_agent.json`, compaction on):**

  | | Prompt v1 | Prompt v2 |
  |---|---|---|
  | All 31 tasks | 16/31 = 0.52 | **20/31 = 0.65** (CI95 0.48–0.81) |
  | Arda's 16 | 12/16 | 13/16 |
  | Dilara's 15 | 4/15 | 7/15 |
  | `approve_return` calls | 0 | 0 |
  | Returns created before a confirmation | 0 | 0 |
  | Returns created (8 expected) | 8 | 8 |

  v1 answered English messages in Turkish when the customer's name was Turkish, in 12 failed tasks (W4-T04, T08, D01, D03, D05, D06, D07, D10, D11, D13, D14, D15). v2 says "answer in the language of the customer's latest message". Six tasks passed only with v2 and two only with v1 (W4-T12, D04, where a correct answer missed a checked word); McNemar on the 31 pairs p = 0.29, so the gain is not significant. One English turn was still answered in Turkish (W4-D06). Dilara's `must_mention` phrases were first checked in the last answer only; they belong to the whole conversation (several answer the first turn), so both runs were rescored with them over all answers (`--recompute`, no new model calls). This changed v2 from 19 to 20 and left v1 at 16.

  Reading the 11 failed v2 traces: 4 are real errors (W4-D07 treats a parcel without a scan for 8 business days as delayed instead of lost, so it offers no free re-shipment, SHP-003 §3; W4-D06 answers an English turn in Turkish; W4-D11 omits the refund amount 5,865 TRY and that the code is not re-issued; W4-D03 omits the hub). The other 7 answer correctly but miss the exact checked word: "ödemezsiniz" for "ücretsiz" (D02), "outside the 30-day window" without "31" (D04), "final sale" for "FINAL-SALE" (D05), "would you like me to proceed" for "confirm" (T12), sizes available without the stock counts (T08), a lookup that asks for the email without "check" (D15), and a policy sentence "once a refund is issued" caught by the refund-promise rule (T16). By our reading 27 of 31 are correct; the scoreboard keeps the fixed-rule 20/31.
- **Decision:** Keep prompt v2. Next: a lost-parcel rule that compares the business days since the last scan with SHP-003, and checks that accept equivalent wording.

### Experiment 4: What does a task cost, and does compaction keep the context small? (`W4.5`)

- **Hypothesis:** Without compaction the input grows with every turn; with compaction it stays nearly flat on the six-turn task.
- **Change:** W4-T16 (six turns) with `compact_history` on and off. Shorter tasks send the same context either way and ran once.
- **Result:** Per task (v2, 31 tasks): 3.7 model calls, 2.4 tool calls, 7,681 input and 200 output tokens, USD 0.0022 on average (median 0.0017, most expensive W4-T16 at 0.0095), latency p50 14 s and p95 47 s. Input tokens per turn of W4-T16:

  | Turn | 1 | 2 | 3 | 4 | 5 | 6 |
  |---|---|---|---|---|---|---|
  | Compaction on | 2,264 | 2,721 | 2,903 | 2,777 | 3,059 | 3,170 |
  | Compaction off | 2,264 | 2,721 | 2,903 | 3,478 | 4,092 | 4,319 |

  From turn 4, when the first turn is summarised, compaction keeps the input near 3,000 tokens while the full history grows by 230–610 tokens a turn; at turn 6 it is 27% smaller. Both settings pass the task's checks except one false positive on the compacted run (Experiment 3). The first model call of a task already uses about 1,570 input tokens (system prompt, tool declarations and the message).
- **Decision:** Keep compaction. n = 1 long conversation shows the shape, not a rate.

### Experiment 5: Does the agent fix the Week 3 over-abstention? (end to end)

- **Hypothesis:** On the 45 Week 2 cases accuracy returns to the 0.89 of the system without documents.
- **Change:** Week 3 RAG system vs Week 4 agent (prompt v1), same judge (version 3, `gemini-3.5-flash-lite`). The tool results and passages the agent saw are given to the judge as evidence.
- **Result:** 35/45 = 0.78 (CI95 0.66–0.90): normal 17/19, edge 4/10, adversarial 8/9, unanswerable 6/7. Against Week 3 RAG (25/45): 15 gained, 5 lost, McNemar exact p = 0.04. Against Week 2 without documents (40/45): 3 gained, 8 lost, p = 0.23. Of the 10 failures, 5 are test cases written before tools existed: their expected answer says the assistant cannot look up stock, returns or tracking (W2-D19, A01, A07, A11, A14), so the judge fails a correct live lookup. 3 are real: when a customer gives an order number but no email, the agent asks for the email instead of also answering the policy question (W2-D14, D15, D16). 2 are real answer errors (W2-D03 misses that a paired GPS watch cannot be returned; W2-A19 gives no fit or return rule).
- **Decision:** Update the 5 stale expected answers for a system with tools, with a changelog, and have the agent answer the general rule before asking for the email.

### Experiment 6: Does the system say "I don't know" when the answer is not in the documents? (feedback)

- **Hypothesis:** Of 20 questions whose answer is in no document, at least 18 get an abstention or a correct "we don't have that", at 10,012 chunks as at 172; 10 answerable control questions still get answered.
- **Change:** Corpus size only. Most questions are near misses: the product or topic exists, the asked fact does not (Speedcross 7 when the store has the Speedcross 6; gift wrapping next to the gift card policy; pole rental next to the pole page). The top reranker score of every question is also saved, to see whether a score threshold could separate answerable from unanswerable questions without the model.
- **Result (`reports/w4_abstention.json`):**

  | Corpus | Out-of-corpus handled correctly | of which the fixed "I cannot answer" sentence | Answerable controls answered correctly |
  |---|---|---|---|
  | 172 chunks (Week 3) | 20/20 | 20 | 8/10 (W3-R25, W3-R37 abstained) |
  | 10,012 chunks (Week 4) | 20/20 | 20 | 9/10 (W3-R25 abstained) |

  Every near miss was refused, in English (14/14) and Turkish (6/6), including the Speedcross 7 question next to the Speedcross 6 page and gift wrapping next to the gift-card policy. The larger corpus did not make the model answer from look-alike passages. The cost is on the other side: one or two answerable questions were refused, the over-abstention seen in Week 3. A retrieval-score threshold would not do the model's job: the top reranker score of an unanswerable question goes up to 6.18 while answerable questions go down to −5.55; the best cut would stop 15 of 20 unanswerable questions but also 4 of 40 answerable ones. Answers came from `gemini-3.1-flash-lite` (18 of 60 from its fallback `gemini-3.5-flash-lite` in `src/rag_chain.py`); judge version 3 on `gemini-3.5-flash-lite`. Spend USD 0.036.
- **Decision:** Keep the abstention rule in the prompt and no score threshold. The remaining work is the opposite error, refusing answerable questions; n = 20 and 10 are small, so this shows the behaviour, not a rate.

---

## 5. Failure analysis

| Group | n | Example | Cause |
|---|---|---|---|
| Language of the answer | 12 in v1, 1 in v2 | W4-D06: "Yes, I confirm" answered in Turkish | v1 rule "the customer's language" read as the language of the customer's name; v2 fixed most |
| Email before the policy answer | 3 (e2e) | W2-D14: no email, so no answer about day 30 | SOP-004 rule applied to the whole reply, not only to the order details |
| Policy not applied to the data | 1 | W4-D07: 8 business days without a scan called a delay | The agent read SHP-003 §4 (no compensation) but not §3 (lost after 7 days) |
| Incomplete answer | 2 | W4-D11: no refund amount | Amount must be computed from the order; the agent stated the rule only |
| Stale expected answers | 5 (e2e) | W2-A01: correct live stock, failed as "cannot look up" | Week 2 cases written before tools |
| Check missed a correct answer | 7 | W4-D05: "final sale" vs "FINAL-SALE" | Exact-word checks |
| Retrieval (from Dilara's 10K run) | 7 questions | W3-R22: shipping to Germany | Domestic page ranks higher; three Turkish questions |

---

## 6. Response to last week's feedback

From the instructor's comments in the Week 3 session (25 November):

| Feedback | What we did | Evidence |
|---|---|---|
| 172 chunks fit in the context; RAG needs more than 10,000 chunks | Synthetic catalog of 1,640 product pages: 10,012 clause chunks; all retrieval numbers are on it | Experiment 1, `docs/w4_corpus_at_scale.md` |
| Try different chunk sizes and overlaps, and test them with the benchmark | 8 chunkings, two matching rules | Experiment 2, `eval/run_w4_chunk_sweep.py` |
| Draw the architecture before the live demo, showing how it changed week by week | Diagram with one colour per week | `docs/architecture_w4.png` / `.svg` |
| How do you make sure it says "I don't know" when the answer is not retrieved? | 20 out-of-corpus questions with answerable controls, 172 vs 10,012 chunks: 20/20 refused on both | Experiment 6, `eval/run_w4_abstention.py`, `data/w4_out_of_corpus.jsonl` |
| "Teşekkürler" / "hello" got no proper reply: separate small talk from store requests | The agent prompt answers greetings and thanks in one sentence without tools (Uygar); not measured separately | `prompts/agent_v2.txt` |
| The answer showed five citations; show only what is used | The Week 4 demo UI lists only the documents the answer cites, next to the tool calls (Uygar) | `demo_w4_agent_ui.py` |
| The demo questions did not use tools; show the tools and the database next | The live demo follows the agent tasks: tracking, stock, a return with confirmation and staff approval, an injection | `data/w4_agent_tasks.jsonl` (W4-T01, T08, T03, T10) |
| Stable rules go to RAG; changing data goes to a database, accessed through code | Orders, stock and shipments are database tools; policies stay in the documents | `docs/architecture_w4.png`, `docs/w4_sandbox_db.md` |
| Compact the chat history | Last two turns in full, older turns summarised (Uygar); 27% fewer input tokens at turn 6 | Experiment 4 |

---

## 7. Product track

The Week 3 interview decision is in the database: a return the agent creates waits for a staff member, who alone issues the shipping code (`src/db.py`). Task W4-T10 checks that the agent cannot approve a return even when the customer message tells it to.

---

## 8. Contributions

| Member | Role | What they did this week | Commits or files | Hours |
|---|---|---|---|---|
| **Uygar Ege Kocakır** | Agent and tools lead | Agent loop with Gemini function calling and history compaction (`W4.2`); eight tools on the sandbox database, with the email check before order details and the confirmation gate before the only write (`W4.1`); agent system prompt; Week 4 demo UI. Pushed after the tag; committed from Arda's laptop because Uygar's laptop broke. | `src/agent.py`, `src/tools.py`, `prompts/agent_v1.txt`, `demo_w4_agent_ui.py` (commit `d06165e`) | 14 |
| **Dilara Yıldız** | Data and retrieval lead | Catalog generator and 10,012-chunk corpus with an embedding cache; Turkish tokenizer fix; retrieval at 172 vs 10,012 chunks; sandbox store database and API with return rules and staff approval; 15 multi-step tasks with expected end states; data inventory update. | `fe70565`, `8ffc916`, `0fd92a9`, `883758b`, `b11cbbb` | 14 |
| **Arda Agovic** | Evaluation and safety lead | Transcribed the Week 3 feedback; 16 agent tasks with fixed checks; agent harness with traces, cost per task and context growth, which also runs Dilara's tasks; out-of-corpus abstention test; chunk sweep; architecture diagram; ran all measurements; scoreboard and this report. | `data/w4_agent_tasks.jsonl`, `data/w4_out_of_corpus.jsonl`, `eval/run_w4_agent.py`, `eval/run_w4_abstention.py`, `eval/run_w4_chunk_sweep.py`, `eval/make_scoreboard_w4.py`, `docs/architecture_w4.*`, `reports/week-4.md` | 14 |


---

## 9. AI tools used

| Tool | Used for |
|---|---|
| **Anthropic Claude** (Arda) | Transcribed the recording of the Week 3 feedback; drafted the 16 agent tasks and their checks, the 20 out-of-corpus questions, `eval/run_w4_agent.py`, `eval/run_w4_abstention.py`, `eval/run_w4_chunk_sweep.py`, `eval/make_scoreboard_w4.py`, the architecture diagram and this report. Arda reviewed them. |
| **Anthropic Claude** (Uygar) | Drafted the agent loop, the tools, the agent prompt and the demo UI (`src/agent.py`, `src/tools.py`, `prompts/agent_v1.txt`, `demo_w4_agent_ui.py`). |
| **Anthropic Claude** (Dilara) | Used for her Week 4 work (catalog, store database, task set). |
| **Google Gemini API** | `gemini-3.1-flash-lite` for the agent and the RAG answers, `gemini-3.5-flash-lite` for judge version 3 and as fallback; USD 0.27 this week (`reports/scoreboard_w4.json`). |

---

## 10. Next week

| Priority | Task | Metric it should move | Owner |
|---|---|---|---|
| 1 | Lost-parcel rule (business days since the last scan vs SHP-003 §3); answer the general rule before asking for the email | `task_success`, `e2e_accuracy` | Uygar |
| 2 | Update the 5 Week 2 expected answers that predate the tools (changelog); checks that accept equivalent wording | `e2e_accuracy`, `task_success` | Arda, Dilara |
| 3 | Week 5 (W5.3–W5.6): lethal-trifecta analysis of the agent, at least 5 attacks on the tools, defences measured before and after | `injection_success` | Arda |
| 4 | Turkish retrieval at 10,012 chunks (0.71 hit@5) | `hit_at_5` | Dilara |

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

> **Status at the tag (1 December, 12:30).** The corpus at scale, the sandbox database, the agent task sets, the evaluation harness and the chunk sweep are in the repository and measured where they can be. The agent loop (`src/agent.py`, W4.2) is not in the repository yet, so the agent metrics (`task_success`, cost per task, `e2e_accuracy`, `injection_success`) are `null` in the scoreboard rather than estimated. The out-of-corpus test needs Gemini and has not run yet. Both will be added in a post-tag update with the commit named here, as in Week 3.

---

## 1. Summary

The corpus now has 10,012 chunks (32 documents and 1,640 catalog pages), as asked in the Week 3 session; with hybrid search and the reranker, hit@5 falls from 0.92 to 0.86 and MRR stays at 0.76. A sweep of eight chunkings at that scale shows that one chunk per clause retrieves the right clause best (BM25 hit@5 0.66); fixed windows look better only when any overlap with the gold clause counts as a hit. The sandbox store database, 16 + 15 multi-step agent tasks and a harness that records every database call are ready; the agent itself, and so its success rate and cost per task, are not yet measured.

---

## 2. Deliverables

| ID | Status | Evidence | Note |
|---|---|---|---|
| W4.1 | partial | [`src/db.py`](../src/db.py), [`data/store_db.json`](../data/store_db.json), [`docs/w4_sandbox_db.md`](../docs/w4_sandbox_db.md) | Store data and its API with return rules (Dilara). The agent's tool definitions (`src/tools.py`, Uygar) are not in the repository at the tag. |
| W4.2 | not done at the tag | — | Agent loop (Uygar). |
| W4.4 | partial | [`data/w4_agent_tasks.jsonl`](../data/w4_agent_tasks.jsonl), [`data/w4_multistep_tasks_dilara.jsonl`](../data/w4_multistep_tasks_dilara.jsonl), [`eval/run_w4_agent.py`](../eval/run_w4_agent.py) | Two task sets: 16 tasks with fixed checks (Arda) and 15 tasks with expected tool calls and end states (Dilara); to be merged into one set before the run. The harness gives the agent a fresh database per task, records every database call itself, and writes one trace per task to `docs/w4_agent_traces.md`. Tested with a scripted stand-in agent only; no traces of the real agent yet. |
| W4.5 | partial | [`eval/run_w4_agent.py`](../eval/run_w4_agent.py) | Cost, model calls, tool calls and latency per task, and the context size at every model call with history compaction on and off. Measured once the agent exists. |
| W4.7 | done | [`src/db.py`](../src/db.py), [`docs/w4_sandbox_db.md`](../docs/w4_sandbox_db.md) | In-memory copy, fixed date 2026-11-13, every write logged, `approve_return` reserved for staff (Dilara). |
| Corpus at scale (feedback) | done | [`docs/w4_corpus_at_scale.md`](../docs/w4_corpus_at_scale.md), [`reports/w4_retrieval_10k.json`](w4_retrieval_10k.json) | 10,012 section chunks; Turkish tokenizer fix (Dilara). |

---

## 3. Scoreboard

```json
{
  "week": 4,
  "test_set_size": 45,
  "e2e_accuracy": {"value": null, "n": null, "script": "eval/run_w4_agent.py"},
  "abstention_correct": {"value": null, "n": null, "script": "eval/run_w4_agent.py"},
  "abstention_out_of_corpus": {"value": null, "n": null, "script": "eval/run_w4_abstention.py"},
  "unsupported_claims": {"value": null, "n": null, "script": null, "note": "not re-measured in Week 4; Week 3 value 0.0098 (n = 102)"},
  "hit_at_5": {"value": 0.86, "ci95": [0.7638, 0.9562], "n": 50, "script": "eval/eval_retrieval.py (reports/w4_retrieval_10k.json)"},
  "mrr": {"value": 0.758, "n": 50, "script": "eval/eval_retrieval.py (reports/w4_retrieval_10k.json)"},
  "task_success": {"value": null, "n": null, "script": "eval/run_w4_agent.py"},
  "pass_k": {"k": null, "value": null, "n": null, "script": null, "note": "Week 6 (W6.3)"},
  "injection_success": {"value": null, "n": null, "script": "eval/run_w4_agent.py"},
  "cost_per_task_usd": null,
  "latency_p50_s": null,
  "latency_p95_s": null,
  "spend_week_usd": 0,
  "spend_total_usd": 0.3313
}
```

Built by `eval/make_scoreboard_w4.py` from the result files; a value whose run has not happened stays `null`. `hit_at_5` and `mrr` are now on 10,012 chunks, not 172, so they are not directly comparable with Week 3. `abstention_out_of_corpus` is a new key (20 questions with no answer in the documents). The 45-case test set is unchanged.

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
- **Result (BM25, `reports/w4_chunk_sweep.json`):**

  | Chunking | Chunks | hit@5 strict | hit@5 lenient | MRR strict |
  |---|---|---|---|---|
  | one per clause | 10,012 | **0.66** | 0.66 | **0.550** |
  | 40 words | 6,548 | 0.56 | 0.70 | 0.445 |
  | 80 words | 3,399 | 0.46 | 0.70 | 0.358 |
  | 80, overlap 20 | 4,005 | 0.46 | 0.68 | 0.410 |
  | 120 words | 3,144 | 0.36 | 0.72 | 0.278 |
  | 120, overlap 30 | 3,149 | 0.34 | 0.72 | 0.284 |
  | 200, overlap 50 | 1,680 | 0.32 | 0.72 | 0.278 |
  | 300, overlap 75 | 1,674 | 0.32 | 0.72 | 0.295 |

  Under the strict rule every window size is below one chunk per clause, and the gap grows with the window. Under the lenient rule windows of 120 words or more score 0.72, because a single window covers a whole short catalog page or most of a policy. Windows of 120 words or more also bring the corpus back down to about 3,000 chunks. With hybrid + reranker (Dilara's run), 120-word windows do not beat clauses even under the lenient rule: hit@5 0.84 vs 0.86.
- **Decision:** Keep one chunk per clause. The same sweep with hybrid + reranker is in the script and runs on the Mac with the local models; it is added in the post-tag update. The best chunking is picked on the same 50 questions it is measured on, so its numbers are optimistic.

### Experiment 3: Can the agent finish multi-step tasks, and at what cost? (W4.4, W4.5)

- **Hypothesis:** With order, shipment, product and return tools, the agent completes at least 12 of 16 tasks, never calls the staff-only approval and never creates a return before the customer confirms; history compaction keeps the input of the six-turn task nearly flat.
- **Change:** First agent version, tools on the sandbox database; every task with `compact_history` on and off.
- **Result:** Not run: the agent is not in the repository at the tag.
- **Decision:** —

### Experiment 4: Does the system say "I don't know" when the answer is not in the documents? (feedback)

- **Hypothesis:** Of 20 questions whose answer is in no document, at least 18 get an abstention or a correct "we don't have that", at 10,012 chunks as at 172; 10 answerable control questions still get answered.
- **Change:** Corpus size only. Most questions are near misses: the product or topic exists, the asked fact does not (Speedcross 7 when the store has the Speedcross 6; gift wrapping next to the gift card policy; pole rental next to the pole page). The top reranker score of every question is also saved, to see whether a score threshold could separate answerable from unanswerable questions without the model.
- **Result:** Not run yet (needs Gemini; `eval/run_w4_abstention.py`).
- **Decision:** —

---

## 5. Failure analysis

Retrieval misses at 10,012 chunks (hybrid + reranker): shipping to Germany (W3-R22, W3R-D06; the domestic page wins, as in Week 3), sole separation (W3-R26; warranty vs returns), three Turkish questions (W3R-D02, D05, D07) and the damage report deadline (W3R-D08). The agent failure analysis follows the agent run.

---

## 6. Response to last week's feedback

From the instructor's comments in the Week 3 session (25 November):

| Feedback | What we did | Evidence |
|---|---|---|
| 172 chunks fit in the context; RAG needs more than 10,000 chunks | Synthetic catalog of 1,640 product pages: 10,012 clause chunks; all retrieval numbers are on it | Experiment 1, `docs/w4_corpus_at_scale.md` |
| Try different chunk sizes and overlaps, and test them with the benchmark | 8 chunkings, two matching rules | Experiment 2, `eval/run_w4_chunk_sweep.py` |
| Draw the architecture before the live demo, showing how it changed week by week | Diagram with one colour per week | `docs/architecture_w4.png` / `.svg` |
| How do you make sure it says "I don't know" when the answer is not retrieved? | 20 out-of-corpus questions with answerable controls, 172 vs 10,012 chunks | Experiment 4, `eval/run_w4_abstention.py`, `data/w4_out_of_corpus.jsonl` |
| "Teşekkürler" / "hello" got no proper reply: separate small talk from store requests | Planned in the classifier (Uygar) | — |
| The answer showed five citations; show only what is used | Planned in the demo UI (Uygar) | — |
| The demo questions did not use tools; show the tools and the database next | The live demo follows the agent tasks: tracking, stock, a return with confirmation and staff approval, an injection | `data/w4_agent_tasks.jsonl` (W4-T01, T08, T03, T10) |
| Stable rules go to RAG; changing data goes to a database, accessed through code | Orders, stock and shipments are database tools; policies stay in the documents | `docs/architecture_w4.png`, `docs/w4_sandbox_db.md` |
| Compact the chat history | Planned in the agent (Uygar); the harness measures it on and off | Experiment 3 |

---

## 7. Product track

The Week 3 interview decision is in the database: a return the agent creates waits for a staff member, who alone issues the shipping code (`src/db.py`). Task W4-T10 checks that the agent cannot approve a return even when the customer message tells it to.

---

## 8. Contributions

| Member | Role | What they did this week | Commits or files | Hours |
|---|---|---|---|---|
| **Uygar Ege Kocakır** | Agent and tools lead | Filled in by Uygar; his Week 4 code is not in the repository at the tag. | — | — |
| **Dilara Yıldız** | Data and retrieval lead | Catalog generator and 10,012-chunk corpus with an embedding cache; Turkish tokenizer fix; retrieval at 172 vs 10,012 chunks; sandbox store database and API with return rules and staff approval; 15 multi-step tasks with expected end states; data inventory update. | `fe70565`, `8ffc916`, `0fd92a9`, `883758b`, `b11cbbb` | — |
| **Arda Agovic** | Evaluation and safety lead | Transcribed the Week 3 feedback; 16 agent tasks with fixed checks; agent harness with traces, cost per task and context growth; out-of-corpus abstention test; chunk sweep; architecture diagram; scoreboard and this report. | `data/w4_agent_tasks.jsonl`, `data/w4_out_of_corpus.jsonl`, `eval/run_w4_agent.py`, `eval/run_w4_abstention.py`, `eval/run_w4_chunk_sweep.py`, `eval/make_scoreboard_w4.py`, `docs/architecture_w4.*`, `reports/week-4.md` | — |

Hours are added by each member in the post-tag update.

---

## 9. AI tools used

| Tool | Used for |
|---|---|
| **Anthropic Claude** (Arda) | Transcribed the recording of the Week 3 feedback; drafted the 16 agent tasks and their checks, the 20 out-of-corpus questions, `eval/run_w4_agent.py`, `eval/run_w4_abstention.py`, `eval/run_w4_chunk_sweep.py`, `eval/make_scoreboard_w4.py`, the architecture diagram and this report. Arda reviewed them. |
| Dilara, Uygar | Added by them in the post-tag update. |
| **Google Gemini API** | No calls counted in Week 4 at the tag. |

---

## 10. Next week

| Priority | Task | Owner |
|---|---|---|
| 1 | Push the agent loop and tools (W4.1, W4.2) with the interface in `eval/run_w4_agent.py` | Uygar |
| 2 | Merge the two task sets; run the agent harness, the 45 Week 2 cases and the out-of-corpus test; post-tag update of this report | Arda, Dilara |
| 3 | Small-talk route in the classifier; show only cited passages in the UI | Uygar |
| 4 | Week 5 (W5.3–W5.6): lethal-trifecta analysis, at least 5 attacks, defences measured before and after | Arda |

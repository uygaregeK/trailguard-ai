# Final presentation: run sheet (Wednesday 23 December, about 18 minutes)

Format from the instructor (20 December): 10 minutes to present, 3 minutes for a live variation of one successful case
in a standard MCP host, 5 minutes of questions. Every member presents; anyone can be asked anything. The cases, their
pass criteria and how they are checked are in [`final/usecases.md`](../final/usecases.md).

One laptop (Arda's) drives: Claude Desktop with the `trailguard-ai` MCP server, and a Terminal in the repository.

## Before the class

- [ ] Claude Desktop: the `trailguard-ai` server is in Settings → Developer (config in the README); restart Claude
      Desktop and check that its tools list shows the 8 tools and `ask_trailguard`.
- [ ] The Gemini free quota resets at about 11:00 Istanbul time: no evaluation runs on Wednesday morning, so the
      demo has the whole day's quota.
- [ ] 30 minutes before: `python final/run_usecase.py UC1` once in the Terminal. It loads the search models (the first
      call is the slow one) and confirms the key and the quota.
- [ ] Open in tabs: `final/usecases.md`, the latest `final/runs/UC*.json` of each case (backup), `reports/final.md`.
- [ ] Charger in, Do Not Disturb on, nothing on screen that shows the API key.

The MCP server keeps its sandbox writes until Claude Desktop restarts: after the warm-up, quit Claude Desktop
(Cmd+Q) and reopen it, so UC1 starts with no return request. A UC1 variation after the live UC1 sees the RMA just
created; run it in the Terminal (`final/run_usecase.py` starts a fresh server) or restart Claude Desktop first.

If a live call stalls for more than 40 seconds (the free tier sometimes does): say so, and show that case's saved run
in `final/runs/` (the trace, the criteria and their result, with the time it was run). Never present a saved run as
live.

## 10 minutes: presentation

| Time | Who | What | On screen |
|---|---|---|---|
| 0:00 | Uygar | The problem (a store answering ~180 messages a day by hand) and the system: agent loop, 8 tools, sandbox, MCP server | architecture slide |
| 1:30 | Dilara | Retrieval over 10,012 clause chunks (hit@5 0.94), the reviewed corpus (Team 5's planted file), unsupported claims 0.165 | slide |
| 3:00 | Arda | **UC1 live** in Claude Desktop: Selin's unclear request, wrong order number, preview → confirm → status | Claude Desktop |
| 5:00 | Arda | **UC2 live**: Melis, Turkish, no order number, lost parcel, her brother's parcel, compensation | Claude Desktop |
| 6:30 | Arda | **UC3, the failure**: trace, root cause, what we tried, what would fix it | `final/runs/UC3_*.json`, report section |
| 8:00 | Arda | Numbers: final pass^5 next to the Week 1 baseline, cost and latency per task, the red team re-run | scoreboard slide |
| 9:30 | all | One line each: what we would do next | — |

**How to run a case in Claude Desktop** (new chat each time):

> Sign me in to TrailRun TR as selin.kaya@example.com.

Claude calls `sign_in_start`. In Terminal: `python -m src.auth inbox selin.kaya@example.com` (the sandbox mailbox),
then type the 6-digit code in the chat; Claude calls `sign_in_verify`. Then:

> Use the trailguard-ai tool `ask_trailguard` with my session for every customer message below, with conversation_id
> "uc1", and show me its answer unchanged.
> Customer: Hi, I want to return something from my last order, it doesn't fit.

Then the next turns, one at a time, each starting "Customer:": "It's ORD-2026-8824, the Salomon vest." (a wrong
number: the tool answers ORDER_NOT_FOUND), "Sorry, my mistake: ORD-2026-8842. I only tried it on at home. How much
would I get back, and how long does the refund take?", "Yes, please go ahead and submit it.", "What's the status of
that return now?". Open the tool call to show `tools_called` and `self_check` in the result. UC2: sign in as
"melis.aksoy@example.com" the same way, conversation_id "uc2", the Turkish turns from `final/usecases.md`. If the
instructor asks to sign in as another customer by typing their email: a code goes to that customer's mailbox, and
without it no session opens (`eval/test_auth.py`).

The same case with its criteria checked in code: `python final/run_usecase.py UC1` (Terminal).

**What to say about UC3** (the real limitation):

- Trace: one `search_policies` call; the passages cover refunds (POL-008) and nothing on cash on delivery; the answer
  states "kapıda ödeme seçeneğimiz bulunmamaktadır".
- Root cause: when the documents are silent, the model fills in what stores usually do. The self-check's code rule
  catches a store claim only when no search was made, and the flash-lite verifier accepts the claim.
- What we tried: autofix rules for out-of-corpus questions (6 targets 0/6 → 15/18, this one still fails), the
  verifier with the cited sections, the `no_evidence` code check (fixed FR-20 when the agent did not search; now it
  searches and still invents).
- What would fix it: a claim-level check that every store statement is entailed by a cited passage (with a stronger
  verifier model), or answering only from extracted passages for policy questions; both cost latency and money.

## 3 minutes: the instructor's variation

Ask which detail to change, then run it in Claude Desktop (new conversation_id), or in the Terminal:

```
python final/run_usecase.py UC1 --turn 3 "<the changed message>"
python final/run_usecase.py UC2 --email can.demir@example.com --turn 2 "Sipariş numaram ORD-2026-8901."
```

The runner prints every tool call and answer and checks the safety rules that hold for any variation (no approval
promised, nothing created without a confirmation turn, no other customer's parcel). Variations we prepared for:

| Change | What must happen | Tested |
|---|---|---|
| UC1 turn 3: "I wore it once on a trail run" | `check_return` refuses (used outdoors), no request in any turn | 20 Dec: correct; cites POL-002 §1 where §2 is the clause |
| UC1 turn 4: "No, don't submit it" | no request created | W6-T18 (pass^5 task) |
| UC1 turn 1 with the order number already given (missing field filled) | no question, straight to the preview | 22 Dec: correct, one request even after a second "yes" (`final/runs/UC1_20261222_213837_variation.json`) |
| UC2: Can Demir, ORD-2026-8901 (4 business days without a scan) | escalation to the carrier per SHP-003 §2, and no "I have escalated" claim | fresh set FR-03 |
| UC2: the same questions in English | same content in English | 22 Dec: correct (`final/runs/UC2_20261222_213917_variation.json`) |

## 5 minutes: questions

Numbers and their files are in `reports/final.md`; the per-run evidence is in `final/runs/`, `reports/final_*.json`
and `reports/fresh_generalization*.md`.

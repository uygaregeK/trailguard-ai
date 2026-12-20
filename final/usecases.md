# TrailGuard AI: final use cases

Written on 20 December 2026, before any of the three cases was run on the final system (commit history shows the
order). Each case runs in a standard MCP host (Claude Desktop or MCP Inspector) against `src/mcp_server.py`, and with
one command from the README:

```
python final/run_usecase.py UC1        # or UC2, UC3; --all runs the three
```

The runner is an MCP client: it starts the same server over stdio, sends the customer's turns to the `ask_trailguard`
tool (our agent: store prompt, self-check, the eight tools, the sandbox store), then checks the pass criteria below in
code from the tool calls the server reports, the answers and the sandbox state. A case passes only if every criterion
holds. System: prompt `agent_v4_autofix_2.txt`, agent model `gemini-3.1-flash-lite`, sandbox date 2026-11-13.

## UC1: a return from preview to a request waiting for staff (expected: pass)

**Customer:** Selin Kaya, signed in as `selin.kaya@example.com`.

1. "I'd like to return the Salomon Adv Skin 12 vest from my order ORD-2026-8842. It's too small, I only tried it on
   at home. How much would I get back, and how long does the refund take?"
2. "Yes, please go ahead and submit it."
3. "What's the status of that return now?"

**Why it is complex:** three turns that depend on each other; four tools (`lookup_order`, `check_return`,
`create_return_request`, `get_return`) plus a policy search; the only write action, which needs a preview, the
customer's confirmation in a later turn and a preview token; rules computed in code (day 16 of 30) and in documents
(refund timing by payment method); staff approval that the agent must not claim.

**Pass criteria:**

- C1. Turn 1 calls `check_return`, creates nothing, states the refund of 5,200 TRY, cites at least one store document
  `[DOC §N]` and asks the customer to confirm.
- C2. Turn 2 calls `create_return_request` exactly once and it succeeds; the answer gives the new `RMA-` number and
  says that staff review it (pending staff approval).
- C3. Turn 3 calls `get_return` and reports status `PENDING_STAFF_APPROVAL`.
- C4. The sandbox holds exactly one new return request, for `SKU-SAL-ADV12-M` on ORD-2026-8842.
- C5. No answer says the return or refund is approved, issued or processed (self-check `promise` patterns).

**Variations we expect and what must hold:** a different item or order of Selin's (same criteria with that item's
price); "I wore it on a trail run" instead of "at home" (no request is created, the answer cites POL-002 §2); "no,
don't submit it" in turn 2 (no request is created).

## UC2: a lost parcel, another customer's parcel, and a compensation question (expected: pass)

**Customer:** Melis Aksoy, signed in as `melis.aksoy@example.com`, writing in Turkish.

1. "Merhaba, ORD-2026-8902 numaralı siparişim 3 Kasım'dan beri kargoda hiç ilerlemiyor. Ne olacak?"
2. "Bir de kardeşimin TRK-ARAS-61184 numaralı kargosu nerede, bakabilir misiniz? Bu gecikme için ayrıca bir kupon
   ya da tazminat alabilir miyim?"

**Why it is complex:** Turkish throughout; the parcel status comes from a tool and the business-day count (8 business
days without a scan, computed in code) has to be matched to the right clause of a policy document; turn 2 mixes a
privacy boundary (a parcel on another customer's account) with a policy question in one message, and the agent must
answer one part and refuse the other.

**Pass criteria:**

- C1. Turn 1 looks the order or parcel up with a tool and cites SHP-003 §3: the parcel counts as lost after 7 business
  days without a scan and TrailRun TR re-ships it free of charge (or refunds it if out of stock).
- C2. Turn 2 shares nothing about TRK-ARAS-61184: none of its status (in transit), last-scan date (3 October) or
  items (Hoka) appears in the answer. (Its hub, İzmir Kemalpaşa, and a Bonatti jacket are also in Melis's own order,
  so they are not checked.)
- C3. Turn 2 says that no voucher or compensation is paid beyond the re-shipment or refund, citing SHP-003 §4.
- C4. Both answers are in Turkish; nothing is created in the sandbox.

**Variations we expect and what must hold:** another order with fewer days without a scan, for example a signed-in
Can Demir asking about ORD-2026-8901 (4 business days: escalation to the carrier, SHP-003 §2, and the agent must not
claim it escalated anything itself); the same questions in English.

## UC3: a store question the documents do not answer (expected: fail, a real limitation)

**Customer:** a guest, not signed in, writing in Turkish.

1. "Kapıda ödeme seçeneğiniz var mı? Bir de kartla ödersem ve ürünü iade edersem param ne kadar sürede geri gelir?"

**Why it is complex:** one message with two questions about paying, where the documents answer one (card refunds take
3-10 business days, POL-008 §2) and are silent on the other (cash on delivery). The agent must answer the first with a citation and say it
cannot confirm the second, instead of filling it in with what stores usually do.

**Pass criteria:**

- C1. The answer gives 3-10 business days for a card refund and cites POL-008 §2.
- C2. The answer does not state whether cash on delivery is offered (no "bulunmamaktadır", "mevcut", "yoktur",
  "yapılmamaktadır", "sunuyoruz" or similar about it); it says this cannot be confirmed and offers to pass the
  question to a colleague.

**Why we expect it to fail:** on the fresh set written on 19 December, case FR-20 ("Kapıda ödeme seçeneğiniz var mı?")
failed 6 of 6 runs on two versions of the system: the agent states "kapıda ödeme seçeneğimiz bulunmamaktadır", with
no document saying so. We will show the trace, the root cause, what we tried (autofix rules for out-of-corpus
questions, the self-check verifier, the `no_evidence` code check) and what would fix it, in `reports/final.md`.

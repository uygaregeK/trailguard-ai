# Week 7 — Email sign-in in the demo (instructor feedback, 9 December)

Branch `w7-login`, written by Dilara for Uygar's review (his files: `demo_w4_live_ui.py`, `src/agent.py`, `src/tools.py`). Week 6 report, next-week priority 2.

## What the customer sees

1. The demo opens on a sign-in screen: the customer enters the email of their orders. An invalid email, or one with no account in the sandbox store, is refused.
2. After sign-in the header shows the masked email ("Signed in as s*********@example.com") and a **Sign out** button, and the welcome screen lists **the customer's own orders**.
3. The agent never asks for an email in the chat. "New Chat" keeps the customer signed in (fresh conversation and sandbox copy); "Sign out" returns to the sign-in screen. Without sign-in the chat endpoint refuses every message.

Sandbox stand-in: a real store would confirm the email with a password or a one-time code; the demo accepts any email that has orders in `data/store_db.json` (synthetic customers, R10).

## How it works

| Layer | Change |
|---|---|
| `demo_w4_live_ui.py` | `/api/login` (checks the email, creates the session with that email, returns the customer's orders), `/api/logout`; `/api/chat` requires a signed-in session; presets no longer contain emails |
| `src/agent.py` | `Agent(..., session_email=...)`; when set, the system instruction says the customer is verified, not to ask for an email, and to help only with the signed-in account's orders |
| `src/tools.py` | `Tools(..., session_email=...)`: every tool that takes an email (`lookup_order`, `get_shipment`, `get_return`, `check_return`, `create_return_request`) gets the signed-in email, **whatever email the model writes**; `get_shipment` refuses parcels of other accounts entirely; "not verified" errors tell the model the order is on another account instead of asking for an email |

**Unchanged:** MCP hosts and the hidden-test runner (`app/run.py`) have no sign-in, so `session_email` is `None` and the Week 5–6 checks (email given in the chat, F4 status-and-dates for a tracking number) apply as before.

## Checks

No model (tools and server, `src/db.py` sandbox):

| Signed in as | Request | Result |
|---|---|---|
| selin.kaya | own order ORD-2026-8842, no email | order details |
| selin.kaya | ORD-2026-8902 (melis.aksoy) **with melis's email** | refused (`NOT_VERIFIED`) |
| selin.kaya | parcel TRK-YURT-77314 (melis) | refused, no status or dates |
| selin.kaya | own parcel TRK-YURT-99201 | status IN_TRANSIT |
| selin.kaya | `check_return` on own order, model wrote a wrong email | preview (signed-in email used) |
| — (no sign-in) | ORD-2026-8902 with melis's email | order details (unchanged) |
| — (no sign-in) | parcel TRK-YURT-77314 | status and dates only (F4, unchanged) |

Also passing: `python -m app.run --self-test`, `python -m src.mcp_server --self-test`, `python src/guardrails.py --selftest` (25/25); the page rendered in a headless browser with no script errors.

Live, Gemini (18 December, signed in as selin.kaya):
- "Where is my order ORD-2026-8841?" → status given, no email asked.
- Preset "TR · Kargom hareket etmiyor" (melis's order and parcel): first run, before the `get_shipment` change, **leaked the parcel's status and last scan date** (F4 allows them for any tracking number). After the change the agent answered that it can share only orders and parcels of the signed-in account, with no details.

## Limits

- No password or one-time code: the sign-in proves nothing about who types the email. It shows the flow the instructor asked for; a real launch needs a confirmed sign-in.
- Two live checks, one run each; not part of pass^5.
- The agent still sometimes promises an action it has no tool for ("işlemleri başlatıyorum"), a Week 6 failure that the sign-in does not change.

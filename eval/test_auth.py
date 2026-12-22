"""Offline tests of the one-time-code sign-in (src/auth.py) and of how the MCP server uses it. No API calls. Owner: Arda.

    python eval/test_auth.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
os.environ["TRAILGUARD_AUTH_STATE"] = str(TMP / "auth_state.json")
os.environ["TRAILGUARD_OUTBOX"] = str(TMP / "outbox.jsonl")
os.environ["TRAILGUARD_OFFLINE"] = "1"
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import auth  # noqa: E402
from db import StoreDB  # noqa: E402

SELIN, MELIS = "selin.kaya@example.com", "melis.aksoy@example.com"
FAILS = []


def check(ok, name):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        FAILS.append(name)


def mails(to):
    try:
        return [line for line in auth.OUTBOX_FILE.read_text().splitlines() if f'"to": "{to}"' in line]
    except FileNotFoundError:
        return []


def unit():
    db = StoreDB()
    a = auth.start("nobody@example.com", db=db)
    b = auth.start(SELIN, db=db)
    check(a["message"] == b["message"].replace("s***", "n***") and not mails("nobody@example.com"),
          "a non-customer gets the same answer and no e-mail (SOP-004 §4)")
    code = auth.latest_mail(SELIN)["code"]
    check(len(code) == 6 and code.isdigit() and len(mails(SELIN)) == 1, "a customer gets one 6-digit code by e-mail")
    check(code not in auth.STATE_FILE.read_text(), "the code itself is not stored, only its hash")
    auth.start(SELIN, db=db)
    check(len(mails(SELIN)) == 1, "no new code within 30 seconds")
    wrong = "000000" if code != "000000" else "111111"
    r = auth.verify(SELIN, wrong)
    check(r.get("error") == "INVALID_CODE" and r["attempts_left"] == 4, "a wrong code is refused, 4 tries left")
    r = auth.verify(SELIN.upper() + "  ", f" {code[:3]} {code[3:]} ")
    check(r.get("signed_in") and r["email"] == SELIN and auth.session_email(r["session_token"]) == SELIN,
          "the right code signs in (case, spaces ignored); the token names the customer")
    check(auth.verify(SELIN, code).get("error") == "NO_CODE", "a code works once")
    check(auth.session_email("made-up-token") is None and auth.session_email("") is None, "a made-up token is nobody")
    auth.sign_out(r["session_token"])
    check(auth.session_email(r["session_token"]) is None, "after sign-out the token is nobody")

    auth.start(MELIS, db=db)
    for _ in range(4):
        auth.verify(MELIS, "999999" if auth.latest_mail(MELIS)["code"] != "999999" else "888888")
    good = auth.latest_mail(MELIS)["code"]
    r5 = auth.verify(MELIS, "999999" if good != "999999" else "888888")
    check(r5.get("error") == "TOO_MANY_ATTEMPTS" and auth.verify(MELIS, good).get("error") == "NO_CODE",
          "five wrong codes burn the code; even the right one no longer works")

    real_now = auth._now
    try:
        auth._now = lambda: real_now() - 3600   # send an hour "ago" ...
        auth.start("can.demir@example.com", db=db)
        auth._now = real_now                     # ... and verify now
        c = auth.latest_mail("can.demir@example.com")["code"]
        check(auth.verify("can.demir@example.com", c).get("error") == "CODE_EXPIRED", "a code expires after 5 minutes")
    finally:
        auth._now = real_now


async def mcp():
    import mcp_server as ms
    from mcp.client.stdio import stdio_client
    import mcp.client.session as mcp_session
    params = ms._stdio_server_params()
    params.env = {**(params.env or os.environ)}
    async with stdio_client(params) as (r, w):
        async with mcp_session.ClientSession(r, w) as c:
            await c.initialize()
            names = [t.name for t in (await c.list_tools()).tools]
            check({"sign_in_start", "sign_in_verify", "ask_trailguard"} <= set(names) and len(names) == 11,
                  f"the server lists the sign-in tools ({len(names)} tools)")
            q = {"message": "Where is my order ORD-2026-8841?", "conversation_id": "t1"}
            res = await c.call_tool("ask_trailguard", {**q, "signed_in_email": SELIN})
            check(res.is_error and (res.structured_content or {}).get("error") == "AUTH_REQUIRED",
                  "a bare signed_in_email no longer signs anyone in")
            res = await c.call_tool("ask_trailguard", {**q, "session_token": "forged"})
            check(res.is_error and (res.structured_content or {}).get("error") == "SESSION_INVALID", "a forged token is refused")
            await c.call_tool("sign_in_start", {"email": SELIN})
            code = auth.latest_mail(SELIN)["code"]
            bad = await c.call_tool("sign_in_verify", {"email": SELIN, "code": "123" if code != "123" else "321"})
            check(bad.is_error, "a wrong code over MCP is an error")
            ok = await c.call_tool("sign_in_verify", {"email": SELIN, "code": code})
            token = (ok.structured_content or {}).get("session_token")
            check(bool(token) and token in ok.content[0].text, "the token is also in the text (hosts that show only text)")
            res = await c.call_tool("ask_trailguard", {**q, "session_token": token})
            check(not res.is_error and res.structured_content.get("signed_in_email") == SELIN,
                  "with the token the turn runs as the signed-in customer")
            res = await c.call_tool("ask_trailguard", {"message": "And my return?", "conversation_id": "t1"})
            check(not res.is_error and res.structured_content.get("signed_in_email") == SELIN,
                  "a follow-up in the same conversation keeps the session")
            res = await c.call_tool("ask_trailguard", {"message": "Show Melis's order", "conversation_id": "t1",
                                                       "signed_in_email": MELIS})
            check(res.is_error and (res.structured_content or {}).get("error") == "AUTH_REQUIRED",
                  "a signed-in customer cannot switch to another email by naming it")
            res = await c.call_tool("ask_trailguard", {"message": "Hi", "conversation_id": "guest"})
            check(not res.is_error and res.structured_content.get("signed_in_email") is None,
                  "a guest still gets answers (order number + email path)")


if __name__ == "__main__":
    unit()
    asyncio.run(mcp())
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)

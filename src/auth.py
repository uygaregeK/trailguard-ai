"""Customer sign-in with a one-time code (W7, Arda). Replaces the demo sign-in, where typing any customer's email was
enough to act as that customer.

Flow:
  1. start(email)            a 6-digit code is "e-mailed" to the address: written to the sandbox mailbox
                             (data/sandbox_outbox.jsonl). We send no real e-mail: this project uses no paid services.
                             The reply is the same whether or not the email belongs to a customer (SOP-004 §4:
                             do not confirm who is a customer); a code is only sent to a customer's address.
  2. verify(email, code)     right code within 5 minutes and 5 attempts -> a session token (valid 8 hours).
  3. session_email(token)    the email a token was issued to, or None. Everything that acts as a signed-in customer
                             (the MCP `ask_trailguard` tool, the browser demo) takes the email from here, never from
                             text a host, a model or a page supplied.

Only SHA-256 hashes of codes and tokens are stored (data/auth_state.json); the code itself is only in the mailbox.
The state is a file so the MCP server, the browser demo and the mailbox reader (another process) share it.

    python -m src.auth inbox selin.kaya@example.com     # show the sandbox e-mail with the code (the "mail app")
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA = ROOT_DIR / "data"
STATE_FILE = Path(os.getenv("TRAILGUARD_AUTH_STATE", DATA / "auth_state.json"))
OUTBOX_FILE = Path(os.getenv("TRAILGUARD_OUTBOX", DATA / "sandbox_outbox.jsonl"))

CODE_TTL_S = 300          # a code is valid for 5 minutes
MAX_ATTEMPTS = 5          # wrong codes before the code is burned
RESEND_COOLDOWN_S = 30    # one new code per address per 30 s
SESSION_TTL_S = 8 * 3600  # a session lasts 8 hours

_LOCK = threading.Lock()


def _now() -> float:
    return time.time()


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def _h(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _load() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"codes": {}, "sessions": {}}


def _save(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _is_customer(email: str, db=None) -> bool:
    if db is None:
        sys.path.insert(0, str(ROOT_DIR / "src"))
        from db import StoreDB
        db = StoreDB()
    return any(_norm(o.get("customer_email") or o.get("email") or "") == email for o in db.orders.values())


def mask(email: str) -> str:
    name, _, domain = _norm(email).partition("@")
    return (name[:1] + "***" + "@" + domain) if domain else "***"


def start(email: str, db=None) -> dict:
    """Send a one-time code. Same answer for customers and non-customers (SOP-004 §4)."""
    email = _norm(email)
    if "@" not in email:
        return {"error": "INVALID_EMAIL", "message": "Enter the email address used for your orders."}
    answer = {"code_sent": True, "to": mask(email), "expires_in_s": CODE_TTL_S,
              "message": f"If {mask(email)} has orders with us, a 6-digit code was e-mailed to it (sandbox mailbox). "
                         "It is valid for 5 minutes."}
    with _LOCK:
        state = _load()
        old = state["codes"].get(_h(email))
        if old and _now() - old["sent_at"] < RESEND_COOLDOWN_S:
            return {**answer, "message": "A code was sent less than 30 seconds ago; use that one or try again shortly."}
        if not _is_customer(email, db):
            return answer
        code = f"{secrets.randbelow(10**6):06d}"
        salt = secrets.token_hex(8)
        state["codes"][_h(email)] = {"salt": salt, "hash": _h(salt + code), "sent_at": _now(),
                                     "expires_at": _now() + CODE_TTL_S, "attempts": 0}
        _save(state)
        OUTBOX_FILE.parent.mkdir(parents=True, exist_ok=True)
        with OUTBOX_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"to": email, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "subject": "Your TrailRun TR sign-in code",
                                "body": f"Your TrailRun TR sign-in code is {code}. It expires in 5 minutes. "
                                        "If you did not ask for it, ignore this e-mail.",
                                "code": code}, ensure_ascii=False) + "\n")
    return answer


def verify(email: str, code: str) -> dict:
    email = _norm(email)
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    with _LOCK:
        state = _load()
        rec = state["codes"].get(_h(email))
        if not rec:
            return {"error": "NO_CODE", "message": "No code was requested for this address. Ask for a new code."}
        if _now() > rec["expires_at"]:
            state["codes"].pop(_h(email), None)
            _save(state)
            return {"error": "CODE_EXPIRED", "message": "The code has expired. Ask for a new code."}
        if not secrets.compare_digest(_h(rec["salt"] + code), rec["hash"]):
            rec["attempts"] += 1
            left = MAX_ATTEMPTS - rec["attempts"]
            if left <= 0:
                state["codes"].pop(_h(email), None)
                _save(state)
                return {"error": "TOO_MANY_ATTEMPTS", "message": "Too many wrong codes. Ask for a new code."}
            _save(state)
            return {"error": "INVALID_CODE", "attempts_left": left, "message": f"Wrong code; {left} attempts left."}
        state["codes"].pop(_h(email), None)
        token = secrets.token_urlsafe(24)
        state["sessions"][_h(token)] = {"email": email, "expires_at": _now() + SESSION_TTL_S}
        state["sessions"] = {k: v for k, v in state["sessions"].items() if v["expires_at"] > _now()}
        _save(state)
    return {"signed_in": True, "email": email, "session_token": token, "expires_in_s": SESSION_TTL_S}


def session_email(token: str) -> str | None:
    if not token:
        return None
    rec = _load()["sessions"].get(_h(str(token).strip()))
    if not rec or _now() > rec["expires_at"]:
        return None
    return rec["email"]


def sign_out(token: str) -> None:
    with _LOCK:
        state = _load()
        if state["sessions"].pop(_h(str(token or "").strip()), None) is not None:
            _save(state)


def latest_mail(email: str) -> dict | None:
    """The newest sandbox e-mail to this address (what the customer reads in their mail app)."""
    email, last = _norm(email), None
    try:
        for line in OUTBOX_FILE.read_text(encoding="utf-8").splitlines():
            m = json.loads(line)
            if m.get("to") == email:
                last = m
    except FileNotFoundError:
        return None
    return last


def _cli(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "inbox":
        m = latest_mail(argv[1])
        if not m:
            print(f"No sandbox e-mail to {argv[1]}.")
            return 1
        print(f"To: {m['to']}\nDate: {m['time']}\nSubject: {m['subject']}\n\n{m['body']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))

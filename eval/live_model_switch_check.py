"""Live check (real API calls, ~6): when gemini-3.1 times out in the middle of a turn, the retry on gemini-3.5 must
accept the conversation so far (tool calls made by 3.1) and finish the turn. 3.1 is made to time out on every call
after the first one of the turn. Owner: Arda.

    python eval/live_model_switch_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import agent as A  # noqa: E402
from db import StoreDB  # noqa: E402
from tools import Tools  # noqa: E402


class ReadTimeout(Exception):
    pass


def main():
    store = StoreDB()
    ag = A.Agent(store, retriever=Tools(store).retriever(), session_email="selin.kaya@example.com")
    ag.model = "gemini-3.1-flash-lite"
    real = ag.client.models.generate_content
    used = []

    def flaky(model, contents, config):
        used.append(model)
        if model == "gemini-3.1-flash-lite" and len(used) > 1:
            raise ReadTimeout("The read operation timed out (forced by the test)")
        return real(model=model, contents=contents, config=config)

    ag.client.models.generate_content = flaky
    out = ag.send("Can I return the Salomon vest from ORD-2026-8842? I only tried it on at home. How much would I get back?")
    tools = [s.get("name") for s in out.get("steps", []) if s.get("type") == "tool"]
    answer = out.get("answer") or out.get("final") or ""
    print("models used:", used)
    print("tools:", tools)
    print("answer:", answer[:400])
    ok = ("gemini-3.5-flash-lite" in used and "5,200" in answer.replace(".", ",") or "5200" in answer) \
        and "colleague" not in answer.lower()
    print("LIVE_SWITCH_OK" if ok else "LIVE_SWITCH_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

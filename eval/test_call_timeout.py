"""Offline tests of the model-call time limit in src/agent.py (W7, final run 21 Dec: a free-tier call hung for minutes
and the turn ended with the hand-off answer). No API calls. Owner: Arda.

    python eval/test_call_timeout.py
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

import agent as A  # noqa: E402
from google import genai  # noqa: E402
from google.genai import types  # noqa: E402
from google.genai.errors import APIError  # noqa: E402


MODELS_USED = []


class Resp:
    function_calls = None


class Models:
    def __init__(self, plan, seen):
        self.plan, self.seen = plan, seen

    def generate_content(self, model, contents, config):
        self.seen.append(config.http_options.timeout if config.http_options else None)
        MODELS_USED.append(model)
        x = self.plan.pop(0)
        if isinstance(x, BaseException):
            raise x
        return x


class Client:
    def __init__(self, plan, seen):
        self.models = Models(plan, seen)


def make_agent(plan, seen):
    ag = A.Agent.__new__(A.Agent)
    ag.model, ag.types, ag.max_time_s = A.DEFAULT_MODEL, types, 180
    ag.system_prompt, ag.date_note, ag.session_email = "x", "", None
    ag._client = Client(plan, seen)
    return ag


def hanging_server_timeout():
    """A real genai client against a local server that never answers: the call must end at the limit."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    threading.Thread(target=lambda: [srv.accept() for _ in range(5)], daemon=True).start()
    c = genai.Client(api_key="x", http_options=types.HttpOptions(
        base_url=f"http://127.0.0.1:{srv.getsockname()[1]}", retry_options=types.HttpRetryOptions(attempts=1)))
    t0 = time.time()
    try:
        c.models.generate_content(model="m", contents="hi",
                                  config=types.GenerateContentConfig(http_options=types.HttpOptions(timeout=1500)))
    except Exception as err:   # noqa: BLE001
        return err, time.time() - t0
    return None, time.time() - t0


def main():
    fails = 0

    def check(ok, name):
        nonlocal fails
        fails += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")

    A.time.sleep = lambda s: None
    err, secs = hanging_server_timeout()
    check(err is not None and A._is_transient(err) and secs < 10,
          f"a hanging API ends at the limit and counts as transient ({type(err).__name__}, {secs:.1f} s)")

    seen, ok = [], Resp()
    r = make_agent([err, ok], seen)._generate([], "en")[1]
    check(r is ok and len(seen) == 2 and seen[0] == A.CALL_TIMEOUT_MS,
          f"every call carries the limit ({A.CALL_TIMEOUT_MS} ms); a timed-out call is sent again")

    seen = []
    plan = [APIError(503, {"error": {"message": "overloaded", "status": "UNAVAILABLE"}}), err, ok]
    check(make_agent(plan, seen)._generate([], "en")[1] is ok and len(seen) == 3,
          "503, then a time-out, then an answer")

    try:
        make_agent([ValueError("bad request")], [])._generate([], "en")
        check(False, "a non-transient error is raised, not retried")
    except ValueError:
        check(True, "a non-transient error is raised, not retried")

    try:
        make_agent([err] * 11, [])._generate([], "en")
        check(False, "gives up after 6 attempts")
    except RuntimeError:
        check(True, "gives up after 6 attempts on both models (the turn then sends the hand-off answer)")

    A._EXHAUSTED.clear()
    MODELS_USED.clear()
    ag = make_agent([err, ok], [])
    m, r, _ = ag._generate([], "en")
    check(r is ok and MODELS_USED == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"] and m == "gemini-3.5-flash-lite"
          and ag.model == "gemini-3.1-flash-lite",
          f"after a time-out the retry goes to the other model first, for this call only ({MODELS_USED})")
    MODELS_USED.clear()
    bad = APIError(400, {"error": {"message": "invalid thought signature", "status": "INVALID_ARGUMENT"}})
    r = make_agent([err, bad, ok], [])._generate([], "en")[1]
    check(r is ok and MODELS_USED == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
          f"if the other model refuses the history (400), the retry goes on with ours ({MODELS_USED})")

    print("ALL PASSED" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

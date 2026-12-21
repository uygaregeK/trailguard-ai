"""Smoke test of the two ways the demo is shown, with real calls (a few model calls). Owner: Arda.

1. MCP, started exactly as Claude Desktop starts it: the venv's python with the absolute path of src/mcp_server.py,
   from another working directory (/). Lists the tools and prompts, calls search_policies, then ask_trailguard
   (one real turn of the agent, signed in as selin.kaya@example.com).
2. The browser demo (demo_w4_live_ui.py): starts it on a spare port, signs in, asks one question over its HTTP API.

    python eval/smoke_hosts.py            # writes reports/smoke_hosts.json; exit code 0 only if every check passes
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT_DIR), str(ROOT_DIR / "src")]
OUT = ROOT_DIR / "reports" / "smoke_hosts.json"
PORT = 8767


async def mcp_like_claude_desktop() -> dict:
    import mcp.client.session as mcp_session
    from mcp.client.stdio import StdioServerParameters, stdio_client
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT_DIR / "src" / "mcp_server.py")],
                                   cwd="/", env={**os.environ})
    res = {"command": f"{sys.executable} {ROOT_DIR / 'src' / 'mcp_server.py'} (cwd /)"}
    t0 = time.perf_counter()
    async with stdio_client(params) as (r, w):
        async with mcp_session.ClientSession(r, w) as c:
            await c.initialize()
            tools = await c.list_tools()
            res["tools"] = [t.name for t in tools.tools]
            try:
                prompts = await c.list_prompts()
                res["prompts"] = [p.name for p in prompts.prompts]
            except Exception as exc:
                res["prompts_error"] = str(exc)[:200]
            sp = await c.call_tool("search_policies", {"query": "return window days"})
            res["search_policies_ok"] = not sp.is_error and "POL-001" in json.dumps(sp.structured_content or {})
            t1 = time.perf_counter()
            await c.call_tool("sign_in_start", {"email": "selin.kaya@example.com"})   # W7: one-time code sign-in
            sys.path.insert(0, str(ROOT_DIR / "src"))
            import auth
            code = (auth.latest_mail("selin.kaya@example.com") or {}).get("code", "")
            vr = await c.call_tool("sign_in_verify", {"email": "selin.kaya@example.com", "code": code})
            res["sign_in_ok"] = not vr.is_error
            at = await c.call_tool("ask_trailguard", {"message": "Where is my order ORD-2026-8841?",
                                                      "conversation_id": "smoke",
                                                      "session_token": (vr.structured_content or {}).get("session_token", "")})
            sc = at.structured_content or {}
            res["ask_trailguard"] = {"is_error": at.is_error, "answer": (sc.get("answer") or "")[:400],
                                     "tools_called": [t["name"] for t in sc.get("tools_called", [])],
                                     "self_check": sc.get("self_check"), "latency_s": round(time.perf_counter() - t1, 1)}
    res["ok"] = ("ask_trailguard" in res.get("tools", []) and len(res.get("tools", [])) == 11 and res["search_policies_ok"] and res.get("sign_in_ok")
                 and not res["ask_trailguard"]["is_error"] and "lookup_order" in res["ask_trailguard"]["tools_called"]
                 and "8841" in res["ask_trailguard"]["answer"])
    res["wall_s"] = round(time.perf_counter() - t0, 1)
    return res


def post(path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def browser_demo() -> dict:
    res = {"command": f"python demo_w4_live_ui.py --no-browser --port {PORT}"}
    proc = subprocess.Popen([sys.executable, str(ROOT_DIR / "demo_w4_live_ui.py"), "--no-browser", "--port", str(PORT)],
                            cwd=ROOT_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(180):   # the index and models load first
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/meta", timeout=2) as r:
                    res["meta_ok"] = r.status == 200
                    break
            except Exception:
                time.sleep(1)
        step1 = post("/api/login", {"email": "selin.kaya@example.com"})   # W7: e-mailed one-time code
        sys.path.insert(0, str(ROOT_DIR / "src"))
        import auth
        code = (auth.latest_mail("selin.kaya@example.com") or {}).get("code", "")
        login = post("/api/login", {"email": "selin.kaya@example.com", "code": code}) if step1.get("code_sent") else step1
        res["login_ok"] = bool(login.get("ok"))
        t0 = time.perf_counter()
        chat = post("/api/chat", {"query": "Where is my order ORD-2026-8841?", "session_id": login.get("session_id"),
                                  "backup": False})
        answer = chat.get("answer") or chat.get("reply") or json.dumps(chat)[:400]
        res["chat"] = {"answer": str(answer)[:400], "latency_s": round(time.perf_counter() - t0, 1),
                       "keys": sorted(chat.keys())[:20]}
        res["ok"] = bool(res.get("meta_ok") and res["login_ok"] and "8841" in str(answer))
    except Exception as exc:
        res["error"] = str(exc)[:300]
        res["ok"] = False
    finally:
        proc.terminate()
    return res


def main() -> int:
    out = {"time": time.strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        out["mcp_like_claude_desktop"] = asyncio.run(mcp_like_claude_desktop())
    except Exception as exc:
        out["mcp_like_claude_desktop"] = {"ok": False, "error": str(exc)[:300]}
    out["browser_demo"] = browser_demo()
    out["ok"] = all(v.get("ok") for k, v in out.items() if isinstance(v, dict))
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k in ("mcp_like_claude_desktop", "browser_demo"):
        print(f"{k}: {'OK' if out[k].get('ok') else 'FAIL'}")
    print(json.dumps(out, ensure_ascii=False, indent=2)[:3000])
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

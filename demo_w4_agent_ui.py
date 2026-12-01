#!/usr/bin/env python3
"""TrailRun TR — TrailGuard AI agent demo (Week 4 live demo).

A chat page backed by the Week 4 agent (src/agent.py): the agent looks up orders,
shipments and stock in the sandbox store (src/db.py) and searches the policy documents.
Next to each answer the page shows the tools the agent called and only the documents the
answer cites. "New conversation" starts a fresh sandbox copy, so a demo return created in
one run does not leak into the next.

Run from the repository root:
    python demo_w4_agent_ui.py            # http://127.0.0.1:8040
    python demo_w4_agent_ui.py --port 8050
"""

import argparse
import json
import re
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
for p in (str(ROOT_DIR), str(ROOT_DIR / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.agent import Agent  # noqa: E402
from db import StoreDB  # noqa: E402  (Dilara)

CITATION = re.compile(r"\[((?:POL|SHP|WAR|PRD|SOP|CAT)-[\w-]+)(?:\s*(§\s*\d+))?\]")
AGENT_FACTORY = Agent          # tests replace this with a scripted agent
SESSIONS = {}
LOCK = threading.Lock()


def short(value, limit=160):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + " …"


def handle_chat(payload):
    session = payload.get("session") or str(uuid.uuid4())
    message = str(payload.get("message", "")).strip()[:2000]
    with LOCK:
        agent = SESSIONS.get(session)
        if agent is None:
            agent = SESSIONS[session] = AGENT_FACTORY(StoreDB())
    if not message:
        return {"session": session, "answer": "", "tools": [], "sources": []}
    out = agent.send(message)
    tools, passages = [], {}
    for s in out["steps"]:
        if s["type"] != "tool":
            continue
        tools.append({"name": s["name"], "args": short(s["args"], 120), "result": short(s["result"])})
        if s["name"] == "search_policies" and isinstance(s["result"], list):
            for p in s["result"]:
                passages.setdefault(p["doc_id"], p)
    cited = list(dict.fromkeys(m.group(1) for m in CITATION.finditer(out["answer"])))
    sources = [{"doc_id": d, "title": passages.get(d, {}).get("title", ""),
                "text": passages.get(d, {}).get("text", "")[:600]} for d in cited]
    tokens = sum(s.get("input_tokens", 0) for s in out["steps"] if s["type"] == "llm")
    return {"session": session, "answer": out["answer"], "tools": tools, "sources": sources,
            "model_calls": sum(1 for s in out["steps"] if s["type"] == "llm"), "input_tokens": tokens}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>TrailRun TR — Support</title>
<style>
:root{--bg:#f6f5f1;--card:#fff;--ink:#1d1d1b;--muted:#6b6a65;--line:#e4e2da;--accent:#2e6b3f;--soft:#e6f0e8}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;justify-content:space-between;align-items:center;padding:14px 22px;border-bottom:1px solid var(--line);background:var(--card)}
header b{font-size:17px}header span{color:var(--muted);font-size:13px}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:var(--card);border-radius:8px;padding:7px 12px}
main{max-width:860px;margin:0 auto;padding:18px 16px 120px}
.msg{margin:14px 0}.me{text-align:right}.bubble{display:inline-block;max-width:80%;padding:10px 14px;border-radius:12px;text-align:left;white-space:pre-wrap}
.me .bubble{background:var(--accent);color:#fff}.bot .bubble{background:var(--card);border:1px solid var(--line)}
details{margin:6px 0 0;font-size:13px;color:var(--muted)}summary{cursor:pointer}
.tool{font-family:ui-monospace,Menlo,monospace;font-size:12px;background:#faf9f6;border:1px solid var(--line);border-radius:6px;padding:6px 8px;margin:4px 0;word-break:break-all}
.src{border-left:3px solid var(--accent);background:var(--soft);padding:6px 10px;margin:4px 0;border-radius:4px;color:var(--ink)}
form{position:fixed;bottom:0;left:0;right:0;background:var(--card);border-top:1px solid var(--line);padding:12px}
form div{max-width:860px;margin:0 auto;display:flex;gap:8px}input{flex:1;font:inherit;padding:10px 12px;border:1px solid var(--line);border-radius:8px}
.typing{color:var(--muted);font-style:italic}
</style></head><body>
<header><div><b>TrailRun TR</b> <span>Support · sandbox, today 2026-11-13</span></div><button onclick="reset()">New conversation</button></header>
<main id="log"></main>
<form onsubmit="send(event)"><div><input id="q" autocomplete="off" placeholder="Ask about an order, a return, stock or a policy…"><button>Send</button></div></form>
<script>
let session = null;
const log = document.getElementById('log');
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function add(cls, html){const d=document.createElement('div');d.className='msg '+cls;d.innerHTML=html;log.appendChild(d);window.scrollTo(0,document.body.scrollHeight);return d}
function reset(){session=null;log.innerHTML=''}
async function send(e){
  e.preventDefault();const q=document.getElementById('q');const text=q.value.trim();if(!text)return;q.value='';
  add('me','<div class="bubble">'+esc(text)+'</div>');const wait=add('bot','<div class="bubble typing">…</div>');
  try{
    const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session,message:text})});
    const data=await r.json(); if(data.error) throw new Error(data.error); session=data.session;
    let extra='';
    if(data.tools.length) extra+='<details><summary>'+data.tools.length+' tool call(s) · '+data.model_calls+' model call(s)</summary>'+data.tools.map(t=>'<div class="tool">'+esc(t.name)+'('+esc(t.args)+')<br>→ '+esc(t.result)+'</div>').join('')+'</details>';
    if(data.sources.length) extra+='<details><summary>Sources: '+data.sources.map(s=>esc(s.doc_id)).join(', ')+'</summary>'+data.sources.map(s=>'<div class="src"><b>'+esc(s.doc_id)+'</b> '+esc(s.title)+'<br>'+esc(s.text)+'</div>').join('')+'</details>';
    wait.innerHTML='<div class="bubble">'+esc(data.answer)+'</div>'+extra;
  }catch(err){wait.innerHTML='<div class="bubble">Sorry, something went wrong: '+esc(err.message)+'</div>'}
}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, kind):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/chat":
            return self._send(404, "not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            result = handle_chat(payload)
            self._send(200, json.dumps(result, ensure_ascii=False), "application/json")
        except Exception as err:  # shown in the chat, the server keeps running
            self._send(200, json.dumps({"error": f"{type(err).__name__}: {err}"}), "application/json")

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="TrailGuard Week 4 agent demo")
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    print(f"TrailGuard agent demo on {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

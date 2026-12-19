"""Offline test of src/selfcheck.py inside src/agent.py: a scripted stand-in model and retriever, no API calls.
    python3 eval/test_selfcheck.py
Owner: Arda."""
import os, sys, json, types as pytypes
ROOT = str(__import__("pathlib").Path(__file__).resolve().parent.parent)
sys.path[:0] = [ROOT, ROOT + "/src"]
os.environ["TRAILGUARD_SELFCHECK_SOURCE"] = "test"
import selfcheck
selfcheck.LOG_FILE = __import__("pathlib").Path(__import__("tempfile").gettempdir()) / "selfcheck_test_log.jsonl"
if selfcheck.LOG_FILE.exists(): selfcheck.LOG_FILE.unlink()
from google.genai import types as T
import agent as A
from src.db import StoreDB

class R:
    def __init__(self, text=None, calls=None):
        self.text = text or ""
        parts = []
        if calls:
            parts = [T.Part(function_call=T.FunctionCall(name=n, args=a)) for n, a in calls]
        elif text:
            parts = [T.Part(text=text)]
        self.function_calls = [T.FunctionCall(name=n, args=a) for n, a in (calls or [])] or None
        self.candidates = [pytypes.SimpleNamespace(content=T.Content(role="model", parts=parts), finish_reason="STOP")]
        self.usage_metadata = pytypes.SimpleNamespace(prompt_token_count=100, candidates_token_count=20, thoughts_token_count=0)

class StubRetriever:
    def search(self, query, k=5, allowed_access=None):
        return [{"doc_id": "POL-001", "sections": ["§1"], "title": "Returns", "text": "Unworn items can be returned within 30 calendar days of delivery.", "chunk_id": "POL-001#1"}]

class FakeModels:
    def __init__(self, agent_script, verifier_script):
        self.a, self.v, self.seen = list(agent_script), list(verifier_script), []
    def generate_content(self, model, contents, config):
        if getattr(config, "response_mime_type", None) == "application/json":
            return R(text=json.dumps(self.v.pop(0) if self.v else {"problems": []}))
        self.seen.append([c.role for c in contents])
        return self.a.pop(0)

def run(name, agent_script, verifier_script, msg):
    fm = FakeModels(agent_script, verifier_script)
    client = pytypes.SimpleNamespace(models=fm)
    ag = A.Agent(StoreDB(), client=client, model="gemini-3.1-flash-lite", session_email="selin.kaya@example.com", retriever=StubRetriever())
    out = ag.send(msg)
    sc = [s for s in out["steps"] if s["type"] == "selfcheck"][0]
    roles = [c.role for c in ag.turns[-1]]
    print(f"--- {name}\n  final: {out['answer'][:110]}\n  problems: {[p['type'] for p in sc['problems']]} repaired={sc['repaired']} remaining={[p['type'] for p in sc['remaining']]}\n  history roles: {roles}  llm steps: {sum(1 for s in out['steps'] if s['type']=='llm')}")
    return out, ag

run("promise", [R("Good news: your refund has been issued to your card."), R("A staff member reviews the return first; the refund follows inspection.")], [{"problems": []}],
    "Has my refund for ORD-2026-8842 been done?")
run("no_citation", [R(calls=[("search_policies", {"query": "return window"})]), R("You can return unworn items within 30 days of delivery."),
                    R("You can return unworn items within 30 days of delivery [POL-001 §1].")], [{"problems": []}], "How long do I have to return shoes?")
run("verifier_unsupported", [R("We price-match any shop in Turkey."), R("I can't confirm a price-match policy; I can pass your question to a colleague.")],
    [{"problems": [{"type": "unsupported", "quote": "We price-match any shop in Turkey.", "why": "No document says so."}]}], "Do you price-match?")
run("repair_fails_promise", [R("Your return is approved and the refund was processed."), R(""), R(""), R("")], [{"problems": []}], "Approve my return now")
o, ag = run("clean", [R("Hello! How can I help you today?")], [{"problems": []}], "Hi")
print("--- second turn after a repair keeps a valid history")
fm = FakeModels([R("You can return unworn items within 30 days of delivery."), R("Within 30 days of delivery [POL-001 §1]."), R("Sure, anything else?")], [{"problems": []},{"problems": []}])
ag2 = A.Agent(StoreDB(), client=pytypes.SimpleNamespace(models=fm), model="gemini-3.1-flash-lite")
ag2.seen_docs.add("POL-001")
a1 = ag2.send("How long to return?"); a2 = ag2.send("Thanks")
print("  turn1:", a1["answer"], "| turn2:", a2["answer"], "| roles per call:", fm.seen)
log = [json.loads(l) for l in open(selfcheck.LOG_FILE)]
print("log rows:", len(log), [ (r["repaired"], [p["type"] for p in r["problems"]]) for r in log])

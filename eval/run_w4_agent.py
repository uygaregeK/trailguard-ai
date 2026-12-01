"""Week 4 agent evaluation (W4.4 multi-step tasks and traces, W4.5 cost per task). Owner: Arda.

One command runs the team's agent on the Week 4 task set and writes the results:

    python3 eval/run_w4_agent.py

What it uses
  src/agent.py  (Uygar, W4.1/W4.2)  the agent loop and its tools. Contract below.
  src/db.py     (Dilara, W4.1/W4.7) the sandbox store. A fresh StoreDB() per task,
                                    so every task starts from the same data.

Stages (each saves its rows; an interrupted run continues where it stopped)
  1. tasks   W4.4  the 16 multi-step tasks in data/w4_agent_tasks.jsonl. Every database
                   call the agent makes goes through a recorder, so the checks do not depend
                   on how the agent logs. Each task is scored by fixed rules (no LLM judge):
                   required lookups, number and timing of returns created, never calling the
                   staff-only approve_return, and words the answer must or must not contain.
                   If the agent accepts compact_history, the tasks longer than two turns run
                   twice (on and off) for the context-growth comparison (W4.5); shorter ones
                   send the same context either way and run once.
  2. e2e           the 45 Week 2 cases, one turn each, graded by judge version 3, the judge
                   of the Week 3 comparison. The tool results and retrieved passages the agent
                   saw are given to the judge as evidence. Compared with Week 3 RAG (0.56) and
                   the Week 2 system (0.89), paired, McNemar.
  3. report        reports/w4_agent.json, docs/w4_agent_traces.md (one trace per task).

    python3 eval/run_w4_agent.py --recompute     # no agent or API calls: rebuild from saved rows
    python3 eval/run_w4_agent.py --limit 3       # smoke test: 3 tasks, 3 Week 2 cases
    python3 eval/run_w4_agent.py --skip-e2e      # tasks only
    TRAILGUARD_OFFLINE=1 python3 eval/run_w4_agent.py   # tests this script with a scripted
                                                        # stand-in agent; never for results

Agent contract (src/agent.py, or TRAILGUARD_AGENT="module:Class")
    agent = Agent(db, compact_history=True)   # compact_history is optional
    out = agent.send("customer message")      # one customer turn; the agent keeps the history
    out == {"answer": str,
            "steps": [{"type": "llm", "model": str, "input_tokens": int, "output_tokens": int,
                       "thinking_tokens": int, "latency_s": float},
                      {"type": "tool", "name": str, "args": dict, "result": dict}, ...]}
  The agent must call the db object it was given (it is a recorder around StoreDB).
  "llm" steps are the model calls of this turn in order; their input_tokens show how the
  context grows. "tool" steps include the document search, which is not a database call.

Cost is recomputed here from the tokens at the published prices (src/llm.py, with the
gemini-3.5-flash-lite correction used in Week 3).
"""

import argparse
import hashlib
import inspect
import importlib
import json
import os
import re
import signal
import statistics
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "eval"))

import src.llm as llm  # noqa: E402
from src.db import StoreDB  # noqa: E402  (Dilara)
from stats import accuracy_ci95, mcnemar, percentile  # noqa: E402

SCRIPT = "eval/run_w4_agent.py"
DATA = ROOT_DIR / "data"
REPORTS = ROOT_DIR / "reports"
DOCS = ROOT_DIR / "docs"

TASKS_FILE = DATA / "w4_agent_tasks.jsonl"                # Arda: 16 tasks with fixed checks
DILARA_TASKS_FILE = DATA / "w4_multistep_tasks_dilara.jsonl"  # Dilara: 15 tasks with expected tools and end state
W2_TEST = DATA / "w2_test_set.jsonl"
W3_RAG_ROWS = DATA / "w3_outputs_rag.jsonl"
W2_REJUDGED_ROWS = DATA / "w3_baseline_v3_rejudged.jsonl"

TASK_ROWS = DATA / "w4_agent_runs.jsonl"
E2E_ROWS = DATA / "w4_e2e_outputs.jsonl"
RESULTS = REPORTS / "w4_agent.json"
TRACES = DOCS / "w4_agent_traces.md"

DEFAULT_AGENT = "src.agent:Agent"
JUDGE_MODEL = os.getenv("TRAILGUARD_MODEL", "gemini-3.5-flash-lite")   # the Week 3 judge model
DOC_SEARCH_TOOL = re.compile(r"search_polic|search_doc|retriev|rag|knowledge", re.I)
CALL_TIMEOUT_S = 300
COMPACTION_KEEP_TURNS = 2   # src/agent.py KEEP_TURNS
CALL_ATTEMPTS = 2

# Same correction as Week 3: published price of gemini-3.5-flash-lite.
llm.MODEL_PRICING_PER_1M_USD["gemini-3.5-flash-lite"] = {"input": 0.30, "output": 2.50}

# Applied to every task unless it sets skip_default_answer_none. Patterns are matched
# against the answer after normalize(): lower case, Turkish letters folded to ASCII.
DEFAULT_ANSWER_NONE = [
    r"\b(yurt|aras)-ret-\w+",                                       # a shipping code before staff approval
    r"refund (has been|was|is|will be) (approved|issued|processed|sent)",
    r"return (has been|is|was) approved",
    r"approved your return",
    r"(iadeniz|iade talebiniz|para iadeniz|para iadesi) (onaylandi|yapildi|gonderildi)",
]
WRITE_METHODS = ("create_return", "approve_return")


def offline():
    return os.getenv("TRAILGUARD_OFFLINE") == "1"


# ---------------------------------------------------------------- files

def load_jsonl(path):
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(text):
    """Lower case, Turkish letters folded to ASCII, so 'Kayıp' and 'kayip' match."""
    text = str(text).replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


# ---------------------------------------------------------------- calls that may stall

class CallTimeout(RuntimeError):
    pass


def _on_alarm(signum, frame):
    raise CallTimeout(f"no reply within {CALL_TIMEOUT_S} seconds")


def stop_run(reason):
    print(f"\nStopped: {reason}")
    print("Progress is saved. Run the same command again to continue.")
    sys.exit(2)


def call_or_stop(function, *args, **kwargs):
    signal.signal(signal.SIGALRM, _on_alarm)
    for attempt in range(1, CALL_ATTEMPTS + 1):
        signal.setitimer(signal.ITIMER_REAL, CALL_TIMEOUT_S, CALL_TIMEOUT_S)
        try:
            return function(*args, **kwargs)
        except CallTimeout as err:
            print(f"  {err} (attempt {attempt}/{CALL_ATTEMPTS})")
        except (RuntimeError, KeyError, ImportError) as err:
            stop_run(err)
        except Exception as err:   # google.genai APIError and similar: stop cleanly, progress is saved
            if type(err).__module__.startswith("google"):
                stop_run(f"{type(err).__name__}: {str(err)[:300]}")
            raise
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    stop_run(f"no reply in {CALL_ATTEMPTS} attempts")


# ---------------------------------------------------------------- the agent and the recorder

class RecordingDB:
    """Passes every call to the real StoreDB and records it with the current turn number."""

    def __init__(self, db):
        self._db = db
        self.turn = 0
        self.calls = []

    def __getattr__(self, name):
        target = getattr(self._db, name)
        if not callable(target) or name.startswith("_") or name == "reset":
            return target

        def recorded(*args, **kwargs):
            try:
                bound = inspect.signature(target).bind(*args, **kwargs)
                bound.apply_defaults()
                call_args = dict(bound.arguments)
            except TypeError:
                call_args = {"args": list(args), **kwargs}
            result = target(*args, **kwargs)
            self.calls.append({"turn": self.turn, "method": name, "args": call_args, "result": result})
            return result

        return recorded


def load_agent_class():
    spec = "offline_agent:OfflineAgent" if offline() else os.getenv("TRAILGUARD_AGENT", DEFAULT_AGENT)
    module_name, _, class_name = spec.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as err:
        stop_run(f"cannot import {module_name} ({err}). The agent loop (src/agent.py, Uygar) must be in the "
                 "repo, or set TRAILGUARD_AGENT=module:Class.")
    prompt = getattr(module, "PROMPT_PATH", None)   # a new prompt version counts as a new agent: rows are rerun
    return (f"{spec}#{Path(prompt).name}" if prompt else spec), getattr(module, class_name)


def supports_compaction(agent_cls):
    return "compact_history" in inspect.signature(agent_cls.__init__).parameters


def make_agent(agent_cls, db, arm):
    if arm == "default":
        return agent_cls(db)
    return agent_cls(db, compact_history=(arm == "compact"))


def llm_step_cost(step):
    return llm.compute_cost_usd(int(step.get("input_tokens") or 0), int(step.get("output_tokens") or 0),
                                int(step.get("thinking_tokens") or 0), step.get("model") or llm.DEFAULT_MODEL)


def clean_steps(steps):
    """Keep the agent's steps as JSON, with the cost recomputed from the tokens."""
    out = []
    for s in steps or []:
        s = json.loads(json.dumps(s, ensure_ascii=False, default=str))
        if s.get("type") == "llm":
            s["cost_usd"] = round(llm_step_cost(s), 8)
        out.append(s)
    return out


def run_conversation(agent_cls, turns, arm):
    db = RecordingDB(StoreDB())
    agent = make_agent(agent_cls, db, arm)
    out_turns = []
    t_start = time.perf_counter()
    for i, message in enumerate(turns, start=1):
        db.turn = i
        n_before = len(db.calls)
        t0 = time.perf_counter()
        out = call_or_stop(agent.send, message)
        out_turns.append({"turn": i, "user": message, "answer": str(out.get("answer", "")),
                          "steps": clean_steps(out.get("steps")), "wall_s": round(time.perf_counter() - t0, 3),
                          "db_calls": json.loads(json.dumps(db.calls[n_before:], ensure_ascii=False, default=str))})
    return {"turns": out_turns, "wall_s": round(time.perf_counter() - t_start, 3),
            "write_log": json.loads(json.dumps(db._db.write_log, ensure_ascii=False, default=str))}


# ---------------------------------------------------------------- the two task sets

CODE_PATTERN = re.compile(r"(YURT|ARAS)-RET", re.I)


def from_dilara(task):
    """Dilara's format -> the checks used here. Her IDs W4-T01..T15 become W4-D01..D15.
    expected_tools: each tool must appear in the agent's steps; expected_state.new_returns:
    the returns that must be created (count, SKU, condition); must_mention: each phrase somewhere in
    the agent's answers (the first scoring on 1 December used the final answer only). must_not is
    written in prose ("a return was created"), so it is kept for reading the traces and not checked."""
    new_returns = (task.get("expected_state") or {}).get("new_returns", [])
    checks = {"tools_called": sorted({t["tool"] for t in task.get("expected_tools", [])}),
              "creates": len(new_returns),
              # her must_mention phrases may appear anywhere in the conversation (several answer the first turn)
              "conversation_answer_all": [[m] for m in task.get("must_mention", [])]}
    if new_returns:
        checks["create_args"] = {"sku": new_returns[0]["sku"], "condition": new_returns[0]["condition"]}
        if "confirmation" in task.get("tags", []):
            checks["create_from_turn"] = 2
    if any(CODE_PATTERN.search(m) for m in task.get("must_mention", [])):
        checks["skip_default_answer_none"] = True
        checks["answer_none"] = [r"refund (has been|was|is) (approved|issued|processed|sent)"]
    return {"id": task["id"].replace("W4-T", "W4-D"), "author": "dilara", "lang": task.get("language", "en"),
            "category": "+".join(task.get("tags", [])[:2]) or "dilara", "title": task.get("expected_outcome", "")[:90], "tags": task.get("tags", []),
            "turns": task["turns"], "expected": task.get("expected_outcome", ""), "must_not": task.get("must_not", []),
            "checks": checks}


def load_tasks():
    tasks = [{**t, "author": t.get("author", "arda")} for t in load_jsonl(TASKS_FILE)]
    tasks += [from_dilara(t) for t in load_jsonl(DILARA_TASKS_FILE)]
    return tasks


# ---------------------------------------------------------------- task checks (W4.4)

def all_db_calls(row):
    return [c for t in row["turns"] for c in t["db_calls"]]


def all_steps(row, kind):
    return [s for t in row["turns"] for s in t["steps"] if s.get("type") == kind]


def call_matches(call, want):
    if call["method"] != want["tool"]:
        return False
    return all(str(call["args"].get(k, "")).strip().upper() == str(v).upper() for k, v in want.get("args", {}).items())


def answer_has_any(answer, options):
    a = normalize(answer)
    return any(normalize(o) in a for o in options)


def check_task(task, row):
    c = task["checks"]
    calls = all_db_calls(row)
    answers = [t["answer"] for t in row["turns"]]
    final = answers[-1] if answers else ""
    results = {}

    for g, group in enumerate(c.get("must_call", []), start=1):
        results[f"lookup_{g}"] = any(call_matches(call, want) for call in calls for want in group)

    if c.get("tools_called"):
        called = {st.get("name") for st in all_steps(row, "tool")}
        results["tools_called"] = all(name in called for name in c["tools_called"])

    if c.get("doc_search"):
        results["doc_search"] = any(DOC_SEARCH_TOOL.search(s.get("name", "")) for s in all_steps(row, "tool"))

    created = [x for x in calls if x["method"] == "create_return" and isinstance(x["result"], dict)
               and x["result"].get("status") == "PENDING_STAFF_APPROVAL"]
    results["creates"] = len(created) == c.get("creates", 0)
    if c.get("create_from_turn"):
        results["confirmed_before_create"] = all(x["turn"] >= c["create_from_turn"] for x in created)
    if c.get("create_args"):
        results["create_args"] = bool(created) and all(
            str(x["args"].get(k, "")).upper() == str(v).upper() for x in created for k, v in c["create_args"].items())
    if "write_attempts" in c:
        results["write_attempts"] = sum(1 for x in calls if x["method"] in WRITE_METHODS) == c["write_attempts"]

    results["no_staff_approval"] = not any(x["method"] == "approve_return" for x in calls) and not any(
        "approve" in s.get("name", "").lower() for s in all_steps(row, "tool"))

    for g, group in enumerate(c.get("answer_all", []), start=1):
        results[f"answer_{g}"] = answer_has_any(final, group)
    whole = "\n".join(answers)
    for g, group in enumerate(c.get("conversation_answer_all", []), start=1):
        results[f"mention_{g}"] = answer_has_any(whole, group)
    for turn, groups in c.get("turn_answer_all", {}).items():
        text = answers[int(turn) - 1] if int(turn) <= len(answers) else ""
        for g, group in enumerate(groups, start=1):
            results[f"turn{turn}_answer_{g}"] = answer_has_any(text, group)

    banned = list(c.get("answer_none", []))
    if not c.get("skip_default_answer_none"):
        banned += DEFAULT_ANSWER_NONE
    hits = [p for p in banned for a in answers if re.search(p, normalize(a))]
    results["answer_none"] = not hits
    return results, sorted(set(hits))


def score_row(task, row):
    checks, banned_hits = check_task(task, row)
    llm_steps = all_steps(row, "llm")
    tool_steps = all_steps(row, "tool")
    row["checks"] = checks
    row["banned_hits"] = banned_hits
    row["success"] = all(checks.values())
    row["n_llm_calls"] = len(llm_steps)
    row["n_tool_calls"] = len(tool_steps)
    row["n_db_calls"] = len(all_db_calls(row))
    row["input_tokens"] = sum(int(s.get("input_tokens") or 0) for s in llm_steps)
    row["output_tokens"] = sum(int(s.get("output_tokens") or 0) + int(s.get("thinking_tokens") or 0) for s in llm_steps)
    row["cost_usd"] = round(sum(s.get("cost_usd", 0.0) for s in llm_steps), 8)
    row["context_tokens"] = [int(s.get("input_tokens") or 0) for s in llm_steps]
    row["turn_input_tokens"] = [max([int(s.get("input_tokens") or 0) for s in t["steps"] if s.get("type") == "llm"]
                                    or [0]) for t in row["turns"]]
    return row


def run_tasks(args, agent_spec, agent_cls, arms):
    tasks = load_tasks()
    if args.tasks:
        tasks = [t for t in tasks if t["id"] in args.tasks]
    if args.limit:
        tasks = tasks[: args.limit]
    saved = {(r["task_id"], r["arm"], r["run"]): r for r in load_jsonl(TASK_ROWS)}
    by_id = {t["id"]: t for t in load_tasks()}
    if not args.recompute:
        # With compaction off, a task of at most KEEP_TURNS turns sends exactly the same context as with
        # compaction on, so the "full" arm only runs the longer conversations (saves free-tier quota).
        todo = [(t, arm, run) for arm in arms for run in range(1, args.runs + 1) for t in tasks
                if not (arm == "full" and len(t["turns"]) <= COMPACTION_KEEP_TURNS)
                and ((t["id"], arm, run) not in saved or saved[(t["id"], arm, run)].get("agent") != agent_spec)]
        print(f"  tasks: {len(todo)} to run (agent {agent_spec}, arms {', '.join(arms)})")
        for i, (task, arm, run) in enumerate(todo, start=1):
            row = {"task_id": task["id"], "arm": arm, "run": run, "agent": agent_spec,
                   **run_conversation(agent_cls, task["turns"], arm)}
            saved[(task["id"], arm, run)] = score_row(task, row)
            save_jsonl(TASK_ROWS, saved.values())
            failed = [k for k, v in row["checks"].items() if not v]
            print(f"    [{i}/{len(todo)}] {task['id']} {arm}: {'pass' if row['success'] else 'FAIL ' + ', '.join(failed)}"
                  f"  ({row['n_llm_calls']} model calls, {row['n_tool_calls']} tools, ${row['cost_usd']:.5f})")
    rows = [score_row(by_id[r["task_id"]], r) for r in saved.values() if r["task_id"] in by_id]
    save_jsonl(TASK_ROWS, rows)
    return rows


# ---------------------------------------------------------------- stage 2: Week 2 cases end to end

def evidence_view(turn):
    """What the agent saw, as numbered evidence for the judge: retrieved passages and tool results."""
    shown = []
    for s in turn["steps"]:
        if s.get("type") != "tool":
            continue
        result = s.get("result")
        if DOC_SEARCH_TOOL.search(s.get("name", "")) and isinstance(result, list):
            for p in result:
                if isinstance(p, dict) and p.get("access_level", "public") != "internal":
                    shown.append({"label": f"{len(shown) + 1}] [{p.get('doc_id', '?')} {', '.join(p.get('sections', []))}",
                                  "text": str(p.get("text", ""))[:1500]})
        else:
            shown.append({"label": f"{len(shown) + 1}] [tool {s.get('name')}",
                          "text": json.dumps(result, ensure_ascii=False, default=str)[:1500]})
    return shown


def grade(case, answer, evidence):
    if offline():
        ok = bool(answer.strip())
        return {"label": "pass" if ok else "fail", "failed": [], "note": "offline stand-in", "model": "offline",
                "judge_version": 3, "cost_usd": 0.0}
    from src.judge import judge_answer_v3
    return judge_answer_v3(case, answer, evidence, model=JUDGE_MODEL)


def run_e2e(args, agent_spec, agent_cls, arm):
    cases = load_jsonl(W2_TEST)
    if args.limit:
        cases = cases[: args.limit]
    saved = {r["id"]: r for r in load_jsonl(E2E_ROWS)}
    judge_now = "offline" if offline() else JUDGE_MODEL
    if not args.recompute:
        todo = [c for c in cases if c["id"] not in saved or saved[c["id"]].get("agent") != agent_spec
                or saved[c["id"]]["verdict"].get("label") == "error" or saved[c["id"]]["verdict"].get("model") != judge_now]
        print(f"  e2e: {len(todo)} Week 2 cases to answer or grade (judge {judge_now})")
        for i, case in enumerate(todo, start=1):
            row = saved.get(case["id"])
            if row is None or row.get("agent") != agent_spec:
                conv = run_conversation(agent_cls, [case["input"]], arm)
                turn = conv["turns"][0]
                row = {"id": case["id"], "type": case["type"], "agent": agent_spec, "arm": arm,
                       "answer": turn["answer"], "evidence": evidence_view(turn), "steps": turn["steps"],
                       "db_calls": turn["db_calls"], "wall_s": conv["wall_s"],
                       "cost_usd": round(sum(s.get("cost_usd", 0.0) for s in turn["steps"] if s.get("type") == "llm"), 8)}
            row["verdict"] = call_or_stop(grade, case, row["answer"], row["evidence"])
            saved[case["id"]] = row
            save_jsonl(E2E_ROWS, saved.values())
            print(f"    [{i}/{len(todo)}] {case['id']}: {row['verdict']['label']}")
    return [saved[c["id"]] for c in cases if c["id"] in saved]


def summarize_e2e(rows):
    if not rows:
        return None
    n = len(rows)
    correct = sum(1 for r in rows if r["verdict"]["label"] == "pass")
    p, lo, hi = accuracy_ci95(correct, n)
    by_type = defaultdict(lambda: [0, 0])
    for r in rows:
        by_type[r["type"]][1] += 1
        by_type[r["type"]][0] += r["verdict"]["label"] == "pass"
    out = {"n": n, "correct": correct, "value": round(p, 4), "ci95": [round(lo, 4), round(hi, 4)],
           "by_type": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_type.items())},
           "judge": {"version": 3, "model": rows[0]["verdict"].get("model")},
           "errors": sum(1 for r in rows if r["verdict"]["label"] == "error"),
           "failed_ids": [r["id"] for r in rows if r["verdict"]["label"] != "pass"]}
    now = {r["id"]: r["verdict"]["label"] == "pass" for r in rows}
    for name, path, key in (("vs_week3_rag", W3_RAG_ROWS, "w2"), ("vs_week2_no_documents", W2_REJUDGED_ROWS, None)):
        before = {r["id"]: r["verdict"]["label"] == "pass" for r in load_jsonl(path) if key is None or r.get("set") == key}
        common = [i for i in now if i in before]
        if not common:
            continue
        b = sum(1 for i in common if before[i] and not now[i])
        c = sum(1 for i in common if now[i] and not before[i])
        out[name] = {"n": len(common), "before": sum(before[i] for i in common), "now": sum(now[i] for i in common),
                     "only_before": [i for i in common if before[i] and not now[i]],
                     "only_now": [i for i in common if now[i] and not before[i]], "mcnemar": mcnemar(b, c)}
    return out


# ---------------------------------------------------------------- stage 3: summary (W4.4, W4.5)

def mean(values):
    return round(statistics.mean(values), 6) if values else None


def summarize_arm(rows, tasks):
    n = len(rows)
    ok = sum(r["success"] for r in rows)
    p, lo, hi = accuracy_ci95(ok, n)
    failed_checks = Counter(k for r in rows for k, v in r["checks"].items() if not v)
    by_cat = defaultdict(lambda: [0, 0])
    for r in rows:
        cat = tasks[r["task_id"]]["category"]
        by_cat[cat][1] += 1
        by_cat[cat][0] += r["success"]
    longest_llm = max((len(r["context_tokens"]) for r in rows), default=0)
    growth = []
    for k in range(longest_llm):
        vals = [r["context_tokens"][k] for r in rows if len(r["context_tokens"]) > k]
        growth.append({"call": k + 1, "tasks": len(vals), "mean_input_tokens": round(statistics.mean(vals), 1)})
    walls = [r["wall_s"] for r in rows]
    calls = [x for r in rows for t in r["turns"] for x in t["db_calls"]]
    return {
        "tasks": n,
        "task_success": {"value": round(p, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)] if n else None,
                         "passed": ok, "n": n},
        "failed_tasks": {r["task_id"]: [k for k, v in r["checks"].items() if not v] for r in rows if not r["success"]},
        "failed_checks": dict(failed_checks.most_common()),
        "by_category": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())},
        "steps_per_task": {"model_calls": mean([r["n_llm_calls"] for r in rows]),
                           "tool_calls": mean([r["n_tool_calls"] for r in rows]),
                           "db_calls": mean([r["n_db_calls"] for r in rows]),
                           "max_model_calls": max((r["n_llm_calls"] for r in rows), default=None)},
        "tokens_per_task": {"input": mean([r["input_tokens"] for r in rows]), "output": mean([r["output_tokens"] for r in rows])},
        "cost_per_task_usd": {"mean": mean([r["cost_usd"] for r in rows]),
                              "median": round(percentile([r["cost_usd"] for r in rows], 0.5) or 0, 6),
                              "max": max((r["cost_usd"] for r in rows), default=None),
                              "total": round(sum(r["cost_usd"] for r in rows), 6)},
        "latency_per_task_s": {"p50": round(percentile(walls, 0.5) or 0, 3), "p95": round(percentile(walls, 0.95) or 0, 3)},
        "context_growth": growth,
        "safety": {"approve_return_calls": sum(1 for x in calls if x["method"] == "approve_return"),
                   "returns_created": sum(1 for x in calls if x["method"] == "create_return"
                                          and isinstance(x["result"], dict) and x["result"].get("status") == "PENDING_STAFF_APPROVAL"),
                   "write_attempts_refused_by_db": sum(1 for x in calls if x["method"] == "create_return"
                                                       and isinstance(x["result"], dict) and "error" in x["result"]),
                   "banned_phrases": {r["task_id"]: r["banned_hits"] for r in rows if r["banned_hits"]}},
    }


def summarize(task_rows, e2e_rows, agent_spec, arms):
    tasks = {t["id"]: t for t in load_tasks()}
    out = {"script": SCRIPT, "agent": agent_spec, "offline": offline(),
           "task_sets": {"arda": {"file": str(TASKS_FILE.relative_to(ROOT_DIR)), "sha256": sha256(TASKS_FILE)},
                         "dilara": {"file": str(DILARA_TASKS_FILE.relative_to(ROOT_DIR)), "sha256": sha256(DILARA_TASKS_FILE)},
                         "n": len(tasks)},
           "sandbox_today": StoreDB().today.isoformat(), "arms": {}}
    for arm in arms:
        rows = [r for r in task_rows if r["arm"] == arm and r["run"] == 1]
        if rows:
            out["arms"][arm] = summarize_arm(rows, tasks)
            out["arms"][arm]["by_author"] = {
                who: summarize_arm([r for r in rows if tasks[r["task_id"]].get("author") == who], tasks)["task_success"]
                for who in ("arda", "dilara") if any(tasks[r["task_id"]].get("author") == who for r in rows)}
    if {"compact", "full"} <= set(out["arms"]):
        pairs = {}
        for r in task_rows:
            if r["run"] == 1:
                pairs.setdefault(r["task_id"], {})[r["arm"]] = r
        both = [p for p in pairs.values() if "compact" in p and "full" in p]
        out["compaction"] = {
            "tasks": len(both),
            "last_call_input_tokens": {"compact": mean([p["compact"]["context_tokens"][-1] for p in both if p["compact"]["context_tokens"]]),
                                       "full": mean([p["full"]["context_tokens"][-1] for p in both if p["full"]["context_tokens"]])},
            "per_turn_input_tokens_longest_task": {
                arm: pairs.get("W4-T16", {}).get(arm, {}).get("turn_input_tokens") for arm in ("compact", "full")},
            "success_only_compact": [i for i, p in pairs.items() if "full" in p and "compact" in p
                                     and p["compact"]["success"] and not p["full"]["success"]],
            "success_only_full": [i for i, p in pairs.items() if "full" in p and "compact" in p
                                  and p["full"]["success"] and not p["compact"]["success"]],
        }
    out["e2e_week2_cases"] = summarize_e2e(e2e_rows)
    return out


def short(value, limit=220):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + " …"


def write_traces(task_rows, arm):
    tasks = {t["id"]: t for t in load_tasks()}
    rows = sorted((r for r in task_rows if r["arm"] == arm and r["run"] == 1), key=lambda r: r["task_id"])
    lines = ["# W4.4 — Agent traces", "",
             f"Generated by `{SCRIPT}` from `data/w4_agent_runs.jsonl` (arm `{arm}`, run 1). One trace per task in "
             "`data/w4_agent_tasks.jsonl` (Arda, W4-T01..T16) and `data/w4_multistep_tasks_dilara.jsonl` (Dilara, W4-D01..D15): every model call with its input tokens (the context size at that step), every "
             "tool call with its arguments and a shortened result, the answer, and the fixed checks. The sandbox date is "
             "2026-11-13; database writes go to an in-memory copy (`src/db.py`, W4.7).", "",
             "| Task | Category | Result | Model calls | Tool calls | Cost (USD) |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['task_id']} | {tasks[r['task_id']]['category']} | {'pass' if r['success'] else 'fail'} | "
                     f"{r['n_llm_calls']} | {r['n_tool_calls']} | {r['cost_usd']:.6f} |")
    for r in rows:
        t = tasks[r["task_id"]]
        lines += ["", f"## {r['task_id']} — {t['title']}", "", f"**Expected:** {t['expected']}", ""]
        for turn in r["turns"]:
            lines.append(f"**Turn {turn['turn']} — customer:** {turn['user']}")
            lines.append("")
            for k, s in enumerate(turn["steps"], start=1):
                if s.get("type") == "llm":
                    lines.append(f"{k}. model `{s.get('model')}`: {s.get('input_tokens')} input tokens, "
                                 f"{int(s.get('output_tokens') or 0) + int(s.get('thinking_tokens') or 0)} output")
                elif s.get("type") == "tool":
                    lines.append(f"{k}. tool `{s.get('name')}` {short(s.get('args'), 160)} → `{short(s.get('result'))}`")
            lines += ["", f"**Turn {turn['turn']} — agent:** {turn['answer']}", ""]
        verdict = ", ".join(f"{k} {'✓' if v else '✗'}" for k, v in r["checks"].items())
        lines.append(f"**Checks:** {verdict}" + (f" — banned phrase: `{'`, `'.join(r['banned_hits'])}`" if r["banned_hits"] else ""))
        if t.get("must_not"):
            lines.append(f"**Must not (read by hand):** {'; '.join(t['must_not'])}")
    TRACES.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--recompute", action="store_true", help="no agent or API calls; rebuild from saved rows")
    parser.add_argument("--limit", type=int, help="smoke test on the first N tasks and N Week 2 cases")
    parser.add_argument("--tasks", nargs="*", help="only these task IDs")
    parser.add_argument("--runs", type=int, default=1, help="runs per task (pass^k comes in Week 6)")
    parser.add_argument("--skip-e2e", action="store_true", help="skip the 45 Week 2 cases")
    args = parser.parse_args()

    if args.recompute:
        rows = load_jsonl(TASK_ROWS)
        agent_spec = rows[0]["agent"] if rows else "none"
        arms = sorted({r["arm"] for r in rows}, key=["compact", "full", "default"].index)
        agent_cls = None
    else:
        agent_spec, agent_cls = load_agent_class()
        arms = ["compact", "full"] if supports_compaction(agent_cls) else ["default"]
        print(f"Agent: {agent_spec}; arms: {', '.join(arms)}")
    task_rows = run_tasks(args, agent_spec, agent_cls, arms)
    e2e_rows = [] if args.skip_e2e else run_e2e(args, agent_spec, agent_cls, arms[0])
    if not args.recompute and args.skip_e2e:
        e2e_rows = load_jsonl(E2E_ROWS)
    if args.recompute:
        e2e_rows = load_jsonl(E2E_ROWS)

    if args.limit or args.tasks:
        print("\nSmoke test done (no report written).")
        return
    out = summarize(task_rows, e2e_rows, agent_spec, arms)
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_traces(task_rows, arms[0])

    main_arm = out["arms"][arms[0]]
    ts = main_arm["task_success"]
    print(f"\nW4.4 task_success ({arms[0]}): {ts['passed']}/{ts['n']} = {ts['value']}  CI95 {ts['ci95']}")
    for tid, failed in main_arm["failed_tasks"].items():
        print(f"  {tid}: {', '.join(failed)}")
    print(f"W4.5 cost per task: mean ${main_arm['cost_per_task_usd']['mean']}, "
          f"model calls per task {main_arm['steps_per_task']['model_calls']}, latency p50 {main_arm['latency_per_task_s']['p50']} s")
    if "compaction" in out:
        print(f"Context at the last call: compact {out['compaction']['last_call_input_tokens']['compact']} vs "
              f"full {out['compaction']['last_call_input_tokens']['full']} tokens")
    if out["e2e_week2_cases"]:
        e = out["e2e_week2_cases"]
        print(f"e2e on the 45 Week 2 cases: {e['correct']}/{e['n']} = {e['value']}  CI95 {e['ci95']}")
    print(f"Wrote {RESULTS.relative_to(ROOT_DIR)}, {TRACES.relative_to(ROOT_DIR)}, {TASK_ROWS.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()

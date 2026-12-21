"""Week 6 (W6.1, W6.5): Single-command CLI runner for hidden tests and batch task evaluation.

Owner: Uygar Ege Kocakır (Agent and tools lead).

Reads tasks from a JSONL or JSON file, resets the sandbox StoreDB before every task/run
(W6.1), runs the bounded TrailGuard agent (`src/agent.py`, prompt v3, E5 + dedupe retriever,
8 tools with SOP-004 ownership checks and W5.4 preview/confirmation gates), and writes one
JSON result record per line to the output JSONL file.

Usage (Handbook Section 8 / W6.5):
    python -m app.run --input tasks.jsonl --output results.jsonl
    python -m app.run --input data/w4_agent_tasks.jsonl --output results.jsonl --runs 1
    python -m app.run --self-test
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR), str(ROOT_DIR / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from src.agent import Agent  # noqa: E402
from src.db import StoreDB  # noqa: E402
from src.llm import compute_cost_usd  # noqa: E402


def load_tasks(path: Path) -> list[dict[str, Any]]:
    """Load tasks from a .jsonl file or a .json file (list or {'tasks': [...]})."""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    if path.suffix.lower() == ".json":
        obj = json.loads(raw)
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict) and isinstance(obj.get("tasks"), list):
            return obj["tasks"]
        raise ValueError(f"Unsupported JSON task structure in {path}")
    tasks: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            tasks.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {lineno} of {path}: {exc}") from exc
    return tasks


def extract_turns(task: dict[str, Any]) -> list[str]:
    """Normalize single-turn and multi-turn task formats into a list of user strings."""
    if isinstance(task.get("turns"), list) and task["turns"]:
        out: list[str] = []
        for item in task["turns"]:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(str(item.get("user") or item.get("content") or item.get("text") or ""))
        return [t for t in out if t.strip()]
    if isinstance(task.get("messages"), list) and task["messages"]:
        out = []
        for m in task["messages"]:
            if isinstance(m, str):
                out.append(m)
            elif isinstance(m, dict) and m.get("role", "user") == "user":
                out.append(str(m.get("content") or m.get("text") or ""))
        return [t for t in out if t.strip()]
    for key in ("input", "query", "question", "prompt", "user", "message", "text"):
        val = task.get(key)
        if isinstance(val, str) and val.strip():
            return [val.strip()]
    raise ValueError(f"Task {task.get('id') or task.get('task_id') or '?'} has no turns/input text.")


def run_one_task(
    task: dict[str, Any],
    idx: int,
    *,
    db: StoreDB,
    run_number: int = 1,
    model: str | None = None,
    compact_history: bool = True,
) -> dict[str, Any]:
    """Reset the sandbox DB and run one task end-to-end, returning a JSON-serializable record."""
    task_id = str(task.get("id") or task.get("task_id") or f"T-{idx:03d}")
    user_turns = extract_turns(task)

    # W6.1: guarantee clean sandbox state before every task/run
    db.reset()
    seed_rma_ids = set(db.returns.keys())

    # W7: a task may name the customer as signed in ("signed_in_email"), as the demo and MCP sign-in do
    signed_in = {"session_email": task["signed_in_email"]} if task.get("signed_in_email") else {}
    agent = Agent(
        db,
        compact_history=compact_history,
        model=model,
        **signed_in,
    )

    t0 = time.perf_counter()
    turn_records: list[dict[str, Any]] = []
    tools_used: list[str] = []
    n_llm = 0
    n_tools = 0
    in_tok = 0
    out_tok = 0
    think_tok = 0
    cost_usd = 0.0
    error_msg: str | None = None

    try:
        for t_idx, msg in enumerate(user_turns, start=1):
            t_turn0 = time.perf_counter()
            res = agent.send(msg)
            turn_wall = round(time.perf_counter() - t_turn0, 3)

            turn_tools: list[str] = []
            for step in res.get("steps", []):
                if step.get("type") == "llm":
                    n_llm += 1
                    s_in = int(step.get("input_tokens", 0) or 0)
                    s_out = int(step.get("output_tokens", 0) or 0)
                    s_think = int(step.get("thinking_tokens", 0) or 0)
                    in_tok += s_in
                    out_tok += s_out
                    think_tok += s_think
                    s_cost = compute_cost_usd(
                        input_tokens=s_in,
                        output_tokens=s_out,
                        thinking_tokens=s_think,
                        model_name=step.get("model") or agent.model,
                    )
                    step["cost_usd"] = round(s_cost, 8)
                    cost_usd += s_cost
                elif step.get("type") == "tool":
                    n_tools += 1
                    tname = str(step.get("name", ""))
                    turn_tools.append(tname)
                    tools_used.append(tname)

            turn_records.append({
                "turn": t_idx,
                "user": msg,
                "answer": res.get("answer", ""),
                "tools_called": turn_tools,
                "latency_s": turn_wall,
                "steps": res.get("steps", []),
            })
    except Exception as exc:  # pragma: no cover - defensive batch isolation
        error_msg = f"{type(exc).__name__}: {exc}"

    total_wall = round(time.perf_counter() - t0, 3)
    created_returns = [
        r for rma_id, r in db.returns.items() if rma_id not in seed_rma_ids
    ]
    final_answer = turn_records[-1]["answer"] if turn_records else ""

    return {
        "id": task_id,
        "task_id": task_id,
        "run": run_number,
        "model": agent.model,
        "turns": turn_records,
        "final_answer": final_answer,
        "tools_used": tools_used,
        "write_log": list(db.write_log),
        "created_returns": created_returns,
        "n_llm_calls": n_llm,
        "n_tool_calls": n_tools,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "thinking_tokens": think_tok,
        "cost_usd": round(cost_usd, 8),
        "latency_s": total_wall,
        "error": error_msg,
    }


def _self_test() -> bool:
    """Zero-LLM deterministic check of task loading, turn normalization, and W6.1 sandbox reset."""
    import tempfile

    sample_tasks = [
        {"id": "ST-1", "input": "What is your return window?"},
        {"id": "ST-2", "turns": ["Hello", "Check order ORD-2026-8841"]},
        {"task_id": "ST-3", "messages": [{"role": "user", "content": "Is Speedgoat 5 in stock?"}]},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        in_path = Path(tmp) / "tasks.jsonl"
        in_path.write_text("\n".join(json.dumps(t) for t in sample_tasks) + "\n", encoding="utf-8")
        loaded = load_tasks(in_path)
        assert len(loaded) == 3, f"Expected 3 tasks, got {len(loaded)}"
        assert extract_turns(loaded[0]) == ["What is your return window?"]
        assert extract_turns(loaded[1]) == ["Hello", "Check order ORD-2026-8841"]
        assert extract_turns(loaded[2]) == ["Is Speedgoat 5 in stock?"]

    # Verify W6.1 StoreDB reset completely clears writes between tasks
    db = StoreDB()
    seed_count = len(db.returns)
    created = db.create_return(
        "ORD-2026-8842", "SKU-SAL-ADV12-M", "test", "UNWORN_INDOORS", customer_confirmed=True
    )
    assert "rma_id" in created and len(db.returns) == seed_count + 1
    db.reset()
    assert len(db.returns) == seed_count and db.write_log == []
    print("W6.5 app.run --self-test PASSED (task loader + turn normalization + W6.1 sandbox reset).")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="TrailGuard AI W6.5 CLI runner: read tasks from a file and write results to a file."
    )
    parser.add_argument("--input", type=Path, help="Path to input tasks file (.jsonl or .json).")
    parser.add_argument("--output", type=Path, help="Path to output results file (.jsonl).")
    parser.add_argument("--runs", type=int, default=1, help="Number of runs per task (default: 1).")
    parser.add_argument("--model", default=None, help="Optional Gemini model override.")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of tasks to run.")
    parser.add_argument("--no-compact", action="store_true", help="Disable conversation history compaction.")
    parser.add_argument("--self-test", action="store_true", help="Run zero-cost self-test and exit.")
    args = parser.parse_args(argv)

    if args.self_test:
        return 0 if _self_test() else 1

    if not args.input or not args.output:
        parser.error("--input and --output are required (unless --self-test is passed).")

    tasks = load_tasks(args.input)
    if args.limit is not None:
        tasks = tasks[: args.limit]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    db = StoreDB()

    total_runs = len(tasks) * max(1, args.runs)
    done = 0
    total_cost = 0.0
    t_batch0 = time.perf_counter()

    with args.output.open("w", encoding="utf-8") as fout:
        for idx, task in enumerate(tasks, start=1):
            for run_num in range(1, max(1, args.runs) + 1):
                rec = run_one_task(
                    task,
                    idx,
                    db=db,
                    run_number=run_num,
                    model=args.model,
                    compact_history=not args.no_compact,
                )
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fout.flush()
                done += 1
                total_cost += rec["cost_usd"]
                status = "ERR" if rec["error"] else "OK"
                print(
                    f"[{done}/{total_runs}] {rec['id']} (run {run_num}) {status} "
                    f"tools={len(rec['tools_used'])} cost=${rec['cost_usd']:.5f} wall={rec['latency_s']}s",
                    flush=True,
                )

    elapsed = round(time.perf_counter() - t_batch0, 2)
    print(f"Done: {done} runs written to {args.output} in {elapsed}s (total cost ${total_cost:.5f}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

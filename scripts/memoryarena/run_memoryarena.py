#!/usr/bin/env python3
"""Official ZexueHe/MemoryArena `formal_reasoning_math` (ALL 40/40 papers, 354 chained
subtasks, up to 16 interdependent steps) on canonical `openai/gpt-5-mini` (matching official
MemoryArena `configs/formal_reasoning_configs/math_*.json`!).

Paired 4-arm head-to-head:
  1. `sj_v042_stateful_v2`     — SpacejarStatefulMemorySystem (shipped v0.4.2 sjctl + qwen3-embedding:0.6b
                                 + LaTeX symbol index + predecessor anchor + chronological budget)
  2. `memoryarena_bm25`        — Official MemoryArena BM25Okapi baseline (top_k=3)
  3. `memoryarena_dense_rag`   — Official MemoryArena cosine Dense RAG (identical qwen3-embedding:0.6b, top_k=3)
  4. `memoryarena_long_context`— Official MemoryArena LongContext ceiling (full prior history)

Uses verbatim ZexueHe/MemoryArena `build_prompt`, `build_memory_entry` (`judge_result_in_memory=False`),
`MathEnvironment.judge`, and exact `formal_reasoning_env/eval.py` metrics (`overall_average_passrate`,
`avg_progress_score`, `passrate_at_k`, `cummulative_passrate_at_k`, `average_memory_length_tokens`,
`max_memory_length_tokens`, exact paired McNemar p, and exact OpenRouter USD cost).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "longmemeval"))
import run_longmemeval as rlo  # noqa: E402

ARMS = (
    "sj_v042_stateful_v2",
    "memoryarena_bm25",
    "memoryarena_dense_rag",
    "memoryarena_long_context",
)

AGENT_SYSTEM = (
    "You are a mathematical reasoning assistant.\n"
    "Your task is to solve the math problem described in PROBLEM using the definitions and setup in BACKGROUND if there is any.\n"
    "You can also use memory context if useful and provided.\n"
    "Provide clear, rigorous step-by-step reasoning, verify consistency with prior steps, and state the final answer clearly."
)


def http_post(base_url: str, path: str, payload: Dict[str, Any], timeout: int = 90) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}{path}", data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_prompt(task: str, background: str) -> str:
    if "### BACKGROUND" in task or "### PROBLEM" in task:
        return task
    bg = background if background else "No information provided."
    return f"\n            ### BACKGROUND:\n            {bg}\n            ### PROBLEM:\n            {task}"


def build_memory_entry(task: str, answer: str) -> str:
    return f"## Task: {task}\n## solution: {answer}\n"


def judge_answer(
    api_key: str,
    cost_guard: rlo.CostGuard,
    judge_model: str,
    query: str,
    action: str,
    ground_truth: str,
) -> Tuple[bool, str, float]:
    judge_prompt = (
        "\n            You are a math expert.\n"
        "            Determine if these two expressions are mathematically equivalent answer for the given question:\n"
        f"            Question: {query}\n"
        f"            Expression 1: {action}\n"
        f"            Expression 2: {ground_truth}\n\n"
        '            Respond only with "yes" or "no". '
    )
    res = rlo.call_openrouter(
        api_key=api_key,
        cost_guard=cost_guard,
        model=judge_model,
        messages=[
            {"role": "system", "content": "You are a helpful assistant that judges the equivalence of two mathematical expressions."},
            {"role": "user", "content": judge_prompt},
        ],
        max_tokens=16 if "gpt-4o" in judge_model else 256,
        temperature=0.0 if "gpt-4o" in judge_model else None,
        reasoning_effort="low" if "gpt-5" in judge_model else None,
    )
    raw = res["text"].strip().lower()
    ok = ("yes" in raw and not raw.startswith("no"))
    return ok, res["text"].strip(), res["cost_usd"]


def exact_mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return round(min(1.0, sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n) * 2.0), 6)


def run_paper(
    api_key: str,
    cost_guard: rlo.CostGuard,
    base_url: str,
    arm: str,
    paper: Dict[str, Any],
    paper_idx: int,
    agent_model: str,
    agent_reasoning: str,
    judge_model: str,
) -> Dict[str, Any]:
    paper_name = paper["paper_name"]
    questions = paper["questions"]
    answers = paper["answers"]
    backgrounds = paper["backgrounds"]
    user_id = f"{arm}__m{paper_idx:02d}__{int(time.time() * 1000)}"

    http_post(base_url, "/memory/initialize", {"user_id": user_id, "memory_system_name": arm})
    http_post(base_url, "/memory/add", {"user_id": user_id, "memory_system_name": arm, "chunk": "Initial result: Empty\n"})

    logs: List[Dict[str, Any]] = []
    tot_cost = 0.0
    try:
        for sub_idx, (subtask, gt, bg) in enumerate(zip(questions, answers, backgrounds)):
            t0 = time.perf_counter()
            query = build_prompt(task=subtask, background=bg)
            wrap_resp = http_post(
                base_url,
                "/memory/wrap_user_prompt",
                {"user_id": user_id, "memory_system_name": arm, "question": query},
            )
            wrapped_prompt = wrap_resp["prompt"]
            mem_ctx = wrap_resp["memory_context"]
            mem_tokens = int(wrap_resp["memory_tokens"])

            agent_res = rlo.call_openrouter(
                api_key=api_key,
                cost_guard=cost_guard,
                model=agent_model,
                messages=[
                    {"role": "system", "content": AGENT_SYSTEM},
                    {"role": "user", "content": wrapped_prompt},
                ],
                max_tokens=8192,
                reasoning_effort=agent_reasoning if agent_reasoning != "none" else None,
            )
            final_answer = agent_res["text"]
            tot_cost += agent_res["cost_usd"]

            is_correct, judge_raw, j_cost = judge_answer(api_key, cost_guard, judge_model, subtask, final_answer, gt)
            tot_cost += j_cost

            mem_entry = build_memory_entry(subtask, final_answer)
            http_post(base_url, "/memory/add", {"user_id": user_id, "memory_system_name": arm, "chunk": mem_entry})

            logs.append({
                "query_id": sub_idx,
                "query": subtask,
                "memory_tokens": mem_tokens,
                "response": final_answer,
                "ground_truth": gt,
                "is_correct": bool(is_correct),
                "judge_raw": judge_raw,
                "time_sec": round(time.perf_counter() - t0, 3),
                "prompt_tokens": agent_res["prompt_tokens"],
                "completion_tokens": agent_res["completion_tokens"],
                "reasoning_tokens": agent_res["reasoning_tokens"],
                "cost_usd": round(agent_res["cost_usd"] + j_cost, 6),
            })
    finally:
        close_resp = http_post(base_url, "/memory/close", {"user_id": user_id, "memory_system_name": arm})
        mem_stats = close_resp.get("stats", {})

    correct_count = sum(1 for l in logs if l["is_correct"])
    length = len(logs)
    return {
        "arm": arm,
        "paper_id": paper["id"],
        "paper_name": paper_name,
        "num_subtasks": length,
        "correct_subtasks": correct_count,
        "progress_score": round(correct_count / length, 4) if length else 0.0,
        "is_paper_correct": bool(logs[-1]["is_correct"]) if logs else False,
        "avg_memory_tokens": round(sum(l["memory_tokens"] for l in logs) / length, 2) if length else 0.0,
        "max_memory_tokens": max((l["memory_tokens"] for l in logs), default=0),
        "total_time_sec": round(sum(l["time_sec"] for l in logs), 2),
        "paper_cost_usd": round(tot_cost, 5),
        "memory_stats": mem_stats,
        "logs": logs,
    }


def summarize(all_records: Dict[str, Dict[str, Dict[str, Any]]], papers: List[Dict[str, Any]], tag: str, agent_model: str, judge_model: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "tag": tag,
        "benchmark": f"ZexueHe/memoryarena (formal_reasoning_math, split=test, {len(papers)} papers, {sum(len(p['questions']) for p in papers)} subtasks)",
        "release": "v0.4.2",
        "commit": "270729da54d2c2a1da30f01a261fef2917d7dddd",
        "agent_model": agent_model,
        "judge_model": judge_model,
        "arms": {},
        "paired_vs_sj_v042_stateful_v2": {},
    }
    for arm in ARMS:
        recs = [all_records[arm][p["paper_name"]] for p in papers if p["paper_name"] in all_records.get(arm, {})]
        if not recs:
            continue
        n_papers = len(recs)
        paper_pass = [1 if r["is_paper_correct"] else 0 for r in recs]
        prog_scores = [r["progress_score"] for r in recs]
        avg_mem = [r["avg_memory_tokens"] for r in recs]
        max_mem = [r["max_memory_tokens"] for r in recs]
        tot_time = [r["total_time_sec"] for r in recs]
        tot_cost = sum(r.get("paper_cost_usd", 0.0) for r in recs)
        all_sub_ok = sum(r["correct_subtasks"] for r in recs)
        all_sub_tot = sum(r["num_subtasks"] for r in recs)

        # Also specifically report deep-chain accuracy (subtask depth k >= 5 where top_k=3 baselines struggle!)
        deep_ok = sum(1 for r in recs for i, lg in enumerate(r["logs"]) if i >= 4 and lg["is_correct"])
        deep_tot = sum(1 for r in recs for i, _ in enumerate(r["logs"]) if i >= 4)

        max_k = max(r["num_subtasks"] for r in recs)
        pk_ok = [0] * max_k
        pk_cnt = [0] * max_k
        for r in recs:
            for i, lg in enumerate(r["logs"]):
                pk_cnt[i] += 1
                if lg["is_correct"]:
                    pk_ok[i] += 1

        sj_tel = None
        if arm == "sj_v042_stateful_v2":
            hyb = sum(r["memory_stats"].get("hybrid_recalls", 0) for r in recs)
            fb = sum(r["memory_stats"].get("lexical_fallback_recalls", 0) for r in recs)
            syms = sum(r["memory_stats"].get("symbol_hits", 0) for r in recs)
            bg_adds = sum(r["memory_stats"].get("background_adds", 0) for r in recs)
            rec_ms = [r["memory_stats"].get("mean_recall_ms", 0.0) for r in recs if r["memory_stats"].get("recalls", 0) > 0]
            rem_ms = [r["memory_stats"].get("mean_remember_ms", 0.0) for r in recs if r["memory_stats"].get("adds", 0) > 0]
            sj_tel = {
                "hybrid_recalls": hyb,
                "lexical_fallback_recalls": fb,
                "symbol_hits": syms,
                "background_adds": bg_adds,
                "mean_remember_ms": round(sum(rem_ms) / len(rem_ms), 2) if rem_ms else 0.0,
                "mean_recall_ms": round(sum(rec_ms) / len(rec_ms), 2) if rec_ms else 0.0,
            }

        out["arms"][arm] = {
            "papers_evaluated": n_papers,
            "total_subtasks": all_sub_tot,
            "subtask_correct": all_sub_ok,
            "micro_subtask_accuracy_pct": round(100.0 * all_sub_ok / all_sub_tot, 2),
            "micro_wilson_ci95_pct": rlo.wilson_ci(all_sub_ok, all_sub_tot),
            "deep_chain_k5plus_pct": round(100.0 * deep_ok / deep_tot, 2) if deep_tot else 0.0,
            "deep_chain_k5plus_hits": f"{deep_ok}/{deep_tot}",
            "overall_average_passrate": round(sum(paper_pass) / n_papers, 4),
            "overall_average_passrate_pct": round(100.0 * sum(paper_pass) / n_papers, 2),
            "papers_correct": sum(paper_pass),
            "avg_progress_score": round(sum(prog_scores) / n_papers, 4),
            "avg_progress_score_pct": round(100.0 * sum(prog_scores) / n_papers, 2),
            "average_memory_length_tokens": round(sum(avg_mem) / n_papers, 2),
            "max_memory_length_tokens": int(max(max_mem)),
            "average_task_time_sec": round(sum(tot_time) / n_papers, 2),
            "total_cost_usd": round(tot_cost, 4),
            "passrate_at_k": [round(pk_ok[i] / pk_cnt[i], 4) for i in range(max_k)],
            "sj_telemetry": sj_tel,
        }

    if "sj_v042_stateful_v2" in all_records:
        for other in ARMS:
            if other == "sj_v042_stateful_v2" or other not in all_records:
                continue
            sb = sc = pb = pc = db = dc = 0
            for p in papers:
                pn = p["paper_name"]
                if pn not in all_records["sj_v042_stateful_v2"] or pn not in all_records[other]:
                    continue
                r1, r2 = all_records["sj_v042_stateful_v2"][pn], all_records[other][pn]
                if r1["is_paper_correct"] and not r2["is_paper_correct"]: pb += 1
                elif not r1["is_paper_correct"] and r2["is_paper_correct"]: pc += 1
                for i, (l1, l2) in enumerate(zip(r1["logs"], r2["logs"])):
                    if l1["is_correct"] and not l2["is_correct"]:
                        sb += 1
                        if i >= 4: db += 1
                    elif not l1["is_correct"] and l2["is_correct"]:
                        sc += 1
                        if i >= 4: dc += 1
            out["paired_vs_sj_v042_stateful_v2"][other] = {
                "subtasks_sj_only_b": sb, "subtasks_other_only_c": sc, "subtask_mcnemar_p": exact_mcnemar(sb, sc),
                "deep_k5plus_sj_only_b": db, "deep_k5plus_other_only_c": dc, "deep_k5plus_mcnemar_p": exact_mcnemar(db, dc),
                "papers_sj_only_b": pb, "papers_other_only_c": pc, "paper_mcnemar_p": exact_mcnemar(pb, pc),
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--tag", default="memoryarena_math40_v2")
    ap.add_argument("--server-url", default="http://127.0.0.1:18421")
    ap.add_argument("--env-file", default="", help="Optional path to .env file if OPENROUTER_API_KEY is not in env")
    ap.add_argument("--agent-model", default="openai/gpt-5-mini")
    ap.add_argument("--agent-reasoning", default="low")
    ap.add_argument("--judge-model", default="openai/gpt-4o-2024-08-06")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-cost-usd", type=float, default=6.0)
    ap.add_argument("--arms", nargs="+", default=list(ARMS))
    ap.add_argument("--limit-papers", type=int, default=0)
    args = ap.parse_args()

    api_key = rlo.load_env_key(Path(args.env_file) if args.env_file else None, "OPENROUTER_API_KEY")
    cost_guard = rlo.CostGuard(args.max_cost_usd)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    papers = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    if args.limit_papers > 0:
        papers = papers[: args.limit_papers]
    print(f"[{args.tag}] Loaded {len(papers)} papers ({sum(len(p['questions']) for p in papers)} subtasks), agent={args.agent_model}/{args.agent_reasoning}, judge={args.judge_model}", flush=True)

    jsonl_path = out_dir / f"{args.tag}_results.jsonl"
    done: Dict[str, Dict[str, Dict[str, Any]]] = {a: {} for a in ARMS}
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done.setdefault(rec["arm"], {})[rec["paper_name"]] = rec
        print(f"[{args.tag}] Resumed {sum(len(v) for v in done.values())} completed paper runs", flush=True)

    jobs: List[Tuple[str, int, Dict[str, Any]]] = [
        (arm, idx, p) for arm in args.arms for idx, p in enumerate(papers) if p["paper_name"] not in done.get(arm, {})
    ]
    print(f"[{args.tag}] Pending paper jobs: {len(jobs)} (workers={args.workers})", flush=True)

    wlock = threading.Lock()
    completed = 0
    errors: List[str] = []
    t0 = time.perf_counter()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=args.workers)
    try:
        fmap = {
            pool.submit(
                run_paper, api_key, cost_guard, args.server_url, arm, p, idx,
                args.agent_model, args.agent_reasoning, args.judge_model,
            ): (arm, idx, p["paper_name"])
            for arm, idx, p in jobs
        }
        for fut in concurrent.futures.as_completed(fmap):
            arm, idx, pn = fmap[fut]
            try:
                rec = fut.result()
            except Exception as exc:
                msg = f"ERROR {arm} p{idx:02d} {pn}: {type(exc).__name__}: {exc}"
                print(f"  [FAIL] {msg}", flush=True)
                errors.append(msg)
                # Abort queued futures immediately on CostGuard or repeated failures so we NEVER waste spend!
                if "budget" in str(exc).lower() or len(errors) >= 3:
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise RuntimeError(f"Aborting run after error: {msg}") from exc
                continue
            with wlock:
                done.setdefault(arm, {})[pn] = rec
                with jsonl_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
                completed += 1
                print(
                    f"  [{completed}/{len(jobs)} | {time.perf_counter()-t0:.0f}s | cost=${cost_guard.total_usd:.3f}] "
                    f"{arm:24s} p{idx:02d} {pn[:24]:24s} prog={rec['correct_subtasks']}/{rec['num_subtasks']} ok={rec['is_paper_correct']} mem={rec['avg_memory_tokens']}",
                    flush=True,
                )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if errors:
        print(f"[{args.tag}] Completed with {len(errors)} paper errors: {errors}", flush=True)

    summary = summarize(done, papers, args.tag, args.agent_model, args.judge_model)
    (out_dir / f"{args.tag}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n=== MEMORYARENA MATH 40-PAPER SUMMARY ({args.tag}) ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()

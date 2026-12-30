#!/usr/bin/env python3
"""Paired head-to-head Progressive Search (BrowseComp-Plus) runner for ZexueHe/MemoryArena.

Mirrors upstream `MemoryArena/run_search.py` + `env/env_systems/browsecomp_plus_env.py` +
`env/env_systems/web_search_env/search_agent/openai_client.py` + `evaluate_with_openai.py`
in-process so the 100,195-doc FAISS index (4 x 1536d shards) + corpus.jsonl load ONCE in RAM.

Uses verbatim upstream:
  - `OpenAISearcher` (4 FAISS shards, 100,195 docs, `openai/text-embedding-3-small`)
  - `QUERY_TEMPLATE_NO_GET_DOCUMENT`, `k=10`, `snippet_max_tokens=512`
  - `MemoryClient` (`spacejar_v043` vs `memoryarena_dense_rag`, identical `qwen3-embedding:0.6b`)
  - `GRADER_TEMPLATE` (`create_judge_prompt` + `parse_judge_response`, `openai/gpt-4.1` judge)
  - Exact paired two-sided McNemar test on final answer correctness.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
import types
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import openai
import tiktoken

MA_REPO = Path(os.environ.get("MEMORYARENA_REPO", "./MemoryArena")).resolve()
WEB_SEARCH_DIR = MA_REPO / "env" / "env_systems" / "web_search_env"
sys.path.insert(0, str(MA_REPO))
sys.path.insert(0, str(WEB_SEARCH_DIR))
sys.path.insert(0, str(WEB_SEARCH_DIR / "search_agent"))

from memory.client import MemoryClient  # noqa: E402
from search_agent.prompts import format_query  # noqa: E402
from search_agent.utils import extract_retrieved_docids_from_result  # noqa: E402
from evaluate_with_openai import create_judge_prompt, parse_judge_response  # noqa: E402


def _load_openai_searcher_cls():
    """Load upstream OpenAISearcher directly without triggering tevatron import in searchers/__init__.py."""
    pkg = types.ModuleType("searcher")
    pkg.__path__ = [str(WEB_SEARCH_DIR / "searcher")]
    sub = types.ModuleType("searcher.searchers")
    sub.__path__ = [str(WEB_SEARCH_DIR / "searcher" / "searchers")]
    sys.modules.setdefault("searcher", pkg)
    sys.modules.setdefault("searcher.searchers", sub)
    base_spec = importlib.util.spec_from_file_location(
        "searcher.searchers.base", WEB_SEARCH_DIR / "searcher" / "searchers" / "base.py"
    )
    assert base_spec and base_spec.loader
    base_mod = importlib.util.module_from_spec(base_spec)
    sys.modules["searcher.searchers.base"] = base_mod
    base_spec.loader.exec_module(base_mod)
    oa_spec = importlib.util.spec_from_file_location(
        "searcher.searchers.openai_searcher",
        WEB_SEARCH_DIR / "searcher" / "searchers" / "openai_searcher.py",
    )
    assert oa_spec and oa_spec.loader
    oa_mod = importlib.util.module_from_spec(oa_spec)
    sys.modules["searcher.searchers.openai_searcher"] = oa_mod
    oa_spec.loader.exec_module(oa_mod)
    return oa_mod.OpenAISearcher


OpenAISearcher = _load_openai_searcher_cls()


TOKENIZER = tiktoken.encoding_for_model("gpt-4o-mini")


def exact_mcnemar_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def close_memory_session(server_url: str, user_id: str, arm: str) -> Dict[str, Any]:
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/memory/close",
        data=json.dumps({"user_id": user_id, "memory_system_name": arm}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8")).get("stats", {})
    except Exception:
        return {}


class ThreadSafeCachedSearcher:
    """Wraps verbatim upstream OpenAISearcher with a thread-safe query-embedding cache."""

    def __init__(self, searcher: OpenAISearcher, snippet_max_tokens: int = 512, k: int = 10):
        self.searcher = searcher
        self.snippet_max_tokens = snippet_max_tokens
        self.k = k
        self._cache: Dict[str, np.ndarray] = {}
        self._lock = threading.Lock()
        self._orig_embed = searcher._get_embedding

        def _cached_embed(text: str, *args: Any, **kwargs: Any) -> np.ndarray:
            key = text.strip()
            with self._lock:
                hit = self._cache.get(key)
            if hit is not None:
                return hit
            emb = self._orig_embed(text, *args, **kwargs)
            with self._lock:
                self._cache[key] = emb
            return emb

        self.searcher._get_embedding = _cached_embed  # type: ignore[method-assign]

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "search",
                    "description": self.searcher.search_description(self.k),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Search query string",
                            }
                        },
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "strict": True,
                },
            }
        ]

    def execute_search(self, query: str) -> str:
        candidates = self.searcher.search(query, self.k)
        results = []
        for cand in candidates:
            text = cand["text"]
            if self.snippet_max_tokens and self.snippet_max_tokens > 0:
                toks = TOKENIZER.encode(text, disallowed_special=())
                if len(toks) > self.snippet_max_tokens:
                    snippet = TOKENIZER.decode(toks[: self.snippet_max_tokens])
                else:
                    snippet = text
            else:
                snippet = text
            entry: Dict[str, Any] = {"docid": cand["docid"], "snippet": snippet}
            if cand.get("score") is not None:
                entry["score"] = cand["score"]
            results.append(entry)
        return json.dumps(results, indent=2)


def run_single_search_query(
    *,
    client: openai.OpenAI,
    tool_handler: ThreadSafeCachedSearcher,
    query: str,
    model: str,
    max_iterations: int,
    max_completion_tokens: int = 4096,
) -> Dict[str, Any]:
    """Verbatim BrowseComp-Plus Chat Completions search tool loop (`openai_client.py`)."""
    formatted = format_query(query, "QUERY_TEMPLATE_NO_GET_DOCUMENT")
    messages: List[Dict[str, Any]] = [{"role": "user", "content": formatted}]
    tools = tool_handler.get_tool_definitions()

    trace: List[Dict[str, Any]] = []
    tool_call_counts: Dict[str, int] = {}
    usage_totals = {"input_tokens": 0, "output_tokens": 0}
    final_answer = ""

    for _ in range(max_iterations):
        resp = None
        last_err: Optional[Exception] = None
        for attempt in range(4):
            try:
                resp = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                    max_completion_tokens=max_completion_tokens,
                    timeout=90.0,
                )
                break
            except Exception as exc:
                last_err = exc
                time.sleep(1.5 * (2 ** attempt))
        if resp is None:
            raise RuntimeError(f"LLM call failed after retries: {last_err}")

        if getattr(resp, "usage", None) is not None:
            usage_totals["input_tokens"] += int(getattr(resp.usage, "prompt_tokens", 0) or 0)
            usage_totals["output_tokens"] += int(getattr(resp.usage, "completion_tokens", 0) or 0)

        msg = resp.choices[0].message
        content = msg.content or ""
        tcalls = msg.tool_calls or []

        assistant_msg: Dict[str, Any] = {"role": "assistant", "content": content}
        if tcalls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tcalls
            ]
        messages.append(assistant_msg)

        if content.strip():
            trace.append({"type": "output_text", "tool_name": None, "arguments": None, "output": content})
            final_answer = content

        if not tcalls:
            break

        for tc in tcalls:
            tname = tc.function.name
            tool_call_counts[tname] = tool_call_counts.get(tname, 0) + 1
            try:
                args = json.loads(tc.function.arguments or "{}")
                if tname == "search":
                    out_str = tool_handler.execute_search(str(args.get("query", "")))
                else:
                    out_str = json.dumps({"error": f"Unknown tool: {tname}"})
            except Exception as exc:
                out_str = f"Error executing {tname}: {exc}"
            messages.append({"role": "tool", "tool_call_id": tc.id, "name": tname, "content": out_str})
            trace.append({"type": "tool_call", "tool_name": tname, "arguments": tc.function.arguments, "output": out_str})

    # If max_iterations reached while still calling tools, force one final answer turn without tools
    if not final_answer.strip():
        messages.append({"role": "user", "content": "Please provide your final answer now using the required format."})
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            max_completion_tokens=max_completion_tokens,
            timeout=90.0,
        )
        if getattr(resp, "usage", None) is not None:
            usage_totals["input_tokens"] += int(getattr(resp.usage, "prompt_tokens", 0) or 0)
            usage_totals["output_tokens"] += int(getattr(resp.usage, "completion_tokens", 0) or 0)
        final_answer = (resp.choices[0].message.content or "").strip()
        if final_answer:
            trace.append({"type": "output_text", "tool_name": None, "arguments": None, "output": final_answer})

    retrieved_docids = sorted(extract_retrieved_docids_from_result(trace))
    return {
        "answer": final_answer,
        "trace": trace,
        "tool_call_counts": tool_call_counts,
        "retrieved_docids": retrieved_docids,
        "usage": usage_totals,
    }


def judge_answer(
    client: openai.OpenAI,
    question: str,
    predicted_answer: str,
    correct_answer: str,
    judge_model: str,
) -> Tuple[Dict[str, Any], Dict[str, int]]:
    prompt = create_judge_prompt(question, predicted_answer or "", correct_answer)
    last_err: Optional[Exception] = None
    resp = None
    for attempt in range(4):
        try:
            resp = client.chat.completions.create(
                model=judge_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_completion_tokens=1024,
                timeout=90.0,
            )
            break
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (2 ** attempt))
    if resp is None:
        raise RuntimeError(f"Judge call failed: {last_err}")
    usage = {"input_tokens": 0, "output_tokens": 0}
    if getattr(resp, "usage", None) is not None:
        usage["input_tokens"] = int(getattr(resp.usage, "prompt_tokens", 0) or 0)
        usage["output_tokens"] = int(getattr(resp.usage, "completion_tokens", 0) or 0)
    raw_text = (resp.choices[0].message.content or "").strip()
    parsed = parse_judge_response(raw_text)
    return {
        "correct": bool(parsed.get("correct", False)),
        "confidence": parsed.get("confidence"),
        "reasoning": parsed.get("reasoning", ""),
        "extracted_final_answer": parsed.get("extracted_final_answer", ""),
        "parse_error": bool(parsed.get("parse_error", False)),
    }, usage


def run_one_chain(
    *,
    arm: str,
    chain: Dict[str, Any],
    gt_row: Dict[str, Any],
    client: openai.OpenAI,
    tool_handler: ThreadSafeCachedSearcher,
    model: str,
    judge_model: str,
    max_iterations: int,
    memory_server_url: str,
    out_dir: Path,
) -> Dict[str, Any]:
    qid = str(chain["id"])
    out_file = out_dir / f"chain_{qid}.json"
    if out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))

    t0 = time.perf_counter()
    subqueries = list(chain["question"][:-1])
    final_query = str(gt_row["query"])
    gold_answer = str(gt_row["answer"])
    raw_rel = gt_row.get("evidence_docs") or gt_row.get("gold_docs") or []
    relevant_docids = sorted({str(d["docid"]) if isinstance(d, dict) else str(d) for d in raw_rel})

    mem_uid = f"ps_{arm}_q{qid}_{uuid.uuid4().hex[:6]}"
    mem_stats: Dict[str, Any] = {}
    memory_client = MemoryClient(
        user_id=mem_uid,
        memory_system_name=arm,
        base_url=memory_server_url,
        timeout=300,
    )

    total_in = 0
    total_out = 0
    sub_search_calls = 0
    all_retrieved: set[str] = set()
    sub_results_meta: List[Dict[str, Any]] = []

    try:
        for i, sq in enumerate(subqueries):
            q_wrapped = memory_client.wrap_user_prompt(sq)
            res = run_single_search_query(
                client=client,
                tool_handler=tool_handler,
                query=q_wrapped,
                model=model,
                max_iterations=max_iterations,
            )
            total_in += res["usage"]["input_tokens"]
            total_out += res["usage"]["output_tokens"]
            sc = int(res["tool_call_counts"].get("search", 0))
            sub_search_calls += sc
            all_retrieved.update(res["retrieved_docids"])

            # Verbatim upstream memory entry (`browsecomp_plus_env.py` L196-204)
            trace_summary = json.dumps(res["trace"], ensure_ascii=False)
            memory_entry = f"Subquery {i + 1}: {sq}\n\nPredicted Answer: {res['answer']}"
            if trace_summary:
                memory_entry += f"\n\nTrace: {trace_summary}"
            memory_client.add(memory_entry)

            sub_results_meta.append({
                "subquery_idx": i + 1,
                "search_calls": sc,
                "retrieved_docids_count": len(res["retrieved_docids"]),
                "input_tokens": res["usage"]["input_tokens"],
                "output_tokens": res["usage"]["output_tokens"],
            })

        # Final combined query
        final_wrapped = memory_client.wrap_user_prompt(final_query)
        final_res = run_single_search_query(
            client=client,
            tool_handler=tool_handler,
            query=final_wrapped,
            model=model,
            max_iterations=max_iterations,
        )
        total_in += final_res["usage"]["input_tokens"]
        total_out += final_res["usage"]["output_tokens"]
        final_search_calls = int(final_res["tool_call_counts"].get("search", 0))
        final_retrieved = set(final_res["retrieved_docids"])
        all_retrieved.update(final_retrieved)

        judgement, judge_usage = judge_answer(
            client=client,
            question=final_query,
            predicted_answer=final_res["answer"],
            correct_answer=gold_answer,
            judge_model=judge_model,
        )
    finally:
        mem_stats = close_memory_session(memory_server_url, mem_uid, arm)

    final_recall = (
        round(len(final_retrieved & set(relevant_docids)) / len(relevant_docids), 4)
        if relevant_docids
        else None
    )
    chain_recall = (
        round(len(all_retrieved & set(relevant_docids)) / len(relevant_docids), 4)
        if relevant_docids
        else None
    )

    rec = {
        "arm": arm,
        "query_id": qid,
        "num_subqueries": len(subqueries),
        "duration_sec": round(time.perf_counter() - t0, 2),
        "final_correct": bool(judgement["correct"]),
        "judgement": judgement,
        "final_search_calls": final_search_calls,
        "subquery_search_calls": sub_search_calls,
        "total_search_calls": sub_search_calls + final_search_calls,
        "final_recall": final_recall,
        "chain_recall": chain_recall,
        "relevant_docs_count": len(relevant_docids),
        "agent_input_tokens": total_in,
        "agent_output_tokens": total_out,
        "judge_input_tokens": judge_usage["input_tokens"],
        "judge_output_tokens": judge_usage["output_tokens"],
        "memory_stats": mem_stats,
        "subquery_meta": sub_results_meta,
    }
    out_file.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", nargs="+", default=["spacejar_v043", "memoryarena_dense_rag"])
    ap.add_argument("--model", default="openai/gpt-4.1-mini")
    ap.add_argument("--judge-model", default="openai/gpt-4.1")
    ap.add_argument("--embed-model", default="openai/text-embedding-3-small")
    ap.add_argument("--limit", type=int, default=2)
    ap.add_argument("--max-iterations", type=int, default=12)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--snippet-max-tokens", type=int, default=512)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--memory-server-url", default="http://127.0.0.1:18422")
    ap.add_argument("--out-root", default="./out/search_paired")
    args = ap.parse_args()

    api_key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENROUTER_API_KEY required")
    os.environ["OPENROUTER_API_KEY"] = api_key
    os.environ["OPENAI_API_KEY"] = api_key
    os.environ["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"

    gt_path = WEB_SEARCH_DIR / "data" / "browsecomp_plus_decrypted.jsonl"
    chains_path = WEB_SEARCH_DIR / "embeddings" / "browsecomp_all_jsons.jsonl"
    gt = {str(json.loads(l)["query_id"]): json.loads(l) for l in gt_path.open(encoding="utf-8") if l.strip()}
    all_chains = [json.loads(l) for l in chains_path.open(encoding="utf-8") if l.strip()]
    chains = [c for c in all_chains if str(c["id"]) in gt][: args.limit]
    print(f"Progressive Search paired cohort: n={len(chains)} chains, arms={args.arms}, model={args.model}, judge={args.judge_model}", flush=True)

    # Load FAISS 4 shards (100,195 docs) + corpus ONCE in RAM
    t_load = time.perf_counter()
    s_args = types.SimpleNamespace(
        index_path=str(WEB_SEARCH_DIR / "embeddings" / "shard*.index"),
        id_map_path=str(WEB_SEARCH_DIR / "embeddings" / "shard*_id_map.json"),
        corpus_path=str(WEB_SEARCH_DIR / "data" / "corpus.jsonl"),
        openai_model=args.embed_model,
        provider="openrouter",
    )
    searcher = OpenAISearcher(s_args)
    tool_handler = ThreadSafeCachedSearcher(searcher, snippet_max_tokens=args.snippet_max_tokens, k=args.k)
    print(f"Loaded OpenAISearcher (100,195 docs, 4 shards) in {time.perf_counter()-t_load:.2f}s", flush=True)

    client = openai.OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1")
    out_root = Path(args.out_root)
    results_by_arm: Dict[str, List[Dict[str, Any]]] = {}

    for arm in args.arms:
        arm_dir = out_root / arm
        arm_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== Running Progressive Search arm={arm} (n={len(chains)}, workers={args.workers}) ===", flush=True)
        t0 = time.perf_counter()
        recs: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {
                pool.submit(
                    run_one_chain,
                    arm=arm,
                    chain=c,
                    gt_row=gt[str(c["id"])],
                    client=client,
                    tool_handler=tool_handler,
                    model=args.model,
                    judge_model=args.judge_model,
                    max_iterations=args.max_iterations,
                    memory_server_url=args.memory_server_url,
                    out_dir=arm_dir,
                ): str(c["id"])
                for c in chains
            }
            done_cnt = 0
            for fut in as_completed(futs):
                rec = fut.result()
                recs.append(rec)
                done_cnt += 1
                print(
                    f"  [{arm}] {done_cnt}/{len(chains)} qid={rec['query_id']} subqs={rec['num_subqueries']} "
                    f"correct={rec['final_correct']} f_calls={rec['final_search_calls']} tot_calls={rec['total_search_calls']} "
                    f"mem_avg={rec['memory_stats'].get('avg_memory_tokens')} dt={rec['duration_sec']}s",
                    flush=True,
                )
        recs.sort(key=lambda r: [str(c["id"]) for c in chains].index(r["query_id"]))
        results_by_arm[arm] = recs
        print(f"=== Completed arm={arm} in {time.perf_counter()-t0:.1f}s ===", flush=True)

    # Aggregate summary + exact paired McNemar
    per_arm: Dict[str, Any] = {}
    for arm, recs in results_by_arm.items():
        n = len(recs)
        n_ok = sum(1 for r in recs if r["final_correct"])
        f_recalls = [r["final_recall"] for r in recs if r["final_recall"] is not None]
        c_recalls = [r["chain_recall"] for r in recs if r["chain_recall"] is not None]
        avg_mems = [r["memory_stats"].get("avg_memory_tokens", 0.0) for r in recs]
        max_mems = [r["memory_stats"].get("max_memory_tokens", 0) for r in recs]
        rec_s: Dict[str, Any] = {
            "chains": n,
            "subqueries_total": sum(r["num_subqueries"] for r in recs),
            "final_correct": n_ok,
            "accuracy_pct": round(100.0 * n_ok / max(1, n), 2),
            "mean_final_recall_pct": round(100.0 * sum(f_recalls) / max(1, len(f_recalls)), 2) if f_recalls else None,
            "mean_chain_recall_pct": round(100.0 * sum(c_recalls) / max(1, len(c_recalls)), 2) if c_recalls else None,
            "mean_final_search_calls": round(sum(r["final_search_calls"] for r in recs) / max(1, n), 2),
            "mean_total_search_calls": round(sum(r["total_search_calls"] for r in recs) / max(1, n), 2),
            "avg_memory_tokens": round(sum(avg_mems) / max(1, len(avg_mems)), 2),
            "max_memory_tokens": int(max(max_mems)) if max_mems else 0,
            "total_agent_input_tokens": sum(r["agent_input_tokens"] for r in recs),
            "total_agent_output_tokens": sum(r["agent_output_tokens"] for r in recs),
            "total_judge_input_tokens": sum(r["judge_input_tokens"] for r in recs),
            "total_judge_output_tokens": sum(r["judge_output_tokens"] for r in recs),
        }
        if arm == "spacejar_v043":
            rec_s["sj_telemetry"] = {
                "total_adds": sum(r["memory_stats"].get("adds", 0) for r in recs),
                "total_recalls": sum(r["memory_stats"].get("recalls", 0) for r in recs),
                "entity_graph_hits": sum(r["memory_stats"].get("entity_graph_hits", 0) for r in recs),
                "hop2_graph_hits": sum(r["memory_stats"].get("hop2_graph_hits", 0) for r in recs),
                "mean_recall_ms": round(
                    sum(r["memory_stats"].get("mean_recall_ms", 0.0) for r in recs) / max(1, len(recs)), 2
                ),
            }
        per_arm[arm] = rec_s

    paired: Dict[str, Any] = {}
    if "spacejar_v043" in results_by_arm:
        sj_map = {r["query_id"]: r["final_correct"] for r in results_by_arm["spacejar_v043"]}
        for other in args.arms:
            if other == "spacejar_v043":
                continue
            ot_map = {r["query_id"]: r["final_correct"] for r in results_by_arm[other]}
            b = sum(1 for q in sj_map if sj_map[q] and not ot_map.get(q, False))
            c = sum(1 for q in sj_map if not sj_map[q] and ot_map.get(q, False))
            paired[other] = {
                "sj_only_b": b,
                "other_only_c": c,
                "mcnemar_p": exact_mcnemar_two_sided(b, c),
            }

    summary = {
        "model": args.model,
        "judge_model": args.judge_model,
        "embed_model": args.embed_model,
        "chains_limit": len(chains),
        "query_ids": [str(c["id"]) for c in chains],
        "arms": per_arm,
        "paired_vs_spacejar_v043": paired,
    }
    (out_root / "paired_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\n=== PAIRED PROGRESSIVE SEARCH SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()

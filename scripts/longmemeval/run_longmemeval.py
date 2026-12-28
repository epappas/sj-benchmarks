#!/usr/bin/env python3
"""Canonical LongMemEval-S (500/500) Leaderboard Harness via OpenRouter API.

Loads OPENROUTER_API_KEY strictly in-memory from the environment (or an optional --env-file;
never logs or persists the key), enforces a hard `--max-cost-usd` circuit breaker, uses verbatim
official `xiaowu0162/LongMemEval` `evaluate_qa.py` per-category judge prompts on
`openai/gpt-4o-2024-08-06` (`temperature=0`), and records exact per-call token usage,
latency, and USD cost.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
CATEGORIES = (
    "single-session-user",
    "single-session-assistant",
    "single-session-preference",
    "multi-session",
    "temporal-reasoning",
    "knowledge-update",
)
ABSTAIN_PHRASE = "I don't have enough information to answer that."
ABSTAIN_NORM = "i dont have enough information to answer that"
ABSTAIN_PATTERNS = (
    "don't have enough information",
    "do not have enough information",
    "not enough information",
    "no information",
    "not mentioned",
    "never mentioned",
    "didn't mention",
    "did not mention",
    "cannot answer",
    "can't answer",
    "unable to answer",
    "cannot determine",
    "can't determine",
    "not provided in the memory",
    "does not contain",
    "doesn't contain",
    "no record",
)

READER_SYSTEM = (
    "You are a helpful personal assistant with access to excerpts from the user's past conversation history.\n"
    "Answer the user's question accurately, thoroughly, and concisely using ONLY the provided memory excerpts "
    "and the current question date.\n"
    "Pay careful attention to session dates, chronological order, updated facts/preferences (prefer the latest update "
    "when facts changed over time), exact counts across multiple sessions, and details mentioned by either the user "
    "or the assistant.\n"
    f"If the provided memory does not contain the information needed to answer, respond exactly: {ABSTAIN_PHRASE}"
)


READER_SYSTEM_BALANCED = (
    "You are a helpful personal assistant with access to excerpts from the user's past conversation history, "
    "ordered chronologically from oldest to newest.\n"
    "Read EVERY provided memory session carefully from start to finish before answering.\n"
    "Answer the user's question accurately and concisely using the provided memory sessions and the current question date:\n"
    "- Pay close attention to session dates, chronological order, relative dates (e.g., 'last week', 'yesterday', 'two days ago' relative to that session's date), and updated facts (when information changed over time, the most recent session reflects the current state).\n"
    "- For counting or aggregation questions, scan all sessions carefully and sum/list every matching item without missing mentions or double-counting.\n"
    "- For recommendation, suggestion, or open-ended advice questions, provide a helpful response tailored to the user's known preferences, interests, and background found in memory.\n"
    f"- Only respond \"{ABSTAIN_PHRASE}\" when the question asks for a specific factual detail that is genuinely not present anywhere in the provided memory sessions."
)


def sort_items_chronologically(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def date_key(it: dict[str, Any]) -> tuple[str, int]:
        d = str(it.get("date") or "")
        # LongMemEval dates look like "2023/05/20 (Sat) 14:30" -> YYYY/MM/DD HH:MM sorts cleanly
        m = re.match(r"(\d{4}/\d{2}/\d{2}).*?(\d{2}:\d{2})?", d)
        if m:
            return (f"{m.group(1)} {m.group(2) or '00:00'}", 0)
        return (d, 1)
    return sorted(items, key=date_key)


def load_env_key(env_path: Path | None = None, var_name: str = "OPENROUTER_API_KEY") -> str:
    env_val = os.environ.get(var_name, "").strip()
    if env_val:
        return env_val
    if env_path is None or not str(env_path):
        raise RuntimeError(f"Set {var_name} in the environment or pass --env-file")
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[len("export "):].strip()
        if k == var_name:
            val = v.strip().strip('"').strip("'")
            if val:
                return val
    raise RuntimeError(f"{var_name} not found in {env_path}")


def build_context_str(items: list[dict[str, Any]], max_chars: int) -> tuple[str, bool]:
    if not items:
        return "(None)", False
    parts: list[str] = []
    used = 0
    truncated = False
    for rank, it in enumerate(items, start=1):
        header = f"[Memory {rank} | Session Date: {it.get('date', 'unknown')}]\n"
        block = header + it.get("text", "")
        sep = "\n\n---\n\n" if parts else ""
        if used + len(sep) + len(block) <= max_chars:
            parts.append(block)
            used += len(sep) + len(block)
        else:
            rem = max_chars - used - len(sep)
            if rem > len(header) + 80:
                parts.append(block[:rem] + "\n...[truncated at context budget]")
            truncated = True
            break
    return "\n\n---\n\n".join(parts), truncated


def norm_alpha(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\s]", "", s.lower()).split())


def is_semantic_abstain(resp: str) -> bool:
    n = norm_alpha(resp)
    if n == ABSTAIN_NORM or ABSTAIN_NORM in n:
        return True
    low = resp.lower().strip()
    return any(p in low for p in ABSTAIN_PATTERNS)


def build_official_judge_prompt(
    qtype: str, question: str, gold_answer: str, prediction: str, is_abstention: bool
) -> str:
    """Verbatim official xiaowu0162/LongMemEval evaluate_qa.py prompts."""
    if is_abstention:
        return (
            "I will give you an unanswerable question, an explanation, and a response from a model. "
            "Please answer yes if the model correctly identifies the question as unanswerable. "
            "The model could say that the information is incomplete, or some other information is given but the asked information is not.\n\n"
            f"Question: {question}\n\n"
            f"Explanation: {gold_answer}\n\n"
            f"Model Response: {prediction}\n\n"
            "Does the model correctly identify the question as unanswerable? Answer yes or no only."
        )
    if qtype in ("single-session-user", "single-session-assistant", "multi-session"):
        return (
            "I will give you a question, a correct answer, and a response from a model. "
            "Please answer yes if the response contains the correct answer. Otherwise, answer no. "
            "If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, "
            "you should also answer yes. If the response only contains a subset of the information required by the answer, answer no.\n\n"
            f"Question: {question}\n\n"
            f"Correct Answer: {gold_answer}\n\n"
            f"Model Response: {prediction}\n\n"
            "Is the model response correct? Answer yes or no only."
        )
    if qtype == "temporal-reasoning":
        return (
            "I will give you a question, a correct answer, and a response from a model. "
            "Please answer yes if the response contains the correct answer. Otherwise, answer no. "
            "If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, "
            "you should also answer yes. If the response only contains a subset of the information required by the answer, answer no. "
            "In addition, do not penalize off-by-one errors for the number of days. If the question asks for the number of days/weeks/months, etc., "
            "and the model makes off-by-one errors (e.g., predicting 19 days when the answer is 18), the model's response is still correct.\n\n"
            f"Question: {question}\n\n"
            f"Correct Answer: {gold_answer}\n\n"
            f"Model Response: {prediction}\n\n"
            "Is the model response correct? Answer yes or no only."
        )
    if qtype == "knowledge-update":
        return (
            "I will give you a question, a correct answer, and a response from a model. "
            "Please answer yes if the response contains the correct answer. Otherwise, answer no. "
            "If the response contains some previous information along with an updated answer, "
            "the response should be considered as correct as long as the updated answer is the required answer.\n\n"
            f"Question: {question}\n\n"
            f"Correct Answer: {gold_answer}\n\n"
            f"Model Response: {prediction}\n\n"
            "Is the model response correct? Answer yes or no only."
        )
    if qtype == "single-session-preference":
        return (
            "I will give you a question, a rubric for desired personalized response, and a response from a model. "
            "Please answer yes if the response satisfies the desired response. Otherwise, answer no. "
            "The model does not need to reflect all the points in the rubric. "
            "The response is correct as long as it recalls and utilizes the user's personal information correctly.\n\n"
            f"Question: {question}\n\n"
            f"Rubric: {gold_answer}\n\n"
            f"Model Response: {prediction}\n\n"
            "Is the model response correct? Answer yes or no only."
        )
    raise ValueError(f"Unknown question type: {qtype}")


def parse_yes_no(raw: str) -> bool:
    low = raw.strip().lower()
    if low.startswith("yes"):
        return True
    if low.startswith("no"):
        return False
    return "yes" in low and "no" not in low


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)]


class CostGuard:
    def __init__(self, max_cost_usd: float) -> None:
        self.max_cost_usd = max_cost_usd
        self.total_usd = 0.0
        self.lock = threading.Lock()

    def check(self) -> None:
        with self.lock:
            if self.total_usd >= self.max_cost_usd:
                raise RuntimeError(f"Hard cost guard reached: ${self.total_usd:.4f} >= ${self.max_cost_usd:.4f}")

    def add(self, cost_usd: float) -> float:
        with self.lock:
            self.total_usd += float(cost_usd or 0.0)
            return self.total_usd


def call_openrouter(
    api_key: str,
    cost_guard: CostGuard,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    temperature: float | None = None,
    reasoning_effort: str | None = None,
    retries: int = 5,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if reasoning_effort:
        payload["reasoning"] = {"effort": reasoning_effort}

    body = json.dumps(payload).encode("utf-8")
    last_err = ""
    for attempt in range(retries + 1):
        cost_guard.check()
        t0 = time.monotonic()
        req = urllib.request.Request(
            OPENROUTER_URL,
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/epappas/sj-benchmarks",
                "X-Title": "SJ LongMemEval-S Canonical Eval",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            wall_ms = round((time.monotonic() - t0) * 1000.0, 1)
            if "error" in data:
                last_err = f"api_error={str(data['error'])[:250]}"
                time.sleep(min(20.0, 2.0 * (attempt + 1)))
                continue
            choice = (data.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "").strip()
            usage = data.get("usage") or {}
            cost = float(usage.get("cost") or 0.0)
            cost_guard.add(cost)
            if content:
                pt_det = usage.get("prompt_tokens_details") or {}
                ct_det = usage.get("completion_tokens_details") or {}
                return {
                    "text": content,
                    "model_returned": data.get("model", model),
                    "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                    "cached_tokens": int(pt_det.get("cached_tokens") or 0),
                    "completion_tokens": int(usage.get("completion_tokens") or 0),
                    "reasoning_tokens": int(ct_det.get("reasoning_tokens") or 0),
                    "cost_usd": cost,
                    "wall_ms": wall_ms,
                }
            last_err = f"empty content finish_reason={choice.get('finish_reason')}"
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            last_err = f"HTTP {exc.code}: {err_body}"
            if exc.code == 402 and "in_flight_budget" in err_body.lower():
                time.sleep(min(20.0, 2.5 * (attempt + 1)))
                continue
            if exc.code in (401, 402, 403):
                raise RuntimeError(f"Non-retryable OpenRouter error: {last_err}") from exc
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        time.sleep(min(30.0, 2.0 * (2**attempt)))
    raise RuntimeError(f"OpenRouter call failed after retries ({model}): {last_err}")


def summarize(
    tag: str,
    reader_model: str,
    judge_model: str,
    arm: str,
    questions: list[dict[str, Any]],
    reader_done: dict[str, dict[str, Any]],
    judge_done: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    all_ok = ans_ok = ans_n = abs_ok = abs_n = 0
    miss_ret = miss_syn = miss_abs = 0
    by_cat = {c: {"correct": 0, "total": 0, "all_gold": 0} for c in CATEGORIES}
    ctx_chars, in_toks, out_toks, reason_toks, wall_r, sms = [], [], [], [], [], []
    reader_cost = judge_cost = 0.0
    trunc_cnt = 0

    for q in questions:
        qid = q["question_id"]
        pr = reader_done[qid]
        jd = judge_done[qid]
        ok = bool(jd["correct"])
        all_ok += int(ok)
        ctx_chars.append(int(pr.get("context_chars", 0)))
        in_toks.append(int(pr.get("prompt_tokens", pr.get("input_tokens", 0))))
        out_toks.append(int(pr.get("completion_tokens", pr.get("output_tokens", 0))))
        reason_toks.append(int(pr.get("reasoning_tokens", 0)))
        wall_r.append(float(pr.get("wall_ms", 0.0)))
        sms.append(float(pr.get("search_ms", q.get("search_ms", 0.0))))
        reader_cost += float(pr.get("cost_usd", 0.0))
        judge_cost += float(jd.get("cost_usd", 0.0))
        trunc_cnt += int(bool(pr.get("truncated", False)))

        if q["is_abstention"]:
            abs_n += 1
            abs_ok += int(ok)
            if not ok:
                miss_abs += 1
        else:
            ans_n += 1
            ans_ok += int(ok)
            cat = q["question_type"]
            by_cat[cat]["total"] += 1
            by_cat[cat]["correct"] += int(ok)
            ag = pr.get("all_gold")
            by_cat[cat]["all_gold"] += int(bool(ag))
            if not ok:
                if ag:
                    miss_syn += 1
                else:
                    miss_ret += 1

    cat_out = {
        c: {
            "correct": by_cat[c]["correct"],
            "total": by_cat[c]["total"],
            "accuracy_pct": round(100.0 * by_cat[c]["correct"] / by_cat[c]["total"], 2) if by_cat[c]["total"] else 0.0,
            "all_gold_pct": round(100.0 * by_cat[c]["all_gold"] / by_cat[c]["total"], 2) if by_cat[c]["total"] else 0.0,
        }
        for c in CATEGORIES
    }
    n = len(questions)
    return {
        "tag": tag,
        "release": "v0.4.2",
        "commit": "270729da54d2c2a1da30f01a261fef2917d7dddd",
        "arm": arm,
        "reader_model": reader_model,
        "judge_model": judge_model,
        "n_total": n,
        "overall": {
            "correct": all_ok,
            "total": n,
            "accuracy_pct": round(100.0 * all_ok / n, 2),
            "wilson_ci95_pct": wilson_ci(all_ok, n),
        },
        "answerable": {
            "correct": ans_ok,
            "total": ans_n,
            "accuracy_pct": round(100.0 * ans_ok / ans_n, 2),
            "wilson_ci95_pct": wilson_ci(ans_ok, ans_n),
        },
        "abstention": {
            "correct": abs_ok,
            "total": abs_n,
            "accuracy_pct": round(100.0 * abs_ok / abs_n, 2) if abs_n else 0.0,
        },
        "by_category_answerable": cat_out,
        "xray_misses": {
            "total_misses": n - all_ok,
            "retrieval_misses": miss_ret,
            "synthesis_or_packing_misses": miss_syn,
            "abstention_misses": miss_abs,
        },
        "efficiency": {
            "mean_context_chars": round(sum(ctx_chars) / n, 1),
            "truncated_count": trunc_cnt,
            "mean_prompt_tokens": round(sum(in_toks) / n, 1),
            "p50_prompt_tokens": sorted(in_toks)[n // 2],
            "mean_completion_tokens": round(sum(out_toks) / n, 1),
            "mean_reasoning_tokens": round(sum(reason_toks) / n, 1),
            "mean_search_ms": round(sum(sms) / n, 3),
            "mean_reader_wall_ms": round(sum(wall_r) / n, 1),
            "reader_cost_usd": round(reader_cost, 4),
            "judge_cost_usd": round(judge_cost, 4),
            "total_cost_usd": round(reader_cost + judge_cost, 4),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default="", help="Optional path to .env file if OPENROUTER_API_KEY is not in env")
    ap.add_argument("--ctx-json", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--reader-model", default="openai/gpt-5-mini")
    ap.add_argument("--reader-reasoning", default="medium")
    ap.add_argument("--reader-max-tokens", type=int, default=4096)
    ap.add_argument("--reader-temperature", type=float, default=None)
    ap.add_argument("--judge-model", default="openai/gpt-4o-2024-08-06")
    ap.add_argument("--max-chars", type=int, default=260_000)
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--max-cost-usd", type=float, default=12.0)
    ap.add_argument("--existing-reader-jsonl", default="")
    ap.add_argument("--always-llm-judge-abstention", action="store_true")
    ap.add_argument("--sort-by-date", action="store_true")
    ap.add_argument("--balanced-prompt", action="store_true")
    args = ap.parse_args()

    api_key = load_env_key(Path(args.env_file) if args.env_file else None, "OPENROUTER_API_KEY")
    cost_guard = CostGuard(args.max_cost_usd)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(Path(args.ctx_json).read_text(encoding="utf-8"))
    questions: list[dict[str, Any]] = data["questions"]

    reader_path = Path(args.existing_reader_jsonl) if args.existing_reader_jsonl else (out_dir / f"{args.tag}_reader.jsonl")
    judge_path = out_dir / f"{args.tag}_judge.jsonl"

    reader_done: dict[str, dict[str, Any]] = {}
    if reader_path.exists():
        for line in reader_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("arm", args.arm) == args.arm:
                    reader_done[r["question_id"]] = r

    judge_done: dict[str, dict[str, Any]] = {}
    if judge_path.exists():
        for line in judge_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                judge_done[r["question_id"]] = r

    wlock = threading.Lock()

    # Phase 1: Reader (skipped if existing-reader-jsonl already covers all questions)
    reader_jobs = [q for q in questions if q["question_id"] not in reader_done]
    if reader_jobs:
        print(f"[{args.tag}] Reader pending={len(reader_jobs)} (resumed={len(reader_done)}, model={args.reader_model}, reasoning={args.reader_reasoning}, workers={args.workers})", flush=True)
        t0 = time.perf_counter()
        done_cnt = 0

        def do_read(q: dict[str, Any]) -> dict[str, Any]:
            arm_data = q[args.arm]
            raw_items = sort_items_chronologically(arm_data["items"]) if args.sort_by_date else arm_data["items"]
            ctx_str, truncated = build_context_str(raw_items, max_chars=args.max_chars)
            sys_prompt = READER_SYSTEM_BALANCED if args.balanced_prompt else READER_SYSTEM
            user_msg = (
                f"### Memory Excerpts\n{ctx_str}\n\n"
                f"### Current Question Date\n{q['question_date']}\n\n"
                f"### Question\n{q['question']}\n\n"
                "### Answer"
            )
            res = call_openrouter(
                api_key=api_key,
                cost_guard=cost_guard,
                model=args.reader_model,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_msg},
                ],
                max_tokens=args.reader_max_tokens,
                temperature=args.reader_temperature,
                reasoning_effort=args.reader_reasoning if args.reader_reasoning != "none" else None,
            )
            return {
                "question_id": q["question_id"],
                "arm": args.arm,
                "question_type": q["question_type"],
                "is_abstention": q["is_abstention"],
                "context_chars": len(ctx_str),
                "truncated": truncated,
                "recall": arm_data["recall"],
                "all_gold": arm_data["all_gold"],
                "search_ms": q["search_ms"],
                "prediction": res["text"],
                "model_returned": res["model_returned"],
                "prompt_tokens": res["prompt_tokens"],
                "cached_tokens": res["cached_tokens"],
                "completion_tokens": res["completion_tokens"],
                "reasoning_tokens": res["reasoning_tokens"],
                "cost_usd": res["cost_usd"],
                "wall_ms": res["wall_ms"],
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(do_read, q) for q in reader_jobs]
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                with wlock:
                    reader_done[rec["question_id"]] = rec
                    with reader_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    done_cnt += 1
                    if done_cnt % 50 == 0 or done_cnt == len(reader_jobs):
                        print(f"  [{args.tag} reader] {done_cnt}/{len(reader_jobs)} ({time.perf_counter()-t0:.1f}s, cost=${cost_guard.total_usd:.3f})", flush=True)

    # Phase 2: Official Judge (openai/gpt-4o-2024-08-06, temperature=0, verbatim evaluate_qa.py)
    judge_jobs = [q for q in questions if q["question_id"] not in judge_done]
    if judge_jobs:
        print(f"[{args.tag}] Judge pending={len(judge_jobs)} (resumed={len(judge_done)}, model={args.judge_model}, workers={args.workers})", flush=True)
        t1 = time.perf_counter()
        j_cnt = 0

        def do_judge(q: dict[str, Any]) -> dict[str, Any]:
            pr = reader_done[q["question_id"]]
            pred = pr["prediction"]
            if q["is_abstention"] and (not args.always_llm_judge_abstention) and is_semantic_abstain(pred):
                return {
                    "question_id": q["question_id"],
                    "arm": args.arm,
                    "correct": True,
                    "judge_raw": "yes (exact_or_semantic_abstention)",
                    "cost_usd": 0.0,
                    "judge_wall_ms": 0.0,
                }
            j_prompt = build_official_judge_prompt(
                q["question_type"], q["question"], q["gold_answer"], pred, q["is_abstention"]
            )
            res = call_openrouter(
                api_key=api_key,
                cost_guard=cost_guard,
                model=args.judge_model,
                messages=[{"role": "user", "content": j_prompt}],
                max_tokens=16,
                temperature=0.0,
            )
            return {
                "question_id": q["question_id"],
                "arm": args.arm,
                "correct": parse_yes_no(res["text"]),
                "judge_raw": res["text"],
                "model_returned": res["model_returned"],
                "prompt_tokens": res["prompt_tokens"],
                "completion_tokens": res["completion_tokens"],
                "cost_usd": res["cost_usd"],
                "judge_wall_ms": res["wall_ms"],
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(do_judge, q) for q in judge_jobs]
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                with wlock:
                    judge_done[rec["question_id"]] = rec
                    with judge_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    j_cnt += 1
                    if j_cnt % 100 == 0 or j_cnt == len(judge_jobs):
                        print(f"  [{args.tag} judge] {j_cnt}/{len(judge_jobs)} ({time.perf_counter()-t1:.1f}s, cost=${cost_guard.total_usd:.3f})", flush=True)

    summary = summarize(args.tag, args.reader_model, args.judge_model, args.arm, questions, reader_done, judge_done)
    sum_path = out_dir / f"{args.tag}_summary.json"
    sum_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n=== CANONICAL LONGMEMEVAL-S SUMMARY ({args.tag}) ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Paired head-to-head Bundled Shopping (WebShop) runner for ZexueHe/MemoryArena.

Mirrors upstream `MemoryArena/run_shopping.py` (`split_steps=True`, `include_history=False`,
`enable_feedback=False`, `action_format="react"`, `max_rounds=20`) using unmodified:
  - `WebShopAgent` (with non-intrusive token-usage accounting)
  - `EnvironmentClient` (`env_server.py` -> warmed `launch_lite` with 1,181,436 products)
  - `MemoryClient` (`spacejar_ma_server.py`: `spacejar_v043` vs `memoryarena_dense_rag`)
  - Official `summarize_step_artifact()` + `enrich_task_result()` + `compute_reward_for_step()`
    (deterministic string-match & LLM `AttributeJudge`), paired sign test on step reward,
    and exact paired two-sided McNemar `p` on full-1.0 item success.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

MA_REPO = Path(os.environ.get("MEMORYARENA_REPO", "./MemoryArena")).resolve()
sys.path.insert(0, str(MA_REPO))

from agent.webshop import LLMFatalError, WebShopAgent  # noqa: E402
from env.env_client import EnvironmentClient  # noqa: E402
from env.env_systems.web_shopping_env.upstream_webshop import (  # noqa: E402
    extract_port_from_base_url,
    save_env_id,
)
from env.env_systems.web_shopping_env.runtime.runner import (  # noqa: E402
    build_instruction_for_step,
    build_single_step_task,
    collect_task_files_from_hf,
    split_agent_instruction,
    write_temp_task_file,
)
from memory.client import MemoryClient  # noqa: E402
from env.env_systems.web_shopping_env.compute_reward import (  # noqa: E402
    AttributeJudge,
    compute_reward_for_step,
)
from env.env_systems.web_shopping_env.runtime.reward_helpers import load_catalog  # noqa: E402
from openai import OpenAI  # noqa: E402
import run_shopping as upstream_shopping  # noqa: E402


CATEGORIES = ["baking", "beauty", "electronics", "grocery", "home"]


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


class MeteredWebShopAgent(WebShopAgent):
    """Exact upstream WebShopAgent plus cumulative prompt/completion token counters."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def _create_completion(self, messages: List[Dict[str, str]]) -> str:
        payload = list(messages)
        if not any((message.get("role") or "").lower() == "system" for message in payload):
            payload = [{"role": "system", "content": self.system_prompt}] + payload

        params: Dict[str, Any] = {
            "model": self.model_name,
            "messages": payload,
            "temperature": self.temperature,
        }
        if self.max_tokens is not None:
            key = "max_completion_tokens" if self._use_completion_tokens_param() else "max_tokens"
            params[key] = self.max_tokens

        last_err: Optional[Exception] = None
        for attempt in range(1, 5):
            try:
                response = self.client.chat.completions.create(**params)
                if getattr(response, "usage", None) is not None:
                    self.total_input_tokens += int(getattr(response.usage, "prompt_tokens", 0) or 0)
                    self.total_output_tokens += int(getattr(response.usage, "completion_tokens", 0) or 0)
                message = response.choices[0].message
                raw_text = message.content or ""
                self._last_raw_output = raw_text
                self._last_reasoning_content = getattr(message, "reasoning_content", None)
                return raw_text
            except Exception as exc:
                last_err = exc
                time.sleep(1.5 * attempt)
        raise RuntimeError(f"WebShop LLM failed after retries: {last_err}")


def run_one_bundle(
    *,
    arm: str,
    category: str,
    task_file: Path,
    model_name: str,
    temperature: float,
    max_rounds: int,
    env_server_url: str,
    upstream_webshop_url: str,
    cache_file: str,
    memory_server_url: str,
    out_dir: Path,
) -> Dict[str, Any]:
    task_def = json.loads(task_file.read_text(encoding="utf-8"))
    bundle_id = str(task_def.get("task_id") or task_file.stem)
    out_file = out_dir / f"bundle_{bundle_id}.json"
    if out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))

    t0 = time.perf_counter()
    steps = task_def.get("steps", [])
    total_steps = len(steps)
    max_steps_allowed = task_def.get("global_constraints", {}).get("max_steps") or total_steps
    total_steps = min(total_steps, max_steps_allowed)
    prefix, sections = split_agent_instruction(task_def.get("agent_instruction", ""))

    mem_uid = f"ws_{arm}_{bundle_id}_{uuid.uuid4().hex[:6]}"
    memory = MemoryClient(
        user_id=mem_uid,
        memory_system_name=arm,
        base_url=memory_server_url,
        timeout=300,
    )
    tmp_task_dir = out_dir / "_tmp_tasks"
    tmp_task_dir.mkdir(parents=True, exist_ok=True)

    feedback_map: Dict[int, str] = {}
    step_summaries: List[Dict[str, Any]] = []
    tot_in = 0
    tot_out = 0
    tot_turns = 0
    mem_stats: Dict[str, Any] = {}

    try:
        for idx in range(total_steps):
            step_num = idx + 1
            current_instruction = build_instruction_for_step(
                prefix,
                sections,
                step_num,
                feedback_map,
                include_history=False,
            )
            single_step_task = build_single_step_task(task_def, idx, current_instruction, total_steps=total_steps)
            step_task_path = write_temp_task_file(single_step_task, tmp_task_dir)

            agent = MeteredWebShopAgent(
                model_name=model_name,
                temperature=temperature,
                max_tokens=1024,
                api_key=os.environ["OPENAI_API_KEY"],
                base_url=os.environ["OPENAI_BASE_URL"],
            )
            agent.reset()

            env_task_id = f"ws_{arm}_{bundle_id}_s{step_num}_{uuid.uuid4().hex[:6]}"
            env_config = {
                "task_file": str(step_task_path),
                "upstream_env_server_base": upstream_webshop_url,
                "bootstrap_upstream_env": False,
                "restart_upstream_env": False,
                "reuse_env": True,
                "env_id_cache_file": cache_file,
                "action_format": "react",
                "enable_feedback": False,
                "max_rounds": max_rounds,
                "timeout": 300,
                "product_catalog_dir": str(MA_REPO / "data" / "shopping" / "product_catalog"),
                "domain_data_path": str(MA_REPO / "data" / "shopping" / "domain_data.json"),
            }
            conversation = upstream_shopping.build_conversation_start_messages("react")
            turns: List[Dict[str, Any]] = []
            last_result: Dict[str, Any] = {"observation": None, "reward": 0.0, "done": False, "info": {}}
            observation: Dict[str, Any] = {}
            error: Optional[str] = None
            memory_injected = False
            env_client: Optional[EnvironmentClient] = None
            try:
                env_client = EnvironmentClient(
                    task_id=env_task_id,
                    env_name="webshop",
                    base_url=env_server_url,
                    timeout=300,
                    env_config=env_config,
                )
                observation = env_client.reset()
                for turn_idx in range(1, max_rounds + 1):
                    prompt_source = observation.get("state") or json.dumps(observation, ensure_ascii=False)
                    if not memory_injected:
                        prompt = memory.wrap_user_prompt(prompt_source)
                        memory_injected = True
                    else:
                        prompt = prompt_source

                    input_messages = upstream_shopping._clone_api_messages(conversation)
                    input_messages.append(upstream_shopping._normalize_api_message("user", prompt))
                    action = agent.act_with_messages(input_messages)
                    result = env_client.step(
                        action,
                        ground_truth=single_step_task.get("target_products"),
                        need_judge=True,
                    )
                    observation = result["observation"]
                    info = result.get("info") or {}
                    raw_output = getattr(agent, "_last_raw_output", None)
                    output_msg = upstream_shopping._normalize_api_message(
                        "assistant", raw_output, getattr(agent, "_last_reasoning_content", None)
                    )
                    obs_msg = upstream_shopping._normalize_api_message(
                        "user", observation.get("state") or json.dumps(observation, ensure_ascii=False)
                    )
                    conversation = input_messages + [output_msg, obs_msg]
                    agent.record_turn(
                        turn_idx=turn_idx,
                        prompt=prompt,
                        action=action,
                        observation=observation,
                        reward=result.get("reward"),
                        done=result.get("done", False),
                        info=info,
                        raw_output=raw_output,
                    )
                    turns.append({
                        "turn_idx": turn_idx,
                        "prompt_source": prompt_source,
                        "action": action,
                        "reward": result.get("reward"),
                        "done": result.get("done", False),
                        "info": info,
                        "raw_output": raw_output,
                        "observation": {"state": observation.get("state", "")},
                    })
                    last_result = result
                    if result.get("done"):
                        break
            except LLMFatalError:
                raise
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            finally:
                if env_client is not None:
                    try:
                        env_client.close()
                    except Exception:
                        pass

            tot_in += agent.total_input_tokens
            tot_out += agent.total_output_tokens
            tot_turns += len(turns)

            final_state = (observation or {}).get("state", "") if isinstance(observation, dict) else ""
            if not final_state and error:
                final_state = f"Error: {error}"

            # Verbatim upstream memory write at end of episode (`use_step_memory=False`)
            memory_entries = upstream_shopping.build_memory_entries(agent, current_instruction, turns)
            for entry in memory_entries:
                memory.add(entry)

            artifact = {
                "step": step_num,
                "final_state": final_state,
                "turns": turns,
                "reward": last_result.get("reward"),
                "done": last_result.get("done", False),
                "error": error,
            }
            step_summary = upstream_shopping.summarize_step_artifact(single_step_task["steps"][0], step_num, artifact)
            step_summary["reward"] = float(last_result.get("reward") or 0.0)
            step_summary["turns"] = len(turns)
            step_summary["error"] = error
            feedback_map[step_num] = step_summary.get("feedback", "")
            step_summaries.append(step_summary)
    finally:
        mem_stats = close_memory_session(memory_server_url, mem_uid, arm)

    payload = {
        "arm": arm,
        "category": category,
        "task_id": bundle_id,
        "source_file": str(task_file),
        "total_steps": total_steps,
        "steps": step_summaries,
        "duration_sec": round(time.perf_counter() - t0, 2),
        "total_turns": tot_turns,
        "input_tokens": tot_in,
        "output_tokens": tot_out,
        "memory_stats": mem_stats,
    }
    upstream_shopping.enrich_task_result(payload)
    # Persist full upstream-compatible step_results JSON for official compute_reward.py
    sr_dir = out_dir / "step_results"
    sr_dir.mkdir(parents=True, exist_ok=True)
    (sr_dir / f"{bundle_id}_results.json").write_text(
        json.dumps(
            {
                "task_id": bundle_id,
                "source_file": str(task_file),
                "total_steps": total_steps,
                "split_steps": True,
                "steps": payload["steps"],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    # Compact per-step record while retaining purchased_name for offline reward scoring
    compact_steps = []
    for s in payload["steps"]:
        compact_steps.append({
            "step": s.get("step"),
            "target_asin": s.get("target_asin"),
            "target_name": s.get("target_name"),
            "purchased_asin": s.get("purchased_asin"),
            "purchased_name": s.get("purchased_name"),
            "purchased_price": s.get("purchased_price"),
            "match_ground_truth": bool(s.get("match_ground_truth")),
            "reward": float(s.get("reward") or 0.0),
            "turns": int(s.get("turns") or 0),
            "error": s.get("error"),
        })
    payload["steps"] = compact_steps
    out_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", nargs="+", default=["spacejar_v043", "memoryarena_dense_rag"])
    ap.add_argument("--model", default="openai/gpt-4.1-mini")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--per-category", type=int, default=1)
    ap.add_argument("--categories", nargs="+", default=CATEGORIES)
    ap.add_argument("--max-rounds", type=int, default=20)
    ap.add_argument("--env-server-url", default="http://127.0.0.1:18425")
    ap.add_argument("--upstream-webshop-url", default="http://127.0.0.1:36004")
    ap.add_argument("--memory-server-url", default="http://127.0.0.1:18422")
    ap.add_argument("--out-root", default="./out/shopping_paired")
    args = ap.parse_args()

    api_key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENROUTER_API_KEY required")
    os.environ["OPENAI_API_KEY"] = api_key
    os.environ["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"
    os.environ["OPENAI_API_BASE"] = "https://openrouter.ai/api/v1"
    os.environ["MEMORYARENA_WEBSHOP_DATA_ROOT"] = str(MA_REPO / "data" / "shopping")
    os.environ["COMBO_WEBSHOP_PRODUCT_DATA"] = str(MA_REPO / "data" / "shopping" / "items_shuffle.json")

    out_root = Path(args.out_root).resolve()
    os.chdir(str(MA_REPO))

    # Discover already-warmed env_id on upstream launch_lite server and seed cache file so zero 2-min reload happens!
    upstream_port = extract_port_from_base_url(args.upstream_webshop_url)
    cache_file = str(MA_REPO / f".env_id_cache_{upstream_port}_memoryarena_shopping.json")
    with urllib.request.urlopen(f"{args.upstream_webshop_url}/list_envs", timeout=15) as r:
        envs = json.loads(r.read().decode("utf-8"))
    if not envs:
        raise SystemExit("No warmed WebShop env found on upstream server; call /create first.")
    warm_env_id = int(envs[0])
    save_env_id(warm_env_id, cache_file)
    print(f"Reusing warmed WebShop env_id={warm_env_id} on {args.upstream_webshop_url}", flush=True)

    task_items: List[tuple[str, Path]] = []
    for cat in args.categories:
        files = collect_task_files_from_hf(cat, args.per_category)
        for tf in files:
            task_items.append((cat, tf))

    print(
        f"WebShop paired cohort: n={len(task_items)} bundles ({args.per_category}/cat across {args.categories}), "
        f"arms={args.arms}, model={args.model}",
        flush=True,
    )

    results_by_arm: Dict[str, List[Dict[str, Any]]] = {}

    for arm in args.arms:
        arm_dir = out_root / arm
        arm_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== Running WebShop arm={arm} (n={len(task_items)} bundles, sequential on warmed env) ===", flush=True)
        t0 = time.perf_counter()
        recs: List[Dict[str, Any]] = []
        for idx, (cat, tf) in enumerate(task_items, start=1):
            rec = run_one_bundle(
                arm=arm,
                category=cat,
                task_file=tf,
                model_name=args.model,
                temperature=args.temperature,
                max_rounds=args.max_rounds,
                env_server_url=args.env_server_url,
                upstream_webshop_url=args.upstream_webshop_url,
                cache_file=cache_file,
                memory_server_url=args.memory_server_url,
                out_dir=arm_dir,
            )
            recs.append(rec)
            print(
                f"  [{arm}] {idx}/{len(task_items)} {rec['task_id']} matched={rec['matched_steps']}/{rec['total_steps']} "
                f"purchased={rec['purchased_steps']}/{rec['total_steps']} overall={rec['overall_success']} "
                f"turns={rec['total_turns']} in={rec['input_tokens']} mem_avg={rec['memory_stats'].get('avg_memory_tokens')} "
                f"dt={rec['duration_sec']}s",
                flush=True,
            )
        results_by_arm[arm] = recs
        print(f"=== Completed arm={arm} in {time.perf_counter()-t0:.1f}s ===", flush=True)

    # Official compute_reward.py scoring (both deterministic string-match AND LLM AttributeJudge)
    print("\n=== Scoring WebShop runs with official compute_reward_for_step ===", flush=True)
    catalog = load_catalog(MA_REPO / "data" / "shopping" / "product_catalog", None)
    gt_steps_by_task: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for _, tf in task_items:
        td = json.loads(tf.read_text(encoding="utf-8"))
        gt_steps_by_task[str(td.get("task_id") or tf.stem)] = {int(s["step"]): s for s in td.get("steps", [])}

    judge_client = OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1")
    attr_judge = AttributeJudge(client=judge_client, model=args.model, max_retries=3, retry_delay=1.5)

    scored_det: Dict[str, Dict[tuple, float]] = {a: {} for a in args.arms}
    scored_llm: Dict[str, Dict[tuple, float]] = {a: {} for a in args.arms}

    for arm, recs in results_by_arm.items():
        for r in recs:
            tid = r["task_id"]
            gt_map = gt_steps_by_task[tid]
            for s in r["steps"]:
                st = int(s["step"])
                res_det = compute_reward_for_step(s, gt_map[st], catalog, attribute_judge=None)
                res_llm = compute_reward_for_step(
                    s, gt_map[st], catalog, attribute_judge=attr_judge,
                    judge_context={"task_id": tid, "step": st},
                )
                s["official_reward_det"] = round(float(res_det["reward"]), 4)
                s["official_reward_llm"] = round(float(res_llm["reward"]), 4)
                scored_det[arm][(tid, st)] = float(res_det["reward"])
                scored_llm[arm][(tid, st)] = float(res_llm["reward"])
            r["bundle_success_llm"] = all(s["official_reward_llm"] >= 1.0 - 1e-9 for s in r["steps"])
            r["bundle_success_det"] = all(s["official_reward_det"] >= 1.0 - 1e-9 for s in r["steps"])
            (out_root / arm / f"bundle_{tid}.json").write_text(json.dumps(r, indent=2) + "\n", encoding="utf-8")

    # Aggregate + paired McNemar / sign tests
    per_arm: Dict[str, Any] = {}
    for arm, recs in results_by_arm.items():
        n_b = len(recs)
        n_b_ok = sum(1 for r in recs if r["overall_success"])
        n_b_llm = sum(1 for r in recs if r["bundle_success_llm"])
        n_steps = sum(r["total_steps"] for r in recs)
        n_matched = sum(r["matched_steps"] for r in recs)
        n_purchased = sum(r["purchased_steps"] for r in recs)
        det_rewards = [float(s["official_reward_det"]) for r in recs for s in r["steps"]]
        llm_rewards = [float(s["official_reward_llm"]) for r in recs for s in r["steps"]]
        avg_mems = [r["memory_stats"].get("avg_memory_tokens", 0.0) for r in recs]
        max_mems = [r["memory_stats"].get("max_memory_tokens", 0) for r in recs]
        by_cat: Dict[str, Dict[str, Any]] = {}
        for cat in args.categories:
            crecs = [r for r in recs if r["category"] == cat]
            cs = sum(r["total_steps"] for r in crecs)
            cdet = [float(s["official_reward_det"]) for r in crecs for s in r["steps"]]
            cllm = [float(s["official_reward_llm"]) for r in crecs for s in r["steps"]]
            by_cat[cat] = {
                "bundles": len(crecs),
                "total_steps": cs,
                "purchased_steps": sum(r["purchased_steps"] for r in crecs),
                "avg_reward_det": round(sum(cdet) / max(1, len(cdet)), 4),
                "avg_reward_llm": round(sum(cllm) / max(1, len(cllm)), 4),
                "steps_reward_1_llm": sum(1 for v in cllm if v >= 1.0 - 1e-9),
            }
        rec_s: Dict[str, Any] = {
            "bundles": n_b,
            "bundles_exact_asin_passed": n_b_ok,
            "bundles_full_reward_llm_passed": n_b_llm,
            "bundle_SR_llm_pct": round(100.0 * n_b_llm / max(1, n_b), 2),
            "steps_total": n_steps,
            "steps_exact_asin_matched": n_matched,
            "steps_purchased": n_purchased,
            "step_purchase_pct": round(100.0 * n_purchased / max(1, n_steps), 2),
            "avg_reward_det": round(sum(det_rewards) / max(1, len(det_rewards)), 4),
            "avg_reward_llm": round(sum(llm_rewards) / max(1, len(llm_rewards)), 4),
            "steps_reward_1_llm": sum(1 for v in llm_rewards if v >= 1.0 - 1e-9),
            "step_success_llm_pct": round(100.0 * sum(1 for v in llm_rewards if v >= 1.0 - 1e-9) / max(1, n_steps), 2),
            "steps_reward_pos_llm": sum(1 for v in llm_rewards if v > 0.0),
            "by_category": by_cat,
            "avg_memory_tokens": round(sum(avg_mems) / max(1, len(avg_mems)), 2),
            "max_memory_tokens": int(max(max_mems)) if max_mems else 0,
            "total_input_tokens": sum(r["input_tokens"] for r in recs),
            "total_output_tokens": sum(r["output_tokens"] for r in recs),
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
        sj_llm = scored_llm["spacejar_v043"]
        sj_det = scored_det["spacejar_v043"]
        for other in args.arms:
            if other == "spacejar_v043":
                continue
            ot_llm = scored_llm[other]
            ot_det = scored_det[other]
            llm_win = sum(1 for k in sj_llm if sj_llm[k] > ot_llm.get(k, 0.0) + 1e-9)
            llm_loss = sum(1 for k in sj_llm if ot_llm.get(k, 0.0) > sj_llm[k] + 1e-9)
            det_win = sum(1 for k in sj_det if sj_det[k] > ot_det.get(k, 0.0) + 1e-9)
            det_loss = sum(1 for k in sj_det if ot_det.get(k, 0.0) > sj_det[k] + 1e-9)
            full_b = sum(1 for k in sj_llm if sj_llm[k] >= 1.0 - 1e-9 and ot_llm.get(k, 0.0) < 1.0 - 1e-9)
            full_c = sum(1 for k in sj_llm if sj_llm[k] < 1.0 - 1e-9 and ot_llm.get(k, 0.0) >= 1.0 - 1e-9)
            paired[other] = {
                "reward_llm_sj_wins": llm_win,
                "reward_llm_other_wins": llm_loss,
                "reward_llm_sign_test_p": exact_mcnemar_two_sided(llm_win, llm_loss),
                "reward_det_sj_wins": det_win,
                "reward_det_other_wins": det_loss,
                "reward_det_sign_test_p": exact_mcnemar_two_sided(det_win, det_loss),
                "step_full1_llm_sj_only_b": full_b,
                "step_full1_llm_other_only_c": full_c,
                "step_full1_llm_mcnemar_p": exact_mcnemar_two_sided(full_b, full_c),
            }

    summary = {
        "model": args.model,
        "temperature": args.temperature,
        "bundles_limit": len(task_items),
        "categories": args.categories,
        "per_category": args.per_category,
        "arms": per_arm,
        "paired_vs_spacejar_v043": paired,
    }
    (out_root / "paired_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\n=== PAIRED WEBSHOP SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()

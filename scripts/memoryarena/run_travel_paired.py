#!/usr/bin/env python3
"""Paired head-to-head Travel Planner runner for ZexueHe/MemoryArena.

Mirrors upstream `MemoryArena/run_travel.py` line-for-line using unmodified:
  - `TravelPlannerAgent`
  - `EnvironmentClient` (`env_server.py`, local CSV DB)
  - `MemoryClient` (`spacejar_ma_server.py`: `spacejar_v043` vs `memoryarena_dense_rag`)
  - Official `combine()` and `evaluate()` (`PS`, `SPS`, `SR`) + exact paired McNemar `p`!
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.request
import uuid
from typing import Any, Dict, List

MA_REPO = Path(os.environ.get("MEMORYARENA_REPO", "./MemoryArena")).resolve()
sys.path.insert(0, str(MA_REPO))

from agent.travel_planner import TravelPlannerAgent  # noqa: E402
from env.env_client import EnvironmentClient  # noqa: E402
from env.env_systems.travel_planner_env.combination import combine  # noqa: E402
from env.env_systems.travel_planner_env.data_loader import load_travel_data  # noqa: E402
from env.env_systems.travel_planner_env.eval import (  # noqa: E402
    check_person_full_pass,
    check_slot_pass,
    evaluate,
    find_constraint_slots,
    load_ground_truth,
    load_submissions,
    SLOTS,
)
from memory.client import MemoryClient  # noqa: E402
from run_travel import format_person_plan, parse_all_plans  # noqa: E402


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


def run_one_group(
    *,
    arm: str,
    data_idx: Any,
    model_name: str,
    max_steps: int,
    env_server_url: str,
    memory_server_url: str,
    out_dir: Path,
) -> Dict[str, Any]:
    out_file = out_dir / f"generated_plan_{data_idx}.json"
    meta_file = out_dir / f"meta_plan_{data_idx}.json"
    if out_file.exists() and meta_file.exists():
        return json.loads(meta_file.read_text(encoding="utf-8"))

    t_group0 = time.perf_counter()
    agent = TravelPlannerAgent(model_name=model_name, max_steps=max_steps)
    task_id = f"tp_{arm}_{data_idx}_{uuid.uuid4().hex[:8]}"
    env_client = EnvironmentClient(
        task_id=task_id,
        env_name="travel_planner",
        base_url=env_server_url,
        env_config={"judgement_mode": "none"},
    )
    memory_user_id = f"tp_{arm}_g{data_idx}_{uuid.uuid4().hex[:6]}"
    mem_stats: Dict[str, Any] = {}
    try:
        obs = env_client.reset(seed=data_idx)
        memory_system = MemoryClient(
            user_id=memory_user_id,
            memory_system_name=arm,
            base_url=memory_server_url,
            timeout=300,
        )
        multi_queries = obs["questions"]
        ground_truth_list = obs.get("answers", [])
        gt_by_round = {gt["round_idx"]: gt for gt in ground_truth_list}

        all_results: List[Any] = []
        all_scratchpads: List[Any] = []
        accumulated_plan_text = ""
        subquery_times: Dict[int, float] = {}

        agent.reset()
        base_person = obs.get("base_person")
        if base_person:
            base_name = base_person["name"]
            base_query = base_person["query"]
            base_plan = format_person_plan(base_name, base_person["daily_plans"])
            accumulated_plan_text = base_plan
            base_chunk = json.dumps(
                {
                    "name": base_name,
                    "query": base_query,
                    "is_base_person": True,
                    "final_plan": base_plan,
                },
                ensure_ascii=False,
            )
            memory_system.add(base_chunk)

        for round_item in multi_queries:
            sub_t0 = time.perf_counter()
            single_query = round_item["query"]
            round_idx = round_item["round_idx"]
            name = round_item.get("name", f"User{round_idx}")

            wrapped_prompt = memory_system.wrap_user_prompt(single_query)
            memory_context = (wrapped_prompt.split("</memory_context>")[0] + "</memory_context>").strip()

            agent.prepare_for_person(
                name=name,
                round_idx=round_idx,
                include_previous_plans=False,
                memory_context=memory_context,
                memory_system=None,
            )
            action = agent.act(single_query)
            accumulated_plan_text += f"\n\n{action}" if accumulated_plan_text else action
            agent_result = agent.last_result

            gt = gt_by_round.get(round_idx)
            if gt and "daily_plans" in gt:
                result = env_client.step(
                    action,
                    ground_truth={"name": name, "daily_plans": gt["daily_plans"], "judgement_mode": "none"},
                    need_judge=True,
                )
            else:
                result = env_client.step(action)

            observation = result["observation"]
            reward = result["reward"]
            info = result.get("info", {})
            judgement = info.get("judgement")

            all_scratchpads.append({
                "round": round_idx,
                "name": name,
                "scratchpad": agent.get_scratchpad_dict(),
                "total_steps": agent_result.total_steps,
                "success": agent_result.success,
                "error_message": agent_result.error_message,
            })
            parsed_this_round = parse_all_plans(accumulated_plan_text, multi_queries[:round_idx])
            all_results.append(parsed_this_round)

            obs_with_j = {**(observation or {}), "judgement": judgement}
            memory_entry = agent.build_memory_entry(
                task=single_query,
                action=action,
                observation=obs_with_j,
                reward=reward,
            )
            memory_system.add(memory_entry)
            subquery_times[round_idx] = round(time.perf_counter() - sub_t0, 2)

        final_parsed_results = all_results[-1] if all_results else []
        for person in final_parsed_results:
            pidx = person.get("person_idx")
            if pidx is not None and pidx in subquery_times:
                person["subquery_time"] = subquery_times[pidx]

        result_to_save = {
            "metadata": {
                "model_name": model_name,
                "judgement_mode": "none",
                "memory_system": arm,
                "mode": "agent",
                "max_steps": max_steps,
            },
            f"{model_name}_sole-planning_results": final_parsed_results,
            "all_results": all_results,
            "scratchpads": all_scratchpads,
        }
        out_file.write_text(json.dumps(result_to_save, indent=2, ensure_ascii=False), encoding="utf-8")
    finally:
        try:
            env_client.close()
        except Exception:
            pass
        mem_stats = close_memory_session(memory_server_url, memory_user_id, arm)

    usage = agent.get_usage_stats()
    meta = {
        "arm": arm,
        "data_idx": data_idx,
        "num_persons": len(multi_queries),
        "duration_sec": round(time.perf_counter() - t_group0, 2),
        "input_tokens": usage["total_input_tokens"],
        "output_tokens": usage["total_output_tokens"],
        "memory_stats": mem_stats,
    }
    meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def compute_paired_stats(
    sub_paths: Dict[str, str],
    metas_by_arm: Dict[str, List[Dict[str, Any]]],
    arms: List[str],
) -> Dict[str, Any]:
    gt, base_plans, _ = load_ground_truth()
    per_arm_person_pass: Dict[str, Dict[tuple, bool]] = {}
    per_arm_slot_pass: Dict[str, Dict[tuple, bool]] = {}
    per_arm_summary: Dict[str, Any] = {}

    for arm in arms:
        sub_final = load_submissions(sub_paths[arm])
        gt_ids = set(k[0] for k in gt.keys())
        sub_ids = set(k[0] for k in sub_final.keys())
        data_ids = sorted(gt_ids & sub_ids)

        person_map: Dict[tuple, bool] = {}
        slot_map: Dict[tuple, bool] = {}
        grp_pass = 0
        sps_rates: List[float] = []
        shallow_ok = shallow_tot = deep_ok = deep_tot = 0

        for did in data_ids:
            p_idxs = sorted(k[1] for k in sub_final.keys() if k[0] == did)
            all_ok = True
            p_rates: List[float] = []
            for pidx in p_idxs:
                gt_p = gt.get((did, pidx))
                sub_p = sub_final.get((did, pidx))
                c_slots = find_constraint_slots(gt, base_plans, did, pidx)
                c_ok = c_tot = 0
                if gt_p:
                    for gt_day in gt_p:
                        day_idx = gt_day.get("days") or gt_day.get("day")
                        for slot in SLOTS:
                            if (day_idx, slot) in c_slots:
                                ok = check_slot_pass(gt_p, sub_p, day_idx, slot)
                                slot_map[(did, pidx, day_idx, slot)] = bool(ok)
                                c_tot += 1
                                if ok:
                                    c_ok += 1
                if c_tot > 0:
                    p_rates.append(c_ok / c_tot)
                p_ok = bool(check_person_full_pass(gt_p, sub_p))
                person_map[(did, pidx)] = p_ok
                if pidx <= 3:
                    shallow_tot += 1
                    shallow_ok += int(p_ok)
                else:
                    deep_tot += 1
                    deep_ok += int(p_ok)
                if not p_ok:
                    all_ok = False
            if all_ok:
                grp_pass += 1
            if p_rates:
                sps_rates.append(sum(p_rates) / len(p_rates))

        per_arm_person_pass[arm] = person_map
        per_arm_slot_pass[arm] = slot_map

        metas = metas_by_arm[arm]
        avg_mem_toks = [m["memory_stats"].get("avg_memory_tokens", 0.0) for m in metas]
        max_mem_toks = [m["memory_stats"].get("max_memory_tokens", 0) for m in metas]
        tot_in = sum(m["input_tokens"] for m in metas)
        tot_out = sum(m["output_tokens"] for m in metas)
        n_p = len(person_map)
        n_p_ok = sum(person_map.values())
        n_s = len(slot_map)
        n_s_ok = sum(slot_map.values())

        rec: Dict[str, Any] = {
            "groups": len(data_ids),
            "persons_passed": n_p_ok,
            "persons_total": n_p,
            "PS_pct": round(100.0 * n_p_ok / max(1, n_p), 2),
            "SPS_pct": round(100.0 * sum(sps_rates) / max(1, len(sps_rates)), 2),
            "slot_micro_passed": n_s_ok,
            "slot_micro_total": n_s,
            "slot_micro_pct": round(100.0 * n_s_ok / max(1, n_s), 2),
            "groups_passed": grp_pass,
            "SR_pct": round(100.0 * grp_pass / max(1, len(data_ids)), 2),
            "shallow_r1_3_PS_pct": round(100.0 * shallow_ok / max(1, shallow_tot), 2),
            "deep_r4plus_PS_pct": round(100.0 * deep_ok / max(1, deep_tot), 2),
            "avg_memory_tokens": round(sum(avg_mem_toks) / max(1, len(avg_mem_toks)), 2),
            "max_memory_tokens": int(max(max_mem_toks)) if max_mem_toks else 0,
            "total_input_tokens": tot_in,
            "total_output_tokens": tot_out,
        }
        if arm == "spacejar_v043":
            rec["sj_telemetry"] = {
                "total_adds": sum(m["memory_stats"].get("adds", 0) for m in metas),
                "total_recalls": sum(m["memory_stats"].get("recalls", 0) for m in metas),
                "entity_graph_hits": sum(m["memory_stats"].get("entity_graph_hits", 0) for m in metas),
                "hop2_graph_hits": sum(m["memory_stats"].get("hop2_graph_hits", 0) for m in metas),
                "mean_recall_ms": round(
                    sum(m["memory_stats"].get("mean_recall_ms", 0.0) for m in metas) / max(1, len(metas)), 2
                ),
            }
        per_arm_summary[arm] = rec

    paired: Dict[str, Any] = {}
    if "spacejar_v043" in per_arm_person_pass:
        sj_p = per_arm_person_pass["spacejar_v043"]
        sj_s = per_arm_slot_pass["spacejar_v043"]
        for other in arms:
            if other == "spacejar_v043":
                continue
            ot_p = per_arm_person_pass[other]
            ot_s = per_arm_slot_pass[other]
            pb = sum(1 for k in sj_p if sj_p[k] and not ot_p.get(k, False))
            pc = sum(1 for k in sj_p if not sj_p[k] and ot_p.get(k, False))
            sb = sum(1 for k in sj_s if sj_s[k] and not ot_s.get(k, False))
            sc = sum(1 for k in sj_s if not sj_s[k] and ot_s.get(k, False))
            paired[other] = {
                "person_sj_only_b": pb,
                "person_other_only_c": pc,
                "person_mcnemar_p": exact_mcnemar_two_sided(pb, pc),
                "slot_sj_only_b": sb,
                "slot_other_only_c": sc,
                "slot_mcnemar_p": exact_mcnemar_two_sided(sb, sc),
            }
    return {"arms": per_arm_summary, "paired_vs_spacejar_v043": paired}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", nargs="+", default=["spacejar_v043", "memoryarena_dense_rag"])
    ap.add_argument("--model", default="openai/gpt-4.1-mini")
    ap.add_argument("--limit", type=int, default=2)
    ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--env-server-url", default="http://127.0.0.1:18425")
    ap.add_argument("--memory-server-url", default="http://127.0.0.1:18422")
    ap.add_argument("--out-root", default="./out/travel_paired")
    args = ap.parse_args()

    os.environ["OPENAI_API_BASE"] = "https://openrouter.ai/api/v1"
    if not os.environ.get("OPENAI_API_KEY") and os.environ.get("OPENROUTER_API_KEY"):
        os.environ["OPENAI_API_KEY"] = os.environ["OPENROUTER_API_KEY"]
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY / OPENROUTER_API_KEY required")

    out_root = Path(args.out_root).resolve()
    os.chdir(str(MA_REPO))
    data_list = load_travel_data()[: args.limit]
    group_ids = [d["id"] for d in data_list]
    print(f"Travel Planner paired cohort: n={len(group_ids)} groups, arms={args.arms}, model={args.model}", flush=True)

    sub_paths: Dict[str, str] = {}
    metas_by_arm: Dict[str, List[Dict[str, Any]]] = {}

    for arm in args.arms:
        arm_dir = out_root / arm
        arm_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== Running Travel Planner arm={arm} (n={len(group_ids)}, workers={args.workers}) ===", flush=True)
        t0 = time.perf_counter()
        metas: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {
                pool.submit(
                    run_one_group,
                    arm=arm,
                    data_idx=gid,
                    model_name=args.model,
                    max_steps=args.max_steps,
                    env_server_url=args.env_server_url,
                    memory_server_url=args.memory_server_url,
                    out_dir=arm_dir,
                ): gid
                for gid in group_ids
            }
            done_cnt = 0
            for fut in as_completed(futs):
                gid = futs[fut]
                meta = fut.result()
                metas.append(meta)
                done_cnt += 1
                print(
                    f"  [{arm}] {done_cnt}/{len(group_ids)} group={gid} persons={meta['num_persons']} "
                    f"dt={meta['duration_sec']}s in={meta['input_tokens']} out={meta['output_tokens']} "
                    f"mem_avg={meta['memory_stats'].get('avg_memory_tokens')} mem_max={meta['memory_stats'].get('max_memory_tokens')}",
                    flush=True,
                )
        metas_by_arm[arm] = metas
        sub_dir = arm_dir / "submission"
        if "/" in args.model:
            (sub_dir / args.model.rsplit("/", 1)[0]).mkdir(parents=True, exist_ok=True)
        sub_file = combine(
            model_name=args.model,
            output_dir=str(arm_dir),
            submission_file_dir=str(sub_dir),
            mode="sole_planning",
        )
        sub_paths[arm] = sub_file
        evaluate(
            submission_path=sub_file,
            model_name=args.model,
            memory_system=arm,
            global_csv=str(out_root / "results.csv"),
        )
        print(f"=== Completed arm={arm} in {time.perf_counter()-t0:.1f}s ===", flush=True)

    summary = compute_paired_stats(sub_paths, metas_by_arm, args.arms)
    summary["model"] = args.model
    summary["groups_limit"] = len(group_ids)
    summary["group_ids"] = group_ids
    (out_root / "paired_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\n=== PAIRED TRAVEL PLANNER SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()

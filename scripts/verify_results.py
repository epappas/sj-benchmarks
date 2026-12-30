#!/usr/bin/env python3
"""Zero-dependency independent verifier for SpaceJar public benchmark receipts.

Verifies SHA256SUMS.results and recomputes all headline LongMemEval-S,
LongMemEval-V2 (Small), and ZexueHe/MemoryArena metrics (accuracy, Wilson 95% CI,
per-category breakdowns, exact log-latency LAFS frontier integrals, chain-depth
buckets, peak memory tokens, and exact two-sided paired McNemar p-values)
directly from the committed receipt files.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def wilson_ci95(k: int, n: int) -> tuple[float, float]:
    z = 1.959963984540054
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return (center - half) * 100.0, (center + half) * 100.0


def exact_mcnemar_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def verify_checksums() -> None:
    manifest = ROOT / "SHA256SUMS.results"
    checked = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected, rel = line.split(None, 1)
        target = ROOT / rel
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual == expected, f"SHA-256 mismatch for {rel}: expected {expected}, got {actual}"
        checked += 1
    print(f"[OK] SHA256SUMS.results verified ({checked} files)")


def verify_longmemeval() -> None:
    base = ROOT / "results/longmemeval-s"

    # 1. Full 500/500 qwen3-embedding:0.6b canonical headline
    q_reader = {r["question_id"]: r for r in load_jsonl(base / "lme500_qwen3_full15_gpt5mini_high_reader.jsonl")}
    q_judge = {r["question_id"]: r for r in load_jsonl(base / "lme500_qwen3_full15_gpt5mini_high_judge.jsonl")}
    q_official = load_jsonl(base / "lme500_qwen3_full15_gpt5mini_high_official_submission.jsonl")
    assert len(q_reader) == 500 and len(q_judge) == 500 and len(q_official) == 500
    assert set(q_reader) == set(q_judge) == {r["question_id"] for r in q_official}

    correct = sum(1 for r in q_judge.values() if r["correct"])
    acc = 100.0 * correct / 500
    lo, hi = wilson_ci95(correct, 500)
    ans = [r for r in q_reader.values() if not r["is_abstention"]]
    all_gold = sum(1 for r in ans if r["all_gold"])
    ret_misses = sum(1 for qid, j in q_judge.items() if not j["correct"] and not q_reader[qid]["is_abstention"] and not q_reader[qid]["all_gold"])
    syn_misses = sum(1 for qid, j in q_judge.items() if not j["correct"] and not q_reader[qid]["is_abstention"] and q_reader[qid]["all_gold"])
    abs_misses = sum(1 for qid, j in q_judge.items() if not j["correct"] and q_reader[qid]["is_abstention"])
    assert correct == 459, f"Expected 459/500, got {correct}"
    assert len(ans) == 470 and all_gold == 458, (len(ans), all_gold)
    assert (ret_misses, syn_misses, abs_misses) == (10, 28, 3), (ret_misses, syn_misses, abs_misses)
    cat_counts: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for qid, r in q_reader.items():
        key = "abstention" if r["is_abstention"] else r["question_type"]
        cat_counts[key][1] += 1
        if q_judge[qid]["correct"]:
            cat_counts[key][0] += 1
    expected_cats = {
        "single-session-assistant": [56, 56],
        "single-session-user": [63, 64],
        "knowledge-update": [67, 72],
        "temporal-reasoning": [118, 127],
        "abstention": [27, 30],
        "multi-session": [104, 121],
        "single-session-preference": [24, 30],
    }
    assert dict(cat_counts) == expected_cats, (dict(cat_counts), expected_cats)
    print(f"[OK] LongMemEval-S 500/500 (qwen3): {correct}/500 = {acc:.2f}% (CI95 [{lo:.2f}%, {hi:.2f}%]), all-gold@15={all_gold}/470 ({100*all_gold/470:.2f}%), 7/7 categories exact, misses=({ret_misses} ret / {syn_misses} syn / {abs_misses} abs)")

    # 2. Full 500/500 nomic Option A & paired McNemar
    n_judge = {r["question_id"]: r for r in load_jsonl(base / "canonical_gpt5mini_full15_chrono_judge.jsonl")}
    assert len(n_judge) == 500 and set(n_judge) == set(q_judge)
    n_correct = sum(1 for r in n_judge.values() if r["correct"])
    b = sum(1 for qid in q_judge if q_judge[qid]["correct"] and not n_judge[qid]["correct"])
    c = sum(1 for qid in q_judge if not q_judge[qid]["correct"] and n_judge[qid]["correct"])
    p_mcnemar = exact_mcnemar_two_sided(b, c)
    assert n_correct == 448 and (b, c) == (23, 12), (n_correct, b, c)
    print(f"[OK] LongMemEval-S 500/500 (nomic Opt A): {n_correct}/500 = {100*n_correct/500:.2f}%; paired McNemar qwen3 vs nomic: b={b}, c={c}, p={p_mcnemar:.4f}")

    # 3. gpt-4o reader control (n=100)
    g4_judge = load_jsonl(base / "canonical_gpt4o_full10_chrono_n100_judge.jsonl")
    g4_ok = sum(1 for r in g4_judge if r["correct"])
    assert len(g4_judge) == 100 and g4_ok == 73
    print(f"[OK] LongMemEval-S gpt-4o control (n=100): {g4_ok}/100 = {g4_ok:.2f}%")

    # 4. Negative ablations transparency check
    ab = base / "ablations"
    a_full = json.loads((ab / "lme100_qwen3_full15_gpt5mini_high_summary.json").read_text())
    a_tt = json.loads((ab / "lme100_sj_two_tier_v2_summary.json").read_text())
    a_mr = json.loads((ab / "lme100_qwen3_mr20_nano_mini_summary.json").read_text())
    assert a_full["overall"]["correct"] == 96 and a_tt["overall"]["correct"] == 58 and a_mr["overall"]["correct"] == 49
    print("[OK] LongMemEval-S n=100 ablations verified (lossless 96%, two-tier nano 58%, map-reduce nano 49%)")


def verify_memoryarena() -> None:
    base = ROOT / "results/memoryarena"

    # 1. formal_reasoning_math (40/40 papers, 354 subtasks, 2 arms)
    rows = load_jsonl(base / "formal_reasoning_math_40papers_results_public.jsonl")
    assert len(rows) == 80
    by_arm: dict[str, dict[Any, dict[str, Any]]] = collections.defaultdict(dict)
    for r in rows:
        for lg in r["logs"]:
            for forbidden in ("query", "ground_truth", "memory_context"):
                assert forbidden not in lg, f"Unredacted dataset field {forbidden!r} found!"
        by_arm[r["arm"]][r["paper_id"]] = r

    sj = by_arm["sj_v042_stateful_v2"]
    dr = by_arm["memoryarena_dense_rag"]
    assert len(sj) == 40 and set(sj) == set(dr)

    sj_ok = sj_tot = dr_ok = dr_tot = 0
    sj_deep_ok = sj_deep_tot = dr_deep_ok = dr_deep_tot = 0
    b = c = 0
    sj_max_tok = max(r["max_memory_tokens"] for r in sj.values())
    dr_max_tok = max(r["max_memory_tokens"] for r in dr.values())

    for pid in sorted(sj):
        slogs, dlogs = sj[pid]["logs"], dr[pid]["logs"]
        assert len(slogs) == len(dlogs)
        for idx, (sl, dl) in enumerate(zip(slogs, dlogs)):
            sj_tot += 1
            dr_tot += 1
            if sl["is_correct"]:
                sj_ok += 1
            if dl["is_correct"]:
                dr_ok += 1
            if sl["is_correct"] and not dl["is_correct"]:
                b += 1
            elif not sl["is_correct"] and dl["is_correct"]:
                c += 1
            if idx >= 4:  # 1-indexed k >= 5
                sj_deep_tot += 1
                dr_deep_tot += 1
                if sl["is_correct"]:
                    sj_deep_ok += 1
                if dl["is_correct"]:
                    dr_deep_ok += 1

    p_val = exact_mcnemar_two_sided(b, c)
    assert (sj_ok, sj_tot) == (119, 354), (sj_ok, sj_tot)
    assert (dr_ok, dr_tot) == (105, 354), (dr_ok, dr_tot)
    assert (b, c) == (29, 15), (b, c)
    assert (sj_max_tok, dr_max_tok) == (2827, 5005), (sj_max_tok, dr_max_tok)

    # Verify chain-depth buckets (2-6, 7-10, 11-16)
    buckets = {"2-6": [0, 0, 0], "7-10": [0, 0, 0], "11-16": [0, 0, 0]}  # [sj_ok, dr_ok, total]
    for pid in sorted(sj):
        n_steps = len(sj[pid]["logs"])
        bkey = "2-6" if n_steps <= 6 else ("7-10" if n_steps <= 10 else "11-16")
        buckets[bkey][0] += sum(1 for lg in sj[pid]["logs"] if lg["is_correct"])
        buckets[bkey][1] += sum(1 for lg in dr[pid]["logs"] if lg["is_correct"])
        buckets[bkey][2] += n_steps
    assert buckets == {"2-6": [19, 18, 45], "7-10": [49, 43, 157], "11-16": [51, 44, 152]}, buckets
    print(
        f"[OK] MemoryArena formal_reasoning_math (40/40, 354 subtasks): "
        f"SJ={sj_ok}/{sj_tot} ({100*sj_ok/sj_tot:.2f}%) vs DenseRAG={dr_ok}/{dr_tot} ({100*dr_ok/dr_tot:.2f}%), "
        f"deep k>=5: {100*sj_deep_ok/sj_deep_tot:.2f}% vs {100*dr_deep_ok/dr_deep_tot:.2f}%, "
        f"depth buckets 3/3 exact, McNemar b={b}/c={c} p={p_val:.4f}, max_tok={sj_max_tok} vs {dr_max_tok}"
    )

    # 2. formal_reasoning_phys (20/20 papers, 86 subtasks, 4 arms)
    phys = load_jsonl(base / "formal_reasoning_phys_20papers_results_public.jsonl")
    assert len(phys) == 80
    phys_by_arm: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in phys:
        for lg in r["logs"]:
            for forbidden in ("query", "ground_truth", "memory_context"):
                assert forbidden not in lg, f"Unredacted dataset field {forbidden!r} found!"
        phys_by_arm[r["arm"]].append(r)
    expected_phys = {
        "sj_v042_hybrid": (15, 57, 86),
        "memoryarena_bm25": (15, 61, 86),
        "memoryarena_dense_rag": (15, 61, 86),
        "memoryarena_long_context": (15, 62, 86),
    }
    for arm, (exp_pass, exp_ok, exp_tot) in expected_phys.items():
        arows = phys_by_arm[arm]
        assert len(arows) == 20
        got_pass = sum(1 for r in arows if r["is_paper_correct"])
        got_ok = sum(sum(1 for lg in r["logs"] if lg["is_correct"]) for r in arows)
        got_tot = sum(len(r["logs"]) for r in arows)
        assert (got_pass, got_ok, got_tot) == (exp_pass, exp_ok, exp_tot), (arm, got_pass, got_ok, got_tot)
    print("[OK] MemoryArena formal_reasoning_phys (20/20, 86 subtasks, 4/4 arms verified): 15/20 = 75.00% passrate tie (SJ 57/86, BM25 61/86, DenseRAG 61/86, LongCtx 62/86; redacted clean)")

    # 3. group_travel_planner (50 groups, 340 travelers, 1,742 constrained slots/arm, SpaceJar v0.4.3)
    tp_rows = load_jsonl(base / "group_travel_planner_50groups_results_public.jsonl")
    tp_sum = json.loads((base / "group_travel_planner_50groups_summary.json").read_text(encoding="utf-8"))
    assert len(tp_rows) == 100
    tp_by_arm: dict[str, dict[Any, dict[str, Any]]] = collections.defaultdict(dict)
    for r in tp_rows:
        for forbidden in ("query", "ground_truth", "memory_context", "daily_plans", "scratchpad"):
            assert forbidden not in r, f"Unredacted field {forbidden!r} in travel row!"
        tp_by_arm[r["arm"]][r["group_id"]] = r
    assert len(tp_by_arm["spacejar_v043"]) == 50 and set(tp_by_arm["spacejar_v043"]) == set(tp_by_arm["memoryarena_dense_rag"])

    tp_slots: dict[str, dict[tuple[Any, ...], bool]] = {"spacejar_v043": {}, "memoryarena_dense_rag": {}}
    tp_sps: dict[str, float] = {}
    tp_avg_mem: dict[str, float] = {}
    tp_max_mem: dict[str, int] = {}
    tp_in_tok: dict[str, int] = {}
    for arm in ("spacejar_v043", "memoryarena_dense_rag"):
        g_rates: list[float] = []
        tot_p = 0
        for gid, r in sorted(tp_by_arm[arm].items()):
            p_rates: list[float] = []
            for p in r["persons"]:
                tot_p += 1
                if p["constrained_slots"] > 0:
                    p_rates.append(p["passed_slots"] / p["constrained_slots"])
                for sl in p["slots"]:
                    tp_slots[arm][(gid, p["person_idx"], sl["day"], sl["slot"])] = bool(sl["passed"])
            if p_rates:
                g_rates.append(sum(p_rates) / len(p_rates))
        assert tot_p == 340 and len(tp_slots[arm]) == 1742, (arm, tot_p, len(tp_slots[arm]))
        tp_sps[arm] = round(100.0 * sum(g_rates) / len(g_rates), 2)
        tp_avg_mem[arm] = round(sum(float(r["memory_stats"]["avg_memory_tokens"]) for r in tp_by_arm[arm].values()) / 50, 2)
        tp_max_mem[arm] = max(int(r["memory_stats"]["max_memory_tokens"]) for r in tp_by_arm[arm].values())
        tp_in_tok[arm] = sum(int(r["input_tokens"]) for r in tp_by_arm[arm].values())

    sj_sl_ok = sum(tp_slots["spacejar_v043"].values())
    dr_sl_ok = sum(tp_slots["memoryarena_dense_rag"].values())
    tp_b = sum(1 for k in tp_slots["spacejar_v043"] if tp_slots["spacejar_v043"][k] and not tp_slots["memoryarena_dense_rag"][k])
    tp_c = sum(1 for k in tp_slots["spacejar_v043"] if not tp_slots["spacejar_v043"][k] and tp_slots["memoryarena_dense_rag"][k])
    tp_p = exact_mcnemar_two_sided(tp_b, tp_c)
    tp_ent_hits = sum(int(r["memory_stats"]["entity_graph_hits"]) for r in tp_by_arm["spacejar_v043"].values())
    assert (tp_sps["spacejar_v043"], tp_sps["memoryarena_dense_rag"]) == (24.0, 20.6), tp_sps
    assert (sj_sl_ok, dr_sl_ok) == (389, 296), (sj_sl_ok, dr_sl_ok)
    assert (tp_b, tp_c) == (204, 111), (tp_b, tp_c)
    assert (tp_avg_mem["spacejar_v043"], tp_avg_mem["memoryarena_dense_rag"]) == (2176.27, 4843.12), tp_avg_mem
    assert (tp_max_mem["spacejar_v043"], tp_max_mem["memoryarena_dense_rag"]) == (4290, 6169), tp_max_mem
    assert (tp_in_tok["spacejar_v043"], tp_in_tok["memoryarena_dense_rag"]) == (3735571, 5407594), tp_in_tok
    assert tp_ent_hits == 1356, tp_ent_hits
    assert abs(tp_sum["paired_vs_spacejar_v043"]["memoryarena_dense_rag"]["slot_mcnemar_p"] - tp_p) < 1e-12
    print(
        f"[OK] MemoryArena group_travel_planner (50 groups, 340 travelers, 1,742 slots/arm, v0.4.3): "
        f"SJ SPS={tp_sps['spacejar_v043']:.2f}% ({sj_sl_ok}/1742) vs DenseRAG={tp_sps['memoryarena_dense_rag']:.2f}% ({dr_sl_ok}/1742), "
        f"McNemar b={tp_b}/c={tp_c} p={tp_p:.3e}, avg_tok={tp_avg_mem['spacejar_v043']} vs {tp_avg_mem['memoryarena_dense_rag']}, "
        f"max_tok={tp_max_mem['spacejar_v043']} vs {tp_max_mem['memoryarena_dense_rag']}, entity_hits={tp_ent_hits}"
    )

    # 4. progressive_search (30 chains, 201 subqueries + 30 final queries/arm, SpaceJar v0.4.3)
    ps_rows = load_jsonl(base / "progressive_search_30chains_results_public.jsonl")
    ps_sum = json.loads((base / "progressive_search_30chains_summary.json").read_text(encoding="utf-8"))
    assert len(ps_rows) == 60
    ps_by_arm: dict[str, dict[str, dict[str, Any]]] = collections.defaultdict(dict)
    for r in ps_rows:
        for forbidden in ("query", "final_query", "correct_answer", "ground_truth", "memory_context", "reasoning", "extracted_final_answer"):
            assert forbidden not in r, f"Unredacted field {forbidden!r} in search row!"
        ps_by_arm[r["arm"]][str(r["query_id"])] = r
    assert len(ps_by_arm["spacejar_v043"]) == 30 and set(ps_by_arm["spacejar_v043"]) == set(ps_by_arm["memoryarena_dense_rag"])
    ps_sj = ps_by_arm["spacejar_v043"]
    ps_dr = ps_by_arm["memoryarena_dense_rag"]
    ps_sj_ok = sum(1 for r in ps_sj.values() if r["final_correct"])
    ps_dr_ok = sum(1 for r in ps_dr.values() if r["final_correct"])
    ps_b = sum(1 for q in ps_sj if ps_sj[q]["final_correct"] and not ps_dr[q]["final_correct"])
    ps_c = sum(1 for q in ps_sj if not ps_sj[q]["final_correct"] and ps_dr[q]["final_correct"])
    ps_sj_frec = round(100.0 * sum(r["final_recall"] for r in ps_sj.values()) / 30, 2)
    ps_dr_frec = round(100.0 * sum(r["final_recall"] for r in ps_dr.values()) / 30, 2)
    ps_sj_crec = round(100.0 * sum(r["chain_recall"] for r in ps_sj.values()) / 30, 2)
    ps_dr_crec = round(100.0 * sum(r["chain_recall"] for r in ps_dr.values()) / 30, 2)
    ps_sj_avg = round(sum(float(r["memory_stats"]["avg_memory_tokens"]) for r in ps_sj.values()) / 30, 2)
    ps_dr_avg = round(sum(float(r["memory_stats"]["avg_memory_tokens"]) for r in ps_dr.values()) / 30, 2)
    ps_sj_max = max(int(r["memory_stats"]["max_memory_tokens"]) for r in ps_sj.values())
    ps_dr_max = max(int(r["memory_stats"]["max_memory_tokens"]) for r in ps_dr.values())
    ps_sj_in = sum(int(r["agent_input_tokens"]) for r in ps_sj.values())
    ps_dr_in = sum(int(r["agent_input_tokens"]) for r in ps_dr.values())
    ps_ent_hits = sum(int(r["memory_stats"]["entity_graph_hits"]) for r in ps_sj.values())
    ps_hop2_hits = sum(int(r["memory_stats"]["hop2_graph_hits"]) for r in ps_sj.values())
    assert (ps_sj_ok, ps_dr_ok, ps_b, ps_c) == (1, 1, 1, 1), (ps_sj_ok, ps_dr_ok, ps_b, ps_c)
    assert (ps_sj_frec, ps_dr_frec) == (2.86, 1.51), (ps_sj_frec, ps_dr_frec)
    assert (ps_sj_crec, ps_dr_crec) == (10.95, 10.06), (ps_sj_crec, ps_dr_crec)
    assert (ps_sj_avg, ps_dr_avg) == (898.78, 3800.25), (ps_sj_avg, ps_dr_avg)
    assert (ps_sj_max, ps_dr_max) == (2129, 6170), (ps_sj_max, ps_dr_max)
    assert (ps_sj_in, ps_dr_in) == (4017128, 5328912), (ps_sj_in, ps_dr_in)
    assert (ps_ent_hits, ps_hop2_hits) == (244, 108), (ps_ent_hits, ps_hop2_hits)
    assert sum(r["num_subqueries"] for r in ps_sj.values()) == 201
    assert ps_sum["arms"]["spacejar_v043"]["avg_memory_tokens"] == ps_sj_avg
    assert ps_sum["arms"]["memoryarena_dense_rag"]["avg_memory_tokens"] == ps_dr_avg
    print(
        f"[OK] MemoryArena progressive_search (30 chains, 201 subqueries + 30 final/arm, v0.4.3): "
        f"SJ={ps_sj_ok}/30 ({100*ps_sj_ok/30:.2f}%) vs DenseRAG={ps_dr_ok}/30 ({100*ps_dr_ok/30:.2f}%) tie (b={ps_b}/c={ps_c}, p=1.0), "
        f"final_recall={ps_sj_frec:.2f}% vs {ps_dr_frec:.2f}%, chain_recall={ps_sj_crec:.2f}% vs {ps_dr_crec:.2f}%, "
        f"avg_tok={ps_sj_avg} vs {ps_dr_avg}, max_tok={ps_sj_max} vs {ps_dr_max}, graph=({ps_ent_hits} 1-hop, {ps_hop2_hits} 2-hop; zero canary)"
    )

    # 5. bundled_shopping / WebShop (30 bundles, 180 items/arm across 5 categories, SpaceJar v0.4.3)
    ws_rows = load_jsonl(base / "bundled_shopping_30bundles_results_public.jsonl")
    ws_sum = json.loads((base / "bundled_shopping_30bundles_summary.json").read_text(encoding="utf-8"))
    assert len(ws_rows) == 60
    ws_by_arm: dict[str, dict[str, dict[str, Any]]] = collections.defaultdict(dict)
    for r in ws_rows:
        for forbidden in ("source_file", "agent_instruction", "final_state", "memory_context"):
            assert forbidden not in r, f"Unredacted field {forbidden!r} in shopping row!"
        for s in r["steps"]:
            for forbidden in ("target_name", "purchased_name", "target_asin", "purchased_asin"):
                assert forbidden not in s, f"Unredacted step field {forbidden!r} in shopping row!"
        ws_by_arm[r["arm"]][r["task_id"]] = r
    assert len(ws_by_arm["spacejar_v043"]) == 30 and set(ws_by_arm["spacejar_v043"]) == set(ws_by_arm["memoryarena_dense_rag"])
    ws_sj = ws_by_arm["spacejar_v043"]
    ws_dr = ws_by_arm["memoryarena_dense_rag"]
    sj_llm = {(tid, s["step"]): float(s["official_reward_llm"]) for tid, r in ws_sj.items() for s in r["steps"]}
    dr_llm = {(tid, s["step"]): float(s["official_reward_llm"]) for tid, r in ws_dr.items() for s in r["steps"]}
    sj_det = {(tid, s["step"]): float(s["official_reward_det"]) for tid, r in ws_sj.items() for s in r["steps"]}
    dr_det = {(tid, s["step"]): float(s["official_reward_det"]) for tid, r in ws_dr.items() for s in r["steps"]}
    assert len(sj_llm) == 180 and set(sj_llm) == set(dr_llm)
    sj_avg_llm = round(sum(sj_llm.values()) / 180, 4)
    dr_avg_llm = round(sum(dr_llm.values()) / 180, 4)
    sj_avg_det = round(sum(sj_det.values()) / 180, 4)
    dr_avg_det = round(sum(dr_det.values()) / 180, 4)
    sj_purch = sum(int(r["purchased_steps"]) for r in ws_sj.values())
    dr_purch = sum(int(r["purchased_steps"]) for r in ws_dr.values())
    sj_full1 = sum(1 for v in sj_llm.values() if v >= 1.0 - 1e-9)
    dr_full1 = sum(1 for v in dr_llm.values() if v >= 1.0 - 1e-9)
    ws_w = sum(1 for k in sj_llm if sj_llm[k] > dr_llm[k] + 1e-9)
    ws_l = sum(1 for k in sj_llm if dr_llm[k] > sj_llm[k] + 1e-9)
    ws_fb = sum(1 for k in sj_llm if sj_llm[k] >= 1.0 - 1e-9 and dr_llm[k] < 1.0 - 1e-9)
    ws_fc = sum(1 for k in sj_llm if sj_llm[k] < 1.0 - 1e-9 and dr_llm[k] >= 1.0 - 1e-9)
    ws_sj_avg = round(sum(float(r["memory_stats"]["avg_memory_tokens"]) for r in ws_sj.values()) / 30, 2)
    ws_dr_avg = round(sum(float(r["memory_stats"]["avg_memory_tokens"]) for r in ws_dr.values()) / 30, 2)
    ws_sj_max = max(int(r["memory_stats"]["max_memory_tokens"]) for r in ws_sj.values())
    ws_dr_max = max(int(r["memory_stats"]["max_memory_tokens"]) for r in ws_dr.values())
    ws_ent_hits = sum(int(r["memory_stats"]["entity_graph_hits"]) for r in ws_sj.values())
    assert (sj_avg_llm, dr_avg_llm) == (0.2773, 0.3130), (sj_avg_llm, dr_avg_llm)
    assert (sj_avg_det, dr_avg_det) == (0.2237, 0.2557), (sj_avg_det, dr_avg_det)
    assert (sj_purch, dr_purch, sj_full1, dr_full1) == (173, 177, 14, 15), (sj_purch, dr_purch, sj_full1, dr_full1)
    assert (ws_w, ws_l, ws_fb, ws_fc) == (33, 52, 6, 7), (ws_w, ws_l, ws_fb, ws_fc)
    assert (ws_sj_avg, ws_dr_avg, ws_sj_max, ws_dr_max) == (3449.83, 3424.23, 4339, 5506)
    assert ws_ent_hits == 1736, ws_ent_hits
    # Verify all 5 category breakdowns match summary JSON exactly
    for cat in ("baking", "beauty", "electronics", "grocery", "home"):
        for arm_name, amap in (("spacejar_v043", ws_sj), ("memoryarena_dense_rag", ws_dr)):
            c_llm = [float(s["official_reward_llm"]) for r in amap.values() if r["category"] == cat for s in r["steps"]]
            c_det = [float(s["official_reward_det"]) for r in amap.values() if r["category"] == cat for s in r["steps"]]
            c_f1 = sum(1 for v in c_llm if v >= 1.0 - 1e-9)
            exp_cat = ws_sum["arms"][arm_name]["by_category"][cat]
            assert round(sum(c_llm) / len(c_llm), 4) == exp_cat["avg_reward_llm"]
            assert round(sum(c_det) / len(c_det), 4) == exp_cat["avg_reward_det"]
            assert c_f1 == exp_cat["steps_reward_1_llm"]
    print(
        f"[OK] MemoryArena bundled_shopping / WebShop (30 bundles, 180 items/arm, 5/5 cats verified, v0.4.3): "
        f"SJ avg_reward_llm={sj_avg_llm:.4f} (det={sj_avg_det:.4f}, full1={sj_full1}, purch={sj_purch}/180) vs "
        f"DenseRAG={dr_avg_llm:.4f} (det={dr_avg_det:.4f}, full1={dr_full1}, purch={dr_purch}/180), "
        f"sign_test={ws_w}/{ws_l} (p={exact_mcnemar_two_sided(ws_w, ws_l):.4f}), full1.0 b={ws_fb}/c={ws_fc} (p=1.0), "
        f"avg_tok={ws_sj_avg} vs {ws_dr_avg}, max_tok={ws_sj_max} vs {ws_dr_max}"
    )


def compute_lafs_exact(
    frontier: list[tuple[float, float]],
    t_min: float = 1.0,
    t_max: float = 200.0,
) -> float:
    """Exact log-latency normalized frontier integral over [t_min, t_max]."""
    pts = sorted(frontier, key=lambda x: (x[0], -x[1]))
    # Monotone upper hull (Pareto envelope)
    env: list[tuple[float, float]] = []
    best = 0.0
    for lat, acc in pts:
        if acc > best:
            best = acc
            if env and abs(env[-1][0] - lat) < 1e-12:
                env[-1] = (lat, acc)
            else:
                env.append((lat, acc))
    # Integrate piecewise-constant step function over [t_min, t_max] in log(t)
    cur_t = t_min
    cur_acc = 0.0
    for lat, acc in env:
        if lat <= t_min:
            cur_acc = max(cur_acc, acc)
    area = 0.0
    for lat, acc in env:
        if lat <= t_min:
            continue
        if lat >= t_max:
            break
        if acc > cur_acc:
            area += cur_acc * (math.log(lat) - math.log(cur_t))
            cur_t = lat
            cur_acc = acc
    area += cur_acc * (math.log(t_max) - math.log(cur_t))
    return area / (math.log(t_max) - math.log(t_min))


def verify_longmemeval_v2() -> None:
    base = ROOT / "results/longmemeval-v2-small"
    overview = json.loads((base / "submission_overview.json").read_text(encoding="utf-8"))
    assert overview["method"] == "spacejar" and overview["tier"] == "small"
    lafs_obj = overview["lafs"]
    assert lafs_obj["t_min_seconds"] == 1.0 and lafs_obj["t_max_seconds"] == 200.0

    ref_frontier = [
        (float(pt["latency_seconds"]), float(pt["accuracy"]))
        for pt in lafs_obj["reference_frontier"]
    ]
    assert ref_frontier == [(0.2, 51.0), (26.9, 58.6), (108.3, 74.9)], ref_frontier
    ref_lafs = compute_lafs_exact(ref_frontier, t_min=lafs_obj["t_min_seconds"], t_max=lafs_obj["t_max_seconds"])
    assert abs(ref_lafs - lafs_obj["reference_lafs"]) < 1e-6, (ref_lafs, lafs_obj["reference_lafs"])

    op_points: list[tuple[float, float]] = []
    haystacks_by_domain: dict[str, list[str]] = {}
    expected_ops = {
        "fast": {
            "overall": 0.5787139689578714,
            "non_abs": 207 / 323,
            "abs": 54 / 128,
            "static": 105 / 189,
            "dynamic": 75 / 127,
            "procedure": 69 / 106,
            "gotchas": 12 / 29,
            "avg_lat": 0.4360846497936478,
            "single_lafs_gain": 4.269564237348511,
        },
        "verified": {
            "overall": 0.6762749445676275,
            "non_abs": 205 / 323,
            "abs": 100 / 128,
            "static": 138 / 189,
            "dynamic": 85 / 127,
            "procedure": 71 / 106,
            "gotchas": 11 / 29,
            "avg_lat": 10.832461477245179,
            "single_lafs_gain": 5.227569592487427,
        },
    }
    ov_ops_by_name = {op["name"]: op for op in overview["operating_points"]}
    assert set(ov_ops_by_name) == set(expected_ops)

    computed_summary: dict[str, tuple[float, float, float]] = {}
    for op_name, exp in expected_ops.items():
        op_dir = base / op_name
        w = json.loads((op_dir / "web_aggregated_metrics.json").read_text(encoding="utf-8"))
        e = json.loads((op_dir / "enterprise_aggregated_metrics.json").read_text(encoding="utf-8"))
        mo = json.loads((op_dir / "metric_overview.json").read_text(encoding="utf-8"))

        wn, en = w["overall"]["count_all_questions"], e["overall"]["count_all_questions"]
        assert (wn, en) == (240, 211), (op_name, wn, en)
        for dom_name, d_obj in (("web", w), ("enterprise", e)):
            assert d_obj["shared_haystack"] is True
            hids = d_obj["shared_haystack_ids"]
            assert len(hids) == 100
            if dom_name in haystacks_by_domain:
                assert haystacks_by_domain[dom_name] == hids, f"Haystack mismatch across OPs for {dom_name}"
            else:
                haystacks_by_domain[dom_name] = hids
            assert d_obj["memory_context"]["num_truncated_sequences"] == 0

        comb_acc = (w["overall"]["overall_full_set"] * wn + e["overall"]["overall_full_set"] * en) / (wn + en)
        comb_non_abs = (
            w["overall"]["overall_non_abstention_only"] * w["overall"]["count_non_abstention"]
            + e["overall"]["overall_non_abstention_only"] * e["overall"]["count_non_abstention"]
        ) / (w["overall"]["count_non_abstention"] + e["overall"]["count_non_abstention"])
        comb_abs = (
            w["overall"]["overall_abstention_only"] * w["overall"]["count_abstention"]
            + e["overall"]["overall_abstention_only"] * e["overall"]["count_abstention"]
        ) / (w["overall"]["count_abstention"] + e["overall"]["count_abstention"])
        comb_lat = (w["memory_query"]["avg_seconds"] * wn + e["memory_query"]["avg_seconds"] * en) / (wn + en)

        # Verify all 4 category accuracies (combined static/dynamic/procedure + non-abs gotchas)
        for cat in ("static", "dynamic", "procedure"):
            wc, ec = w["combined_abstention_by_category"][cat], e["combined_abstention_by_category"][cat]
            cat_acc = (wc["pct_correct"] * wc["count"] + ec["pct_correct"] * ec["count"]) / (wc["count"] + ec["count"])
            assert abs(cat_acc - mo[f"{cat}_accuracy"]) < 1e-9 and abs(cat_acc - exp[cat]) < 1e-9
        wg, eg = w["non_abstention_by_category"]["gotchas"], e["non_abstention_by_category"]["gotchas"]
        got_acc = (wg["pct_correct"] * wg["count"] + eg["pct_correct"] * eg["count"]) / (wg["count"] + eg["count"])
        assert abs(got_acc - mo["gotchas_accuracy"]) < 1e-9 and abs(got_acc - exp["gotchas"]) < 1e-9

        assert abs(comb_acc - mo["overall_full_set"]) < 1e-9 and abs(comb_acc - exp["overall"]) < 1e-9
        assert abs(comb_non_abs - exp["non_abs"]) < 1e-9
        assert abs(comb_abs - exp["abs"]) < 1e-9
        assert abs(comb_lat - mo["memory_query_avg_seconds"]) < 1e-9 and abs(comb_lat - exp["avg_lat"]) < 1e-9

        ov_op = ov_ops_by_name[op_name]
        assert abs(ov_op["overall_full_set"] - comb_acc) < 1e-9
        assert abs(ov_op["memory_query_avg_seconds"] - comb_lat) < 1e-9
        assert abs(ov_op["lafs_accuracy_percentage_points"] - comb_acc * 100.0) < 1e-9
        assert abs(ov_op["lafs_latency_seconds"] - comb_lat) < 1e-9

        single_gain = compute_lafs_exact(ref_frontier + [(comb_lat, comb_acc * 100.0)]) - ref_lafs
        assert abs(single_gain - exp["single_lafs_gain"]) < 1e-5, (op_name, single_gain, exp["single_lafs_gain"])

        op_points.append((comb_lat, comb_acc * 100.0))
        computed_summary[op_name] = (comb_acc * 100.0, comb_lat, single_gain)

    sub_lafs = compute_lafs_exact(ref_frontier + op_points)
    lafs_gain = sub_lafs - ref_lafs
    assert abs(sub_lafs - lafs_obj["submission_lafs"]) < 1e-6, (sub_lafs, lafs_obj["submission_lafs"])
    assert abs(lafs_gain - lafs_obj["lafs_gain"]) < 1e-6, (lafs_gain, lafs_obj["lafs_gain"])
    f_acc, f_lat, f_gain = computed_summary["fast"]
    v_acc, v_lat, v_gain = computed_summary["verified"]
    print(
        f"[OK] LongMemEval-V2 Small (451/451, SpaceJar v0.4.3, 2 OPs, 0/902 truncated, 100+100 shared haystacks identical): "
        f"fast={f_acc:.2f}%@{f_lat:.3f}s (+{f_gain:.4f}), verified={v_acc:.2f}%@{v_lat:.3f}s (+{v_gain:.4f}) -> "
        f"2-pt LAFS={sub_lafs:.4f} vs ref={ref_lafs:.4f} (LAFS Gain=+{lafs_gain:.4f})"
    )


def main() -> None:
    verify_checksums()
    verify_longmemeval()
    verify_longmemeval_v2()
    verify_memoryarena()
    print("\nALL PUBLIC BENCHMARK RECEIPTS AND HEADLINE METRICS VERIFIED.")


if __name__ == "__main__":
    main()

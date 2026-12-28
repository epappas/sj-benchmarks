#!/usr/bin/env python3
"""Zero-dependency independent verifier for SpaceJar public benchmark receipts.

Verifies SHA256SUMS.results and recomputes all headline LongMemEval-S and
ZexueHe/MemoryArena metrics (accuracy, Wilson 95% CI, per-category breakdowns,
chain-depth buckets, peak memory tokens, and exact two-sided paired McNemar p-values)
directly from the committed raw JSONL files.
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


def main() -> None:
    verify_checksums()
    verify_longmemeval()
    verify_memoryarena()
    print("\nALL PUBLIC BENCHMARK RECEIPTS AND HEADLINE METRICS VERIFIED.")


if __name__ == "__main__":
    main()

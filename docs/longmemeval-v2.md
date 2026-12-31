[SpaceJar](../README.md) / UI memory

# LongMemEval-V2 Small

**LongMemEval-V2 Small evaluates whether an agent can remember 200 multi-step Web and Enterprise UI trajectories and spot flawed premises across 1–200 s query latency budgets.** SpaceJar v0.4.3 (`a247c5de`) lifted the log-budget LAFS score by **+8.3175 points** (`64.0823` vs `55.7648` reference — 2.95× the `+2.823` gain of the `#1` published Small leaderboard entry in our `2026-12-30` snapshot; official listing pending). The verified mode improved accuracy by 9.76 percentage points at 24.8 times the mean memory-query latency over the exact same stored history per domain. The fixed reader was Qwen3.5-9B and the judge was GPT-5.2.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/charts/v2-frontier-dark.svg">
  <img src="../assets/charts/v2-frontier-light.svg" width="960" alt="The 1–200 second log-budget score rises from 55.7648 to 64.0823 after adding both SpaceJar modes.">
</picture>

## Two modes, one store per domain

| Mode | Accuracy | Mean query | Web / Ent p50 | Gain alone | Reported eval spend |
| --- | ---: | ---: | ---: | ---: | ---: |
| fast | 261/451 (57.87%) | 0.436 s | 0.220 s / 0.225 s | +4.2696 | $1.74 |
| verified | 305/451 (67.63%) | 10.832 s | 10.313 s / 11.474 s | +5.2276 | $2.71 |

Both modes queried the same persisted SpaceJar Format-3 store per domain via warm `sjd-gpu`:

- **Web store:** 100 shared trajectories, 1,737 states, 237 distilled notes, 144 pages.
- **Enterprise store:** 100 shared trajectories, 3,358 states, 260 distilled notes, 426 pages.

At ingest, local `qwen3-embedding:4b` (2,560d) indexed embeddings and local `qwen3.5:9b` generated JSON-constrained notes. External ingest API charges were $0; local models still consumed GPU compute. Both modes used local `qwen3.5:9b` vision OCR on the 29 of 451 image queries. The `fast` mode uses zero text-query LLM calls. The `verified` mode adds remote `qwen3.5-flash` query planning and an evidence audit with larger retrieval and rendering budgets.

## Accuracy breakdown

| Question group | fast | verified | Net correct |
| --- | ---: | ---: | ---: |
| Flawed premise (`Abs`) | 54/128 (42.19%) | 100/128 (78.12%) | +46 |
| Other (`Non-Abs`) | 207/323 (64.09%) | 205/323 (63.47%) | −2 |
| All (`451`) | 261/451 (57.87%) | 305/451 (67.63%) | +44 |

These are net differences in group totals. Checking which individual questions flipped requires the per-question logs in the release archive.

| Slice | Questions | fast | verified |
| --- | ---: | ---: | ---: |
| Web | 240 | 65.42% | 72.50% |
| Enterprise | 211 | 49.29% | 62.09% |
| Static | 189 | 55.56% | 73.02% |
| Dynamic | 127 | 59.06% | 66.93% |
| Procedure | 106 | 65.09% | 66.98% |
| Gotchas | 29 | 41.38% | 37.93% |

## Adapter workflow

```mermaid
flowchart LR
    T["200 UI trajectories<br/>100 web + 100 enterprise"] --> I["Local ingest ($0 API)<br/>qwen3-embedding:4b + qwen3.5:9b notes"]
    I --> S["Persisted Format-3 store<br/>State / Page / Note + NEXT_STATE / AT_URL"]
    S --> F["fast (0.436 s)<br/>Hybrid RRF + graph expansion<br/>57.87%"]
    S --> V["verified (10.832 s)<br/>qwen3.5-flash planner + evidence audit<br/>67.63%"]
    F --> L["2-point LAFS<br/>64.0823 vs 55.7648 (+8.3175)"]
    V --> L
```

## Protocol and harness settings

Both runs executed unmodified upstream `evaluation/harness.py` from `xiaowu0162/LongMemEval-V2` (`2cc8c540bdb87fe6761629b585e727e1c4704520`):

- **Fixed reader:** `qwen/qwen3.5-9b` (`reasoning=medium`, `temperature=0.6`, `top_p=0.95`, `top_k=20`, 20k max tokens).
- **Fixed judge:** `openai/gpt-5.2` (`reasoning=medium`).
- **Context integrity:** 0 of 902 truncated contexts across both operating points (and 0 of 902 empty answers in the full release archive).
- **Upstream checks:** Passed `tests/test_query_privacy.py` (7/7) and both official `step_1` and `step_2` submission validators. Validator passage confirms structural compliance only; no leaderboard acceptance or placement is claimed.

## How to read the score

Choose the most accurate operating point that fits each mean memory-query latency budget. Average that accuracy over log time from 1 to 200 seconds. Adding both SpaceJar modes lifts the score from 55.7648 to 64.0823 (+8.3175 LAFS gain). The two single-mode gains (+4.2696 and +5.2276) overlap in latency coverage and cannot be summed.

The `verified` mode exceeds AgentRunbook-R (58.6% at 26.9 s) on both axes. AgentRunbook-C (74.9% at 108.3 s) still sets the upper reference accuracy from 108.3 seconds onward. The chart compares the author run against published entries from the [Small leaderboard](https://xiaowu0162.github.io/longmemeval-v2/) snapshot dated in [`docs/data/published.json`](data/published.json).

## Files and verification

[Step-by-step audit and rerun runbooks](runbooks.md#runbook-3-re-run-longmemeval-s-and-longmemeval-v2-small) · [System card and exact `--memory-config-path` overrides](../results/longmemeval-v2-small/SYSTEM_DESCRIPTION.md) · [Aggregated receipts](../results/longmemeval-v2-small/) · [Single-file adapter](../scripts/longmemeval-v2/spacejar_memory.py) · [Release archive with all 902 per-question logs](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3) · [Reproducibility and pins](reproducibility.md)

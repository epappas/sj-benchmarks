[SpaceJar](../README.md) / Conversation memory

# LongMemEval-S

**459 of 500 answers were correct (91.80% micro, 95% Wilson CI 89.06% to 93.90%; 91.64% 6-category macro across all 500 questions, 91.73% across the 470 answerable questions).** LongMemEval-S tests whether an AI assistant can remember facts, preference updates, multi-session links, temporal order and unanswerable gaps across ~115k-token conversation histories. SpaceJar v0.4.2 (`270729da`) retrieved all required sessions in the top 15 for 458 of 470 answerable questions (97.45%, and 98.30% at top 20) with **$0 in ingest LLM charges**. The reader answered 432 of 470 answerable questions and 27 of 30 abstention questions correctly.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/charts/s-categories-dark.svg">
  <img src="../assets/charts/s-categories-light.svg" width="960" alt="Accuracy ranged from 80% on preferences to 100% on single-session assistant questions. Retrieval coverage excludes abstention.">
</picture>

## Per-category breakdown (500 questions)

| Category | Qwen3 0.6B (`high`) | Nomic (`medium`) | Delta | All gold @15 | Retrieval misses | Synthesis misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single-session assistant (56) | 100.00% (56/56) | 100.00% (56/56) | +0.00 pp | 100.00% | 0 | 0 |
| Single-session user (64) | 98.44% (63/64) | 98.44% (63/64) | +0.00 pp | 100.00% | 0 | 1 |
| Knowledge update (72) | 93.06% (67/72) | 93.06% (67/72) | +0.00 pp | 98.61% | 1 | 4 |
| Temporal reasoning (127) | 92.91% (118/127) | 87.40% (111/127) | +5.51 pp | 96.85% | 3 | 6 |
| Abstention (30) | 90.00% (27/30) | 90.00% (27/30) | +0.00 pp | — | — | 3 (abs) |
| Multi-session (121) | 85.95% (104/121) | 82.64% (100/121) | +3.31 pp | 95.04% | 5 | 12 |
| Single-session preference (30) | 80.00% (24/30) | 80.00% (24/30) | +0.00 pp | 96.67% | 1 | 5 |
| **Overall (500)** | **91.80% (459/500)** | **89.60% (448/500)** | **+2.20 pp** | **97.45% (458/470)** | **10** | **28 + 3 abs** |

Both 500-question runs used chronological top-15 sessions, `openai/gpt-5-mini`, and the verbatim `openai/gpt-4o-2024-08-06` (`temperature=0`, 100% LLM-judged, zero regex) judge. The paired difference was +2.20 percentage points (23 gains, 12 regressions, exact two-sided McNemar p = 0.0895). Both the embedder and reader reasoning effort changed between these two runs.

## Retrieval controls, latency and error analysis

Of 41 total errors in the Qwen3 run, 10 had incomplete retrieval, 28 had every required session in context, and 3 were abstention misses. Two other questions were answered correctly despite incomplete retrieval. The logs cannot separate prompt packing from reader synthesis inside those 28 errors.

| Configuration | Correct | All gold @15 | Mean search | Eval spend |
| --- | ---: | ---: | ---: | ---: |
| Qwen3 0.6B, GPT-5 mini (`high`, top-15 chrono) | 459/500 (91.80%) | 458/470 (97.45%) | 12.25 ms (p50 12.21 ms) | $6.44 |
| Nomic, GPT-5 mini (`medium`, top-15 chrono) | 448/500 (89.60%) | 453/470 (96.38%) | 11.37 ms warm | $5.59 |
| Nomic, GPT-4o control (`n=100`, top-10 chrono) | 73/100 (73.00%) | 86/94 (91.49%) | 11.35 ms warm | $6.34 |

- **Retrieval baselines (470 answerable):** SpaceJar hybrid with `qwen3-embedding:0.6b` reached 97.45% all-gold @15 (98.30% @20), compared with 96.81% for pure dense `qwen3-embedding:0.6b`, 96.38% for SpaceJar hybrid with `nomic-embed-text`, and 94.47% for pure dense `nomic-embed-text`.
- **Prompt budget and limits:** Mean reader prompt was 39,057 tokens (~66% below ~115k full context), with 1 logged context truncation and 0 of 500 default 16 MiB read refusals.
- **GPT-4o control:** The stratified `n=100` (`seed=42`, 94 answerable + 6 abstention) control scored 73.00% (95% Wilson CI 63.57% to 80.73%) at $0 ingest LLM cost.

## Adapter workflow

```mermaid
flowchart LR
    S["500 conversations<br/>19,195 sessions"] --> I["Lossless local ingest ($0 LLM)<br/>SHA-256 evidence + qwen3-embedding:0.6b"]
    I --> H["SpaceJar v0.4.2 hybrid RRF<br/>12.25 ms mean search"]
    H --> P["First-hit session dedup (top 15)<br/>Chronological order · ~39k tok"]
    P --> R["GPT-5 mini (high)<br/>459/500 (91.80%)"]
```

## Negative ablations and sample variance (`n=100`)

On a stratified 100-question sample (`seed=42`), lossless retrieval outperformed two lossy `gpt-5-nano` (`reasoning=minimal`) summarization strategies by 38 to 47 percentage points because the small model dropped exact details such as service names, speeds and proper nouns on long transcripts.

| Stratified sample (`seed=42`, `n=100`) | Correct | Reported spend |
| --- | ---: | ---: |
| Lossless SpaceJar retrieval | 96/100 (96.00%) | $1.32 eval |
| GPT-5 nano two-tier extraction | 58/100 (58.00%) | $0.78 eval + $0.61 ingest |
| GPT-5 nano map-reduce | 49/100 (49.00%) | $0.49 eval |

The `n=100` lossless sample scored 96.00% (95% Wilson CI 90.16% to 98.43%), whereas the full 500-question run scored 91.80% (CI 89.06% to 93.90%). Only the full 500-question score is reported as the headline result.

## Published context

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/charts/s-ingest-dark.svg">
  <img src="../assets/charts/s-ingest-light.svg" width="960" alt="SpaceJar used local embeddings without a generative ingest model. Published scores differ in aggregation, reader or sample.">
</picture>

[Mastra](https://mastra.ai/research/observational-memory) averages six category scores equally rather than counting questions across the full split. [Zep Table 2](https://arxiv.org/html/2501.13956v1) pairs its 71.2% GPT-4o result with its own 60.2% full-context baseline. These studies provide context only and are not matched head-to-head comparisons. SpaceJar’s GPT-4o control used a stratified sample of 100 questions.

## Files and verification

[Step-by-step audit and rerun runbooks](runbooks.md#runbook-3-re-run-longmemeval-s-and-longmemeval-v2-small) · [Raw reader and judge logs](../results/longmemeval-s/) · [Official upstream submission file](../results/longmemeval-s/lme500_qwen3_full15_gpt5mini_high_official_submission.jsonl) · [Negative ablation summaries](../results/longmemeval-s/ablations/) · [Evaluation harness](../scripts/longmemeval/) · [Local GPU controls and system report](benchmarks.md)

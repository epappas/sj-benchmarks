[SpaceJar](../README.md) / Agent tasks

# ZexueHe/MemoryArena

**MemoryArena tests whether memory actually helps an AI agent finish chained, interdependent tasks rather than answering standalone trivia.** Across 170 paired sessions (1,191 chained tasks per arm) covering all five official environments, SpaceJar reduced peak memory tokens in every cohort, won decisively on Group Travel Planner and Formal Reasoning Math, tied on Physics and Progressive Search (where both arms solved 1/30 chains with GPT-4.1 mini), and trailed on WebShop. The control in every cohort is verbatim upstream `memoryarena_dense_rag` (2,048-token chunking, `top_k=3`) using the same local memory embedder within each pair.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/charts/arena-pairs-dark.svg">
  <img src="../assets/charts/arena-pairs-light.svg" width="960" alt="Peak token reductions range from 4.5% to 65.5%. Average token use increased in Math and WebShop.">
</picture>

| Cohort | Engine | Evaluated | Paired outcome | Average tokens Δ | Peak tokens Δ |
| --- | --- | --- | --- | ---: | ---: |
| Travel | v0.4.3 | First 50/270 groups | +5.34 pp slots (+3.40 pp SPS) | −55.1% | −30.5% |
| Math | v0.4.2 | 40/40 papers | +3.95 pp subtasks | +20.3% | −43.5% |
| Physics | v0.4.2 | 20/20 papers | 15/20 papers each | −1.8% | −4.5% |
| Search | v0.4.3 | First 30/221 chains | 1/30 each (1.89× final recall) | −76.3%* | −65.5% |
| WebShop | v0.4.3 | Stratified 30/150 bundles | −0.0357 reward | +0.7%* | −21.2% |

Δ compares SpaceJar with dense RAG. Averages are means of reported session averages; peaks are maxima. \*Search and WebShop averages count the empty first turn only in the dense arm (details below).

Exact paired tests below are exploratory. Multiple slots, subtasks or items can belong to the same session; use a paired session-level bootstrap for uncertainty about unseen sessions. Do not average these heterogeneous endpoints into a composite score.

## 1. Group Travel Planner (`group_travel_planner`, v0.4.3)

- **Scope and models:** First 50 of 270 groups (340 chained travelers, 1,742 constrained slots per arm); `openai/gpt-4.1-mini` agent; local `qwen3-embedding:0.6b`; deterministic upstream `combine()` + `evaluate()` ($0 judge).
- **Outcomes:** SpaceJar reached **24.00% SPS** and **22.33% constrained slot accuracy (389/1,742)** vs dense RAG **20.60% SPS** and **16.99% (296/1,742)**. Exact paired slot McNemar: `b=204`, `c=111`, **p = 1.79 × 10⁻⁷**. Neither arm completed an entire group with 100% pass rate.
- **Efficiency and graph activity:** Average memory tokens dropped 55.1% (2,176 vs 4,843), peak dropped 30.5% (4,290 vs 6,169), total agent input tokens dropped 30.9% (3.74M vs 5.41M). SpaceJar logged 1,356 entity-graph hits at 270.4 ms mean recall.

## 2. Formal Reasoning Math (`formal_reasoning_math`, v0.4.2)

- **Scope and models:** Full split of 40 of 40 papers (354 chained subtasks, up to 16 steps); `openai/gpt-5-mini` (`reasoning=low`); verbatim `MathEnvironment.judge` on `openai/gpt-4o-2024-08-06` (`temperature=0`); local `qwen3-embedding:0.6b`.
- **Outcomes:** SpaceJar (`sj_v042_stateful_v2`) reached **33.62% micro (119/354)**, 28.06% deep `k >= 5` (55/196), 35.88% macro progress, and 27.50% final-step passrate (11/40) vs dense RAG **29.66% micro (105/354)**, 23.98% deep (47/196), 32.34% progress, and 25.00% passrate (10/40). Exact paired subtask McNemar: `b=29`, `c=15`, **p = 0.0488**.
- **Efficiency:** Peak memory dropped 43.5% (2,827 vs 5,005 tokens) while average memory rose 20.3% (2,137 vs 1,776). Total eval spend was $1.94 vs $2.00; 314/314 queries ran hybrid (0 fallback, 66 symbol hits, 112 background captures, 173.6 ms mean recall).

| Chain depth bucket | Papers | Subtasks | SpaceJar | Dense RAG | Subtask delta |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short (2–6 steps) | 9 | 45 | 42.22% (19/45) | 40.00% (18/45) | +2.22 pp |
| Medium (7–10 steps) | 19 | 157 | 31.21% (49/157) | 27.39% (43/157) | +3.82 pp |
| Deep (11–16 steps) | 12 | 152 | 33.55% (51/152) | 28.95% (44/152) | +4.61 pp |
| **All papers** | **40** | **354** | **33.62% (119/354)** | **29.66% (105/354)** | **+3.95 pp** |

```mermaid
flowchart LR
    API["MemoryArena 2-method API<br/>add_chunk + wrap_user_prompt"] --> CAP["Stateful ### BACKGROUND: capture<br/>($0 LLM)"]
    CAP --> LED["SpaceJar Format-3 ledger<br/>+ LaTeX symbol index"]
    LED --> RRF["3-signal RRF<br/>SJ hybrid + symbols + predecessor"]
    RRF --> OUT["Chronological pack (<= 2,827 max tok)<br/>33.62% vs 29.66% (p = 0.0488)"]
```

- **Stateful API disclosure:** Upstream `run_math.py` passes `### BACKGROUND:` + `### PROBLEM:` to `wrap_user_prompt` and only `subtask + solution` to `add_chunk`. `SpacejarStatefulMemorySystem` obeys this unmodified 2-method interface and records newly observed `### BACKGROUND:` blocks into SpaceJar after wrapping each turn (112 captures across 40 papers, $0 LLM), whereas stateless `memoryarena_dense_rag` indexes only `add_chunk`. This comparison therefore evaluates the full strategies.
- **Query-length note (resolved in v0.4.3):** In v0.4.2, multi-kilobyte prompts (> 4,096 UTF-8 bytes) hit `sj-core`'s lexical query limit and required client truncation in `sj_memory_arena_v2.py`. SpaceJar v0.4.3 (`a247c5de`) handles UTF-8 word-boundary bounding natively in `sjctl recall`.

## 3. Formal Reasoning Physics (`formal_reasoning_phys`, v0.4.2)

- **Scope and models:** Full split of 20 of 20 papers (86 chained subtasks); `gpt-6.3-astra` (`reasoning=low`) agent and judge; local `nomic-embed-text`.
- **Outcomes:** Four-way paper passrate tie at **75.00% (15/20)** across SpaceJar (`sj_v042_hybrid`), BM25, dense RAG and long context. Subtask micro accuracy was lower for SpaceJar than dense RAG: **66.28% (57/86)** vs **70.93% (61/86)** (McNemar p = 0.2891; average progress 71.88% vs 72.85%).
- **Efficiency:** Lowest token footprint among the four systems (758.7 average, 2,588 peak vs 772.2 average, 2,711 peak for dense RAG) at 88.98 ms mean recall.

## 4. Progressive Search (`progressive_search`, v0.4.3)

- **Scope and models:** First 30 of 221 chains (201 subqueries + 30 final queries per arm) over the full 100,195-document FAISS index; `openai/gpt-4.1-mini` agent; verbatim `GRADER_TEMPLATE` on `openai/gpt-4.1`; local `qwen3-embedding:0.6b`.
- **Outcomes:** Both arms operated near the floor at **3.33% final accuracy (1/30 each; `b=1`, `c=1`, p = 1.0)**. SpaceJar achieved **2.86% final document recall** vs **1.51%** for dense RAG (1.89×) and 10.95% vs 10.06% chain recall, which did not translate into higher final accuracy with GPT-4.1 mini.
- **Efficiency:** Average memory dropped 76.3%\* (899 vs 3,800 tokens), peak dropped 65.5% (2,129 vs 6,170), and total agent input tokens fell 24.6% (4.02M vs 5.33M), with 244 1-hop and 108 2-hop graph hits.

## 5. Bundled Shopping / WebShop (`bundled_shopping`, v0.4.3)

- **Scope and models:** Stratified 30 of 150 bundles (6 bundles / 36 items per category across 5 categories = 180 items per arm) over the full 1,181,436-product Lucene index; `openai/gpt-4.1-mini` agent; upstream `compute_reward_for_step` (deterministic + `gpt-4.1-mini` attribute judge); local `qwen3-embedding:0.6b`.
- **Outcomes:** Dense RAG led SpaceJar on mean official LLM reward (**0.3130 vs 0.2773**, Δ = −0.0357; deterministic reward 0.2557 vs 0.2237; purchased items 177/180 vs 173/180). SpaceJar won 33 item pairs and lost 52 (paired sign test p = 0.0503, testing win direction). Full-1.0 item counts were 14/180 vs 15/180 (McNemar `b=6`, `c=7`, p = 1.0). Peak memory fell 21.2% (4,339 vs 5,506 tokens).

| Category (36 items each) | SpaceJar LLM (det) | Dense RAG LLM (det) | Full 1.0 (SJ vs RAG) |
| --- | ---: | ---: | ---: |
| Grocery | 0.3000 (0.2621) | 0.2623 (0.2088) | 5 vs 2 |
| Beauty | 0.3144 (0.2389) | 0.3349 (0.2445) | 4 vs 3 |
| Electronics | 0.2664 (0.2093) | 0.3300 (0.2620) | 1 vs 1 |
| Home | 0.2487 (0.1945) | 0.2658 (0.2219) | 1 vs 1 |
| Baking | 0.2568 (0.2137) | 0.3718 (0.3412) | 3 vs 8 |
| **All 5 categories (180)** | **0.2773 (0.2237)** | **0.3130 (0.2557)** | **14 vs 15** |

- **Telemetry-supported hypothesis (unmodified run published):** Upstream `run_shopping.py` logs one memory entry per browser step (`Done: False` search and product pages followed by `Done: True` checkout receipts that omit full product specifications). Telemetry shows that `spacejar_ma_server.py`'s generic 1,400-character cap on non-terminal (`Done: False`) pages clipped product specification pages before checkout, and generic capitalized-word matching generated 1,736 boilerplate graph hits across 150 recalls. Both are plausible causes to test in a controlled ablation; the unmodified run is published as measured.

## Telemetry and dataset redactions

- **Asymmetric empty-turn average counting (\*):** In `progressive_search` and `bundled_shopping` (where memory starts empty before step 1), `SpaceJarArenaMemory` excluded the ~7-token empty step-1 wrapper from `avg_memory_tokens` whereas `VerbatimRAGMemory` included it. On WebShop, SpaceJar’s 3,450 average over 5 non-empty steps compared with dense RAG’s 3,424 over 6 steps corresponds to ~4,108 tokens for dense RAG over those same 5 non-empty steps. Both reported averages are shown verbatim above.
- **Public record redactions:** Because `ZexueHe/memoryarena` lists `license: Unspecified` on HuggingFace and `Tevatron/browsecomp-plus` carries a benchmark canary against publishing plaintext queries or answers online, `results/memoryarena/*_public.jsonl` omits verbatim `query`, `ground_truth`, `memory_context`, judge `reasoning`, `extracted_final_answer`, product titles and ASIN strings while preserving every task ID, score, recall, token count, latency and `memory_stats` field verbatim against HuggingFace commit `da1a37c8b19280e18627ca01cf368195a5e1d92e`.

## Files and verification

[Step-by-step MemoryArena rerun runbook](runbooks.md#runbook-4-re-run-zexuehememoryarena-all-5-environments) · [Public redacted receipts](../results/memoryarena/) · [Paired runners and FastAPI memory servers](../scripts/memoryarena/) · [Reproducibility and pins](reproducibility.md)

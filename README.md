# SpaceJar — Public Benchmark Suite, Verified Receipts & Prebuilt Binaries

**Evaluated Engine:** SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`, LongMemEval-V2 Small & MemoryArena Travel / Search / WebShop) & `v0.4.2` (`270729da54d2c2a1da30f01a261fef2917d7dddd`, LongMemEval-S & MemoryArena Formal Reasoning)
**Prebuilt Evaluation Binaries:** SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`, Apache-2.0 — see [Releases](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3))
**Scope:** Local-first grounded graph & memory store (Store Format 3 / Codec 5, single local directory, zero background daemon required for local CLI/MCP use, 100% SHA-256 byte-exact evidence provenance).
**Companion Full Report:** [docs/benchmarks.md](docs/benchmarks.md) (C1–C8 capability matrix across 9 self-hosted systems, `100k × 1,536d` exact vector scale, `2WikiMultiHopQA` `12,576` Qs, QEMU/KVM + LazyFS crash durability, and Agent DX).

> **Version & Source Scope Note:** `LongMemEval-V2 (Small)` (`451 / 451`, `+8.3175` LAFS Gain) and the 3 newly added `ZexueHe/MemoryArena` environments (`group_travel_planner`, `progressive_search`, `bundled_shopping`) were evaluated directly on shipped `v0.4.3` (`a247c5de`). Earlier canonical `LongMemEval-S` and `ZexueHe/MemoryArena` `formal_reasoning_{math,phys}` receipts in `results/` were executed on unmodified shipped `v0.4.2` (`270729da`); `v0.4.3` preserves the identical core storage, indexing, and retrieval engine while adding native `<= 4,096`-byte UTF-8 word-boundary lexical bounding and punctuation-only hybrid recall inside `sjctl recall`. The SpaceJar engine source repository remains private while this public companion repository provides full raw receipts, evaluation harnesses, SHA-256 manifests, and prebuilt Linux binaries for independent verification.

---

## 1. Headline Leaderboard Scorecard (`v0.4.3` & `v0.4.2`)

| Benchmark | Split & Scope | Agent / Reader & Judge | SpaceJar Result | Primary Comparison | Cost, Latency & Significance |
| --- | --- | --- | --- | --- | --- |
| **LongMemEval-V2 (Small)** (`v0.4.3`, Official Harness) | **`451 / 451`** (`240` web + `211` enterprise, `200` shared trajectories, 2 operating points) | Unmodified `qwen/qwen3.5-9b` (`reasoning=medium`, `temp=0.6`, `top_p=0.95`, `top_k=20`, `20k` max tok) / `openai/gpt-5.2` (`medium`) | **`fast`: `57.87%` @ `0.436s`** (p50 `0.220s` web / `0.225s` ent); **`verified`: `67.63%` @ `10.832s`** (`78.12%` abs); **Official 2-Point LAFS Gain = `+8.3175`** (`64.0823` vs `55.7648` ref) | **`2.95×`** higher LAFS Gain than `#1` `AgentRunbook-C v2 Online` (`+2.823`, live leaderboard as of `2026-12-29`); `7.6×` `Perpetual Recall V3` (`+1.096`); `25.8×` `OPS-Agentic-Memory-v1` (`+0.322`); knocks `AgentRunbook-R` (`58.6% @ 26.9s`) off the Pareto frontier | **`$0.00` ingest API** (local `qwen3-embedding:4b` + `qwen3.5:9b` notes); `$1.74` OP1 + `$2.71` OP2 eval spend; `0/902` truncated (`0/902` empty in full release archive); passes `tests/test_query_privacy.py` (`7/7`) and official `step_1` + `step_2` validators |
| **LongMemEval-S** (Canonical Full) | **`500 / 500`** (`470` answerable + `30` abstention) | `openai/gpt-5-mini` (`reasoning=high`, chrono top-15) / verbatim `openai/gpt-4o-2024-08-06` (`temp=0`, 100% LLM-judged, zero regex) | **`91.80%`** (`459/500`, 95% Wilson CI `[89.06%, 93.90%]`); **`97.45%`** all-gold `@15` (`98.30%` `@20`) | vs SJ `v0.4.2` `nomic` `89.60%` (`448/500`, `gpt-5-mini`); vs published `Mastra OM` `94.87%` (`gpt-5-mini`, heavy ingest LLM — within `3.07 pp` at `$0` ingest LLM) | **`$0.00` ingest LLM** (local `qwen3-embedding:0.6b`); **`$6.44`** eval spend; **`12.25 ms`** mean / **`12.21 ms`** p50 search; `0/500` 16 MiB refusals; `39,057` mean prompt tok (`~66%` below ~115k full-context); paired McNemar vs `nomic` `+2.20 pp` (`b=23/c=12`, two-sided `p=0.0895`) |
| **LongMemEval-S** (`gpt-4o` Reader Control) | Stratified `n = 100` (`seed=42`, `94` ans + `6` abs) | `openai/gpt-4o-2024-08-06` (`temp=0`, chrono top-10, `nomic-embed-text`) / verbatim `openai/gpt-4o-2024-08-06` judge | **`73.00%`** (`73/100`, 95% Wilson CI `[63.57%, 80.73%]`) | vs published `gpt-4o` Full-Context `60.6%`, `Zep` `71.2%` (`gpt-4o`), and `Mastra OM` `84.23%` (`gpt-4o`, heavy ingest LLM) | **`$0.00` ingest LLM**; `$6.34` eval spend; `11.35 ms` warm search |
| **ZexueHe/MemoryArena** (`formal_reasoning_math`, `v0.4.2`) | **`40 / 40` papers**, **`354` chained subtasks** (up to `16` steps) | `openai/gpt-5-mini` (`reasoning=low`) / verbatim `MathEnvironment.judge` on `openai/gpt-4o-2024-08-06` (`temp=0`) | **`33.62%`** micro (`119/354`), **`28.06%`** deep `k>=5`, **`35.88%`** macro progress, **`27.50%`** paper passrate (`11/40`) | vs verbatim `memoryarena_dense_rag` (identical `qwen3-embedding:0.6b`, `top_k=3`): `29.66%` micro (`105/354`), `23.98%` deep `k>=5`, `32.34%` progress, `25.00%` passrate (`10/40`) | **`+3.95 pp` micro (`14/354`) — exact paired McNemar `p = 0.0488`** (`b=29/c=15`); **`-43.5%` peak memory** (`2,827` vs `5,005` max tok); cheaper (`$1.94` vs `$2.00`); `314/314` hybrid (`0` fallback), `173.6 ms` mean recall |
| **ZexueHe/MemoryArena** (`group_travel_planner`, `v0.4.3`) | **`50` paired groups**, **`340` chained travelers**, **`1,742` constrained slots/arm** | `openai/gpt-4.1-mini` / official deterministic `combine()` + `evaluate()` (`$0` judge) | **`24.00%` `SPS`**, **`22.33%`** constrained slot micro (`389/1,742`) | vs verbatim `memoryarena_dense_rag` (identical `qwen3-embedding:0.6b`): `20.60%` `SPS`, `16.99%` slot micro (`296/1,742`) | **`+3.40 pp` `SPS` / `+5.34 pp` slots — exact paired McNemar `p = 1.79×10⁻⁷`** (`b=204/c=111`); **`-55.1%` avg / `-30.5%` peak memory** (`2,176`/`4,290` vs `4,843`/`6,169` tok); **`-30.9%` agent input tok**; `1,356` entity-graph hits, `270.4 ms` mean recall |
| **ZexueHe/MemoryArena** (`progressive_search`, `v0.4.3`) | **`30` paired chains**, **`201` subqueries + `30` final/arm** (`100,195`-doc FAISS) | `openai/gpt-4.1-mini` / verbatim `GRADER_TEMPLATE` on `openai/gpt-4.1` | `3.33%` final acc (`1/30`), **`2.86%`** final doc recall (`10.95%` chain recall) | vs verbatim `memoryarena_dense_rag`: `3.33%` acc (`1/30`), `1.51%` final recall (`10.06%` chain recall) | Accuracy tie (`b=1/c=1`, `p = 1.0`, mini-model floor); **`1.89×` higher final doc recall**; **`-76.3%` avg / `-65.5%` peak memory** (`899`/`2,129` vs `3,800`/`6,170` tok); **`-24.6%` agent input tok**; `244` 1-hop + `108` 2-hop graph hits |
| **ZexueHe/MemoryArena** (`bundled_shopping` / WebShop, `v0.4.3`) | **`30` paired bundles**, **`180` chained purchases/arm** (`6/cat × 5` cats, `1.18M` products) | `openai/gpt-4.1-mini` / official `compute_reward_for_step` (det + `gpt-4.1-mini` attr judge) | `0.2773` avg LLM reward (`0.2237` det), `7.78%` full-`1.0` (`14/180`), `96.11%` purchased | vs verbatim `memoryarena_dense_rag`: **`0.3130`** avg LLM reward (`0.2557` det), `8.33%` full-`1.0` (`15/180`), `98.33%` purchased | Dense RAG ahead `-0.0357` avg reward (paired sign `p = 0.0503`; full-`1.0` McNemar `p = 1.0`, `b=6/c=7`; SJ wins `grocery` `0.3000` vs `0.2623`); **`-21.2%` peak memory** (`4,339` vs `5,506` tok); see §6 item 4 for root-cause disclosure |
| **ZexueHe/MemoryArena** (`formal_reasoning_phys`, `v0.4.2`) | **`20 / 20` papers**, **`86` chained subtasks** | `gpt-6.3-astra` (`reasoning=low`) / verbatim `MathEnvironment.judge` on `gpt-6.3-astra` | **`75.00%`** paper passrate (`15/20`), `71.88%` avg progress, `66.28%` micro (`57/86`) | 4-way passrate tie with verbatim `memoryarena_bm25`, `memoryarena_dense_rag` (`72.85%` progress), and `memoryarena_long_context` (`75.0%` passrate each, `70.93%–72.09%` micro, `p >= 0.2668`) | Lowest token footprint (`758.7` avg / `2,588` max tok), `88.98 ms` mean recall (`nomic-embed-text`) |
| **Core Epistemic & Storage Baseline** | 9 self-hosted systems + `100k × 1,536d` + `2Wiki` `12,576` Qs + QEMU/KVM + LazyFS | Deterministic `sj-eval` suites & QEMU/KVM + LazyFS | **7 PASS / 1 CAVEAT / 0 FAIL** C1–C8; `11.08 ms` `100k` exact scan; `84.76%` `2Wiki` All@10; `18/18` KVM + `22/22` LazyFS cuts; `3,011 B` 2-tool `--toolset agent` MCP (`<= 3,072 B`, live-verified on `v0.4.2` & `v0.4.3`) | See [docs/benchmarks.md](docs/benchmarks.md) for full competitive tables | Zero CUDA `DT_NEEDED` in CPU `sjctl`/`sjd`; fail-closed Linux `fstatfs` guard |

---

## 2. Quickstart: Independently Verify Every Published Number

No API keys or third-party Python packages are required to audit the committed raw prediction/verdict logs and SHA-256 digests:

```sh
git clone https://github.com/epappas/sj-benchmarks.git
cd sj-benchmarks
sha256sum -c SHA256SUMS.results
python3 scripts/verify_results.py
```

`scripts/verify_results.py` independently recomputes from the committed receipt files (`results/longmemeval-v2-small/` aggregated JSONs and `results/{longmemeval-s,memoryarena}/` raw JSONLs; full `902`-row LME-V2 `per_question.jsonl` logs are attached to [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3)):
- Full `451/451` **LongMemEval-V2 (Small)** (`v0.4.3`) weighted domain metrics (`fast` `57.87% @ 0.436s`, `verified` `67.63% @ 10.832s`), all 4 categories, `Non-Abs`/`Abs`, shared haystack parity, zero truncation, single-point LAFS gains, and the exact 2-point log-latency **LAFS** integral (`64.0823` vs `55.7648` reference -> **`+8.3175` LAFS Gain**)
- Full `500/500` LongMemEval-S accuracy (`459/500 = 91.80%`), Wilson 95% CI, per-category breakdown, `97.45%` all-gold `@15`, and exact paired McNemar vs Option A `nomic` (`448/500 = 89.60%`, `b=23/c=12`, `p = 0.0895`)
- `gpt-4o` reader control (`n = 100`, `73/100 = 73.00%`) and negative `gpt-5-nano` ablations (`58.00%`, `49.00%`)
- Full `40/40` `ZexueHe/MemoryArena` `formal_reasoning_math` (`33.62%` vs `29.66%`, `p = 0.0488`), `20/20` `formal_reasoning_phys` (`75.00%` 4-way tie), plus `v0.4.3` paired cohorts across all 3 remaining environments: `group_travel_planner` (`50` groups / `340` travelers / `1,742` slots: **`24.00%` vs `20.60%` `SPS`**, **`p = 1.79×10⁻⁷`**), `progressive_search` (`30` chains / `201` subqueries: `3.33%` tie, `1.89×` final recall, **`-76.3%` avg mem tok**), and `bundled_shopping` / WebShop (`30` bundles / `180` items: `0.2773` vs `0.3130` avg LLM reward, sign `p = 0.0503`, **`-21.2%` peak mem tok**)

An official `xiaowu0162/LongMemEval`-format prediction file (`{"question_id": ..., "hypothesis": ...}`) is also included at [`results/longmemeval-s/lme500_qwen3_full15_gpt5mini_high_official_submission.jsonl`](results/longmemeval-s/lme500_qwen3_full15_gpt5mini_high_official_submission.jsonl) for direct grading with upstream `evaluate_qa.py`.

---

## 3. Prebuilt `v0.4.3` Evaluation Binaries (Linux x86-64 CPU & ARM64 GPU)

Prebuilt Apache-2.0 binaries for `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`, built in `rust:1.97.0-bookworm`, `glibc 2.36`, zero link-time CUDA `DT_NEEDED`) are attached to [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3):

| Asset | Target | Size (B) | SHA-256 |
| --- | --- | ---: | --- |
| `sj-0.4.3-x86_64-unknown-linux-gnu.tar.gz` | Linux `x86_64` CPU (`sjctl`, `sjd`, `LICENSE`, `BUILD-INFO`) | `46,005,983` | `b8412f333dbe408b0d748beb3c60323045ed2b17f36cee522969388d862396ef` |
| `SHA256SUMS` | Checksum for x86-64 CPU tarball | `107` | Matches tarball above |
| `sj-gpu-0.4.3-aarch64-unknown-linux-gnu.tar.gz` | Linux `aarch64` GPU (`sjctl`, `sjd-gpu`, `sj-cugraph-worker`, profiles, `LICENSE`, `BUILD-INFO`) | `44,537,405` | `a08fcec4fe643fd0229da80e036476932baa4314f67bbc58e6010477bfd8f3c4` |
| `SHA256SUMS.gpu` | Checksum for ARM64 GPU tarball | `112` | Matches tarball above |
| `sj-0.4.2-public-benchmark-results.tar.gz` | Deterministic archive of `v0.4.2` `LongMemEval-S` & `MemoryArena` receipts | see `SHA256SUMS.benchmarks` | Verified in release `SHA256SUMS.benchmarks` |
| `sj-0.4.3-longmemeval-v2-small-submission.tar.gz` | Official validated 2-point `LongMemEval-V2 Small` submission tarball (`spacejar_v043.tar.gz` renamed for release; includes all `902` raw `per_question.jsonl` rows, `run_args.json`, `runtime_inputs/`, `SYSTEM_DESCRIPTION.md`, `spacejar_memory.py`) | `27 MB` | Verified in release `SHA256SUMS.lmev2` |

### Download, Verify & Run on Linux x86-64

```sh
mkdir -p ~/sj-eval-v0.4.3 && cd ~/sj-eval-v0.4.3
curl -fsSLO https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3/sj-0.4.3-x86_64-unknown-linux-gnu.tar.gz
curl -fsSLO https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3/SHA256SUMS
sha256sum -c SHA256SUMS
tar -xzf sj-0.4.3-x86_64-unknown-linux-gnu.tar.gz
./sj-0.4.3-x86_64-unknown-linux-gnu/sjctl help
```

To re-run the MemoryArena `formal_reasoning_math` head-to-head with `sjctl` + Ollama (`qwen3-embedding:0.6b`) + OpenRouter (`OPENROUTER_API_KEY`):

```sh
pip install -r requirements.txt
export OPENROUTER_API_KEY="your-key"
python3 scripts/memoryarena/memoryarena_server.py \
  --sjctl ~/sj-eval-v0.4.3/sj-0.4.3-x86_64-unknown-linux-gnu/sjctl \
  --port 18421
# In a second terminal (pass the official ZexueHe/memoryarena formal_reasoning_math test JSON):
python3 scripts/memoryarena/run_memoryarena.py \
  --dataset /path/to/formal_reasoning_math_test.json \
  --out-dir ./out-math40 \
  --arms sj_v042_stateful_v2 memoryarena_dense_rag
```

---

## 4. Architecture Evaluated

```mermaid
flowchart TD
    subgraph CORE["Unmodified SpaceJar Binary (v0.4.2 270729da / v0.4.3 a247c5de)"]
        EVID["Content-Addressed Evidence Store (SHA-256 Verbatim Bytes)"]
        LEDGER["Append-Only Format-3 Claim & Structural Graph Ledger"]
        BM25["Native Tantivy BM25 Index"]
        VEC["Replaceable Vector Index (qwen3-embedding 0.6b/4b, $0 local)"]
        HYB["Deterministic Hybrid RRF + Graph Traversal (sjd / sjd-gpu)"]
        EVID --> LEDGER
        BM25 --> HYB
        VEC --> HYB
    end

    subgraph LMEV2["LongMemEval-V2 Small (451/451 UI Agent Memory, v0.4.3)"]
        V1["Trajectory Graph Ingest (State/Page/Note + NEXT_STATE/AT_URL)"] --> LEDGER
        V1 --> VEC
        HYB --> V2["OP1 fast (0.436s): 57.87% | OP2 verified (10.832s): 67.63%"]
        V2 --> V3["Official 2-Point LAFS Gain = +8.3175 (2.95x vs #1)"]
    end

    subgraph LME["LongMemEval-S (500/500 Conversational Memory, v0.4.2)"]
        L1["Lossless Zero-LLM Session Ingest ($0)"] --> LEDGER
        L1 --> VEC
        HYB --> L2["Strict Per-Session First-Hit Dedup (Top-15)"]
        L2 --> L3["Chronological Order + Balanced Prompt (~39k tok)"]
        L3 --> L4["openai/gpt-5-mini (high) -> 91.80% (459/500)"]
    end

    subgraph MA["MemoryArena formal_reasoning_math (40/40 Papers, 354 Subtasks, v0.4.2)"]
        M1["Official 2-Method API: add_chunk + wrap_user_prompt"] --> M2["Stateful Background Capture + Distillation ($0 LLM)"]
        M2 --> LEDGER
        M2 --> SYM["LaTeX & Proof Symbol Index (eqref, ref, label, Assumption, Lemma, Eq)"]
        HYB --> M3["3-Signal RRF: SJ Hybrid + Exact Symbols + Predecessor Anchor"]
        SYM --> M3
        M3 --> M4["Chronological Budget (<=2,827 max tok) -> 33.62% (p=0.0488)"]
    end
```

---

## 5. Detailed Results

### 5.1 LongMemEval-S (`500 / 500`, Official `openai/gpt-4o-2024-08-06` `temp=0` Judge)

| Category | `qwen3-embedding:0.6b` (`v0.4.2`) | `nomic-embed-text` (`v0.4.2` Opt A) | Delta | SJ All-Gold `@15` | Retrieval Misses | Synthesis Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `single-session-assistant` (`56`) | **`100.00%`** (`56/56`) | `100.00%` (`56/56`) | `+0.00 pp` | `100.00%` | `0` | `0` |
| `single-session-user` (`64`) | **`98.44%`** (`63/64`) | `98.44%` (`63/64`) | `+0.00 pp` | `100.00%` | `0` | `1` |
| `knowledge-update` (`72`) | **`93.06%`** (`67/72`) | `93.06%` (`67/72`) | `+0.00 pp` | `98.61%` | `1` | `4` |
| `temporal-reasoning` (`127`) | **`92.91%`** (`118/127`) | `87.40%` (`111/127`) | **`+5.51 pp`** | `96.85%` | `3` | `6` |
| `abstention` (`30`, 100% LLM-judged) | **`90.00%`** (`27/30`) | `90.00%` (`27/30`) | `+0.00 pp` | — | — | `3` (abs) |
| `multi-session` (`121`) | **`85.95%`** (`104/121`) | `82.64%` (`100/121`) | **`+3.31 pp`** | `95.04%` | `5` | `12` |
| `single-session-preference` (`30`) | **`80.00%`** (`24/30`) | `80.00%` (`24/30`) | `+0.00 pp` | `96.67%` | `1` | `5` |
| **Overall (`500 / 500`)** | **`91.80%`** (`459/500`) | `89.60%` (`448/500`) | **`+2.20 pp`** | **`97.45%`** (`458/470`) | **`10`** (`2.0%`) | **`28`** + `3` abs |

- **Retrieval vs pure dense (`470` answerable):** Shipped SJ `v0.4.2` hybrid + `qwen3-embedding:0.6b` reached **`97.45%` `@15`** (`458/470`) and **`98.30%` `@20`** (`462/470`), outperforming pure dense `qwen3-embedding:0.6b` (`96.81%` `@15`), pure dense `nomic-embed-text` (`94.47%` `@15`), and SJ `v0.4.2` hybrid `nomic-embed-text` (`96.38%` `@15`, `453/470`).
- **Error X-Ray:** Only **`10 / 500` questions (`2.0%`; `10 / 41` misses)** lacked a gold session in top-15; **`28 / 41` misses (`68.3%`)** had every gold session present in context (`gpt-5-mini` synthesis misses), plus `3 / 41` abstention misses.

### 5.2 `ZexueHe/MemoryArena` — All 5 Environments Head-to-Head (`SpaceJar` vs Verbatim `memoryarena_dense_rag`)

All 5 official `ZexueHe/MemoryArena` environments (`170` paired sessions / `1,191` chained tasks per arm: `340` travelers + `354` math + `86` phys + `201` search subqueries + `30` final search + `180` shopping items) were evaluated head-to-head against verbatim upstream `memoryarena_dense_rag` (`2048`-token chunking, `top_k=3`, identical local `qwen3-embedding:0.6b` embedder except `formal_reasoning_phys` on `nomic-embed-text`). Unified `v0.4.3` FastAPI memory server & paired runners (requiring `MEMORYARENA_REPO` pointing to an upstream `ZexueHe/MemoryArena` checkout with its environment dependencies such as `faiss-cpu` and `pyserini`): [`scripts/memoryarena/spacejar_ma_server.py`](scripts/memoryarena/spacejar_ma_server.py), [`run_travel_paired.py`](scripts/memoryarena/run_travel_paired.py), [`run_search_paired.py`](scripts/memoryarena/run_search_paired.py), [`run_shopping_paired.py`](scripts/memoryarena/run_shopping_paired.py).

| Environment | Paired Cohort | Primary Metric | SpaceJar | Dense RAG | Paired `p` | Peak Mem Tok (Delta) |
| --- | --- | --- | ---: | ---: | --- | ---: |
| **`group_travel_planner`** (`v0.4.3`) | `50` groups (`340` travelers, `1,742` slots) | `SPS` / Slot Micro | **`24.00%`** (`22.33%`) | `20.60%` (`16.99%`) | **`p = 1.79×10⁻⁷`** (`b=204/c=111`) | **`4,290`** vs `6,169` (**`-30.5%`**) |
| **`formal_reasoning_math`** (`v0.4.2`) | `40/40` papers (`354` subtasks) | Micro / Deep `k>=5` | **`33.62%`** (`28.06%`) | `29.66%` (`23.98%`) | **`p = 0.0488`** (`b=29/c=15`) | **`2,827`** vs `5,005` (**`-43.5%`**) |
| **`formal_reasoning_phys`** (`v0.4.2`) | `20/20` papers (`86` subtasks) | Paper Pass / Micro | `75.00%` (`66.28%`) | `75.00%` (`70.93%`) | `p = 0.2891` micro / `p = 1.0` pass (tie) | **`2,588`** (`759` avg, lowest) |
| **`progressive_search`** (`v0.4.3`) | `30` chains (`201` subqs + `30` final) | Final Acc / Final Recall | `3.33%` (**`2.86%`**) | `3.33%` (`1.51%`) | `p = 1.0` (`b=1/c=1`, floor) | **`2,129`** vs `6,170` (**`-65.5%`**) |
| **`bundled_shopping`** (`v0.4.3`) | `30` bundles (`180` items, `5` cats) | Avg LLM Reward / Full `1.0` | `0.2773` (`7.78%`) | **`0.3130`** (`8.33%`) | sign `p = 0.0503` (full `p = 1.0`) | **`4,339`** vs `5,506` (**`-21.2%`**) |

**`formal_reasoning_math` Chain-Depth Breakdown (`40 / 40` Papers, `354` Subtasks):**

| Chain Depth Bucket | Papers | Subtasks | `sj_v042_stateful_v2` | `memoryarena_dense_rag` | Subtask Delta |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short (`2–6` steps) | `9` | `45` | **`42.22%`** (`19/45`, `3` pass) | `40.00%` (`18/45`, `2` pass) | `+2.22 pp` |
| Medium (`7–10` steps) | `19` | `157` | **`31.21%`** (`49/157`, `4` pass) | `27.39%` (`43/157`, `5` pass) | `+3.82 pp` |
| **Deep (`11–16` steps)** | **`12`** | **`152`** | **`33.55%`** (`51/152`, `4` pass) | `28.95%` (`44/152`, `3` pass) | **`+4.61 pp`** |
| **All Papers (`2–16` steps)** | **`40`** | **`354`** | **`33.62%`** (`119/354`, `11` pass) | `29.66%` (`105/354`, `10` pass) | **`+3.95 pp` (`p = 0.0488`)** |

**`bundled_shopping` (WebShop) Per-Category Breakdown (`30` Bundles, `6` Bundles / `36` Items per Category):**

| Category | SpaceJar Avg LLM Reward (`det`) | Dense RAG Avg LLM Reward (`det`) | SJ Full `1.0` vs RAG Full `1.0` |
| --- | ---: | ---: | ---: |
| `grocery` | **`0.3000`** (`0.2621`) | `0.2623` (`0.2088`) | **`5`** vs `2` |
| `beauty` | `0.3144` (`0.2389`) | **`0.3349`** (`0.2445`) | **`4`** vs `3` |
| `electronics` | `0.2664` (`0.2093`) | **`0.3300`** (`0.2620`) | `1` vs `1` |
| `home` | `0.2487` (`0.1945`) | **`0.2658`** (`0.2219`) | `1` vs `1` |
| `baking` | `0.2568` (`0.2137`) | **`0.3718`** (`0.3412`) | `3` vs **`8`** |
| **All 5 Categories (`180` items)** | `0.2773` (`0.2237`) | **`0.3130`** (`0.2557`) | `14` vs `15` (`p = 1.0`) |

### 5.3 `xiaowu0162/LongMemEval-V2` Small (`451 / 451`, SpaceJar `v0.4.3`, Unmodified Official Harness)

Evaluated over ONE shared persisted SpaceJar Format-3 store per domain (`web`: `100` trajs / `1,737` states / `237` notes / `144` pages; `enterprise`: `100` trajs / `3,358` states / `260` notes / `426` pages; local `qwen3-embedding:4b` `2560d` + local `qwen3.5:9b` JSON-constrained note distillation, `$0.00` ingest API spend). Both operating points ran unmodified `evaluation/harness.py` (`qwen/qwen3.5-9b` official reader, `openai/gpt-5.2` official judge) and passed `tests/test_query_privacy.py` (`7/7`) and both official leaderboard validators (`step_1` + `step_2`). Full single-file backend: [`scripts/longmemeval-v2/spacejar_memory.py`](scripts/longmemeval-v2/spacejar_memory.py); full system card with exact `--memory-config-path` parameter overrides for both operating points: [`results/longmemeval-v2-small/SYSTEM_DESCRIPTION.md`](results/longmemeval-v2-small/SYSTEM_DESCRIPTION.md); official validated submission archive (`spacejar_v043.tar.gz`, published on [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3) as `sj-0.4.3-longmemeval-v2-small-submission.tar.gz` with checksum in `SHA256SUMS.lmev2`, containing all `902` raw `per_question.jsonl` logs, `run_args.json`, and `runtime_inputs/`).

| Operating Point | Overall (`n=451`) | Web (`n=240`) | Enterprise (`n=211`) | Non-Abs | Abs (Flawed-Premise) | Static | Dynamic | Procedure | Gotchas | Avg Latency (Web / Ent p50) | Single-Point LAFS Gain |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`fast`** (zero text-query LLM) | **`57.87%`** | `65.42%` | `49.29%` | `64.09%` | `42.19%` | `55.56%` | `59.06%` | `65.09%` | `41.38%` | **`0.436s`** (`0.220s` / `0.225s`) | **`+4.2696`** |
| **`verified`** (`qwen3.5-flash` planner + audit) | **`67.63%`** | `72.50%` | `62.09%` | `63.47%` | **`78.12%`** | **`73.02%`** | **`66.93%`** | **`66.98%`** | `37.93%` | **`10.832s`** (`10.313s` / `11.474s`) | **`+5.2276`** |
| **Combined 2-Point Frontier (`fast` + `verified`)** | — | — | — | — | — | — | — | — | — | `0.436s` & `10.832s` | **`+8.3175`** (`64.0823` vs `55.7648` ref) |

---

## 6. Honest Disclosures, Negative Ablations & Licensing

1. **Negative `gpt-5-nano` ablations (`n = 100` stratified `seed=42`):** Lossy small-LLM extraction hurt severely compared to lossless SJ retrieval (`96.00%` on `n = 100`, `$1.32` eval): blind Two-Tier `gpt-5-nano` claim ingest scored **`58.00%`** (`$0.78` reader/judge eval in JSON + `$0.61` `gpt-5-nano` ingest extraction = `$1.39` total) and query-time `gpt-5-nano` Map-Reduce scored **`49.00%`** (`$0.49`) because `gpt-5-nano` (`reasoning=minimal`) dropped exact needles (`Spotify`, `500 Mbps`, `Sophia`) on long transcripts. Lossless SJ retrieval (`$0` ingest LLM) outperformed both by `+38` to `+47 pp`. Raw summaries are committed in [`results/longmemeval-s/ablations/`](results/longmemeval-s/ablations/).
2. **Sample variance disclosure (`n = 100` vs `n = 500`):** The `n = 100` stratified validation run scored `96.00%` (CI `[90.16%, 98.43%]`); full `500/500` scored **`91.80%`** (CI `[89.06%, 93.90%]`). Only the full `500/500` figure (`91.80%`) is reported as SpaceJar's canonical LongMemEval-S headline.
3. **MemoryArena 5-environment split scope & sample bounds:** We evaluated **100% of `formal_reasoning_math` (`40/40` papers, `354` subtasks)** and **100% of `formal_reasoning_phys` (`20/20` papers, `86` subtasks)**, plus paired head-to-head subsets of the 3 remaining environments using consistent `openai/gpt-4.1-mini` agents: `group_travel_planner` (first `50 / 270` groups, `340` travelers, `1,742` constrained slots/arm), `progressive_search` (first `30 / 221` chains, `201` subqueries + `30` final/arm over the full `100,195`-doc FAISS index), and `bundled_shopping` (stratified `30 / 150` bundles = `6/cat × 5` categories, `180` items/arm over the full `1,181,436`-product Lucene index). On `progressive_search`, `openai/gpt-4.1-mini` operates near the BrowseComp-Plus floor (`1/30 = 3.33%` on both arms), so accuracy is uninformative there while final doc recall (`2.86%` vs `1.51%`) and memory efficiency (`-76.3%` avg / `-65.5%` peak tok) show clear separation.
4. **WebShop (`bundled_shopping`) negative delta root cause:** On `bundled_shopping`, verbatim `memoryarena_dense_rag` led SpaceJar `v0.4.3` on average official LLM reward (`0.3130` vs `0.2773`, paired sign `p = 0.0503`; full-`1.0` McNemar `p = 1.0`, `14` vs `15`). Telemetry diagnoses the exact cause: upstream `run_shopping.py` writes one memory entry per browser action (`Done: False` search/product pages followed by `Done: True` checkout receipts that omit the purchased product's specs). `spacejar_ma_server.py`'s generic `1,400`-char non-terminal (`Done: False`) cap clipped product specification pages right before `Buy Now`, and generic capitalized-word entity matching produced `1,736` noisy boilerplate graph hits across `150` recalls. We publish the unmodified run without post-hoc tuning.
5. **Stateful `MemoryArena` API & empty-turn average telemetry disclosure:** Official `ZexueHe/MemoryArena/run_math.py` passes `### BACKGROUND:` + `### PROBLEM:` to `wrap_user_prompt(query)` and only `subtask + solution` to `add_chunk()`. `SpacejarStatefulMemorySystem` strictly obeys this 2-method interface with zero runner modifications, and statefully records new `### BACKGROUND:` declarations seen in `wrap_user_prompt` into SpaceJar's ledger after wrapping the current turn (`112` background captures across `40` papers, `$0` LLM cost), whereas stateless `memoryarena_dense_rag` indexes only `add_chunk()`. For the 3 `v0.4.3` environments (`group_travel_planner`, `progressive_search`, `bundled_shopping`), `spacejar_ma_server.py` stores verbatim inputs as SHA-256 `Source`s and indexes compact structured claims (`$0` LLM) + native `ABOUT_ENTITY` / `NEXT_MEMORY` graph links. Note on `avg_memory_tokens` in committed `progressive_search` and `bundled_shopping` receipts (where no base chunk exists prior to turn 1): `SpaceJarArenaMemory` excluded the empty ~7-token step-1 wrapper from `avg_memory_tokens` while `VerbatimRAGMemory` included it, making the reported `avg_memory_tokens` comparison conservative against SpaceJar (e.g., on `bundled_shopping`, SpaceJar's `3,450` over 5 non-empty steps vs Dense RAG's `3,424` over 6 steps corresponds to `~4,108` Dense RAG tokens on those same 5 non-empty steps).
6. **Upstream `ZexueHe/memoryarena` & BrowseComp-Plus dataset redaction:** Because `ZexueHe/memoryarena` lists `license: Unspecified` on HuggingFace and `Tevatron/browsecomp-plus` carries a benchmark canary against publishing plaintext queries/answers online, `results/memoryarena/*_public.jsonl` strictly omits verbatim dataset `query`, `ground_truth`, `memory_context`, judge `reasoning`, `extracted_final_answer`, product titles, and ASIN strings while preserving every task ID, binary/numeric score, recall, token count, latency, and `memory_stats` telemetry record verbatim for independent auditing against HF commit `da1a37c8b19280e18627ca01cf368195a5e1d92e`.
7. **Long-query ergonomics finding (resolved in `v0.4.3`):** During `formal_reasoning_math`, multi-kilobyte prompts (`> 4,096` UTF-8 bytes) hit `sj-core`'s 4,096-byte `SearchRequest` limit in `v0.4.2`, requiring client-side truncation in `sj_memory_arena_v2.py`. SpaceJar `v0.4.3` (`a247c5de`) resolves this natively inside `sjctl recall` while keeping `sj-core`'s `query search` invariant intact.

---

## 7. Reproducibility Pins

| Artifact / Model / Dataset | Pin / Exact Digest (SHA-256) |
| --- | --- |
| **Evaluated Releases** | SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`, `LongMemEval-V2 Small` & `MemoryArena` Travel / Search / WebShop) & `v0.4.2` (`270729da54d2c2a1da30f01a261fef2917d7dddd`, `LongMemEval-S` & `MemoryArena` Formal Reasoning) |
| **Prebuilt Binaries Release** | SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`) |
| **Embedder (`qwen3-embedding:0.6b`)** | Ollama `1024d`, `32k` ctx, `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d` |
| **Embedder (`nomic-embed-text:latest`)** | Ollama `768d`, `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` |
| **Embedder (`qwen3-embedding:4b`)** | Ollama `2560d`, `40k` ctx, `sha256:df5bd2e3c74cd8d069d21dc038f1b359fcdc9458fce1c99bd43c9eb1518ff907` (`LongMemEval-V2 Small`) |
| **Distill / Image-OCR (`qwen3.5:9b`)** | Ollama `sha256:56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90` (local `$0.00` ingest note distillation & 29/451 `query_image` OCR in `LongMemEval-V2 Small`) |
| **Dataset: `LongMemEval-V2` Small (Apache-2.0)** | `xiaowu0162/longmemeval-v2` + upstream `xiaowu0162/LongMemEval-V2` (`2cc8c540bdb87fe6761629b585e727e1c4704520`), `451` Qs (`240` web + `211` enterprise), `200` shared trajectories |
| **Dataset: `LongMemEval-S` (MIT)** | `xiaowu0162/longmemeval-cleaned` (`98d7416c24c778c2fee6e6f3006e7a073259d48f`), `longmemeval_s_cleaned.json` `sha256:d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` |
| **Dataset: `ZexueHe/memoryarena`** | HuggingFace `ZexueHe/memoryarena` (`da1a37c8b19280e18627ca01cf368195a5e1d92e`) & upstream `ZexueHe/MemoryArena` (`6cd9de14b71915e39ac742a20dc33785e14b6aab`); all 5 splits (`formal_reasoning_math` `40/40`, `formal_reasoning_phys` `20/20`, `group_travel_planner` `50` groups, `progressive_search` `30` chains over `Tevatron/browsecomp-plus-corpus` + `joanna690/websearch-embeddings`, `bundled_shopping` `30` bundles over `ai-hyz/MemoryArena-product-db` Lucene-104 index); license unspecified upstream |

---

## 8. Citation

> Pappas, E. (2026). *SpaceJar (`v0.4.3` / `v0.4.2`): Local-First Grounded Graph and Memory Store — Public Benchmark Suite*. Evalon Labs. https://github.com/epappas/sj-benchmarks

```bibtex
@software{pappas2026spacejar,
  author       = {Pappas, Evangelos},
  title        = {{SpaceJar v0.4.3: Local-First Grounded Graph and Memory Store}},
  year         = {2026},
  month        = dec,
  version      = {0.4.3},
  url          = {https://github.com/epappas/sj-benchmarks},
  note         = {LongMemEval-V2 Small 451/451 (v0.4.3 a247c5de): +8.3175 LAFS Gain (57.87\% @ 0.436s, 67.63\% @ 10.832s); LongMemEval-S 500/500 (v0.4.2 270729da): 91.80\% (\$0 ingest LLM); MemoryArena 5-env suite: formal\_reasoning\_math 40/40 33.62\% vs 29.66\% (p = 0.0488), group\_travel\_planner 50 groups 24.00\% vs 20.60\% SPS (slot p = 1.79e-7), progressive\_search 30 chains 3.33\% tie (-76.3\% avg mem tok), bundled\_shopping 30 bundles 0.2773 vs 0.3130 avg LLM reward (sign p = 0.0503), formal\_reasoning\_phys 20/20 75.00\% passrate tie}
}
```

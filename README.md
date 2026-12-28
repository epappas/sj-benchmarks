# SpaceJar — Public Benchmark Suite, Verified Receipts & Prebuilt Binaries

**Evaluated Engine:** SpaceJar `v0.4.2` (`270729da54d2c2a1da30f01a261fef2917d7dddd`)
**Prebuilt Evaluation Binaries:** SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`, Apache-2.0 — see [Releases](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3))
**Scope:** Local-first grounded graph & memory store (Store Format 3 / Codec 5, single local directory, zero background daemon required for local CLI/MCP use, `$0.00` ingest LLM cost, 100% SHA-256 byte-exact evidence provenance).
**Companion Full Report:** [docs/benchmarks.md](docs/benchmarks.md) (C1–C8 capability matrix across 9 self-hosted systems, `100k × 1,536d` exact vector scale, `2WikiMultiHopQA` `12,576` Qs, QEMU/KVM + LazyFS crash durability, and Agent DX).

> **Version & Source Scope Note:** All canonical cloud-LLM benchmark receipts in `results/` were executed on unmodified shipped `v0.4.2` (`270729da`). The public prebuilt binaries attached to this repository's [`v0.4.3` release](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3) (`a247c5de`) keep the identical core storage, indexing, and retrieval engine while adding native `<= 4,096`-byte UTF-8 word-boundary lexical bounding and punctuation-only hybrid recall inside `sjctl recall` (removing the client-side long-query truncation workaround used during the `v0.4.2` MemoryArena run). The SpaceJar engine source repository remains private while this public companion repository provides full raw predictions, judge verdicts, evaluation harnesses, SHA-256 manifests, and prebuilt Linux binaries for independent verification.

---

## 1. Headline Leaderboard Scorecard (`v0.4.2`, Commit `270729da`)

| Benchmark | Split & Scope | Agent / Reader & Judge | SpaceJar `v0.4.2` Result | Primary Comparison | Cost, Latency & Significance |
| --- | --- | --- | --- | --- | --- |
| **LongMemEval-S** (Canonical Full) | **`500 / 500`** (`470` answerable + `30` abstention) | `openai/gpt-5-mini` (`reasoning=high`, chrono top-15) / verbatim `openai/gpt-4o-2024-08-06` (`temp=0`, 100% LLM-judged, zero regex) | **`91.80%`** (`459/500`, 95% Wilson CI `[89.06%, 93.90%]`); **`97.45%`** all-gold `@15` (`98.30%` `@20`) | vs SJ `v0.4.2` `nomic` `89.60%` (`448/500`, `gpt-5-mini`); vs published `Mastra OM` `94.87%` (`gpt-5-mini`, heavy ingest LLM — within `3.07 pp` at `$0` ingest LLM) | **`$0.00` ingest LLM** (local `qwen3-embedding:0.6b`); **`$6.44`** eval spend; **`12.25 ms`** mean / **`12.21 ms`** p50 search; `0/500` 16 MiB refusals; `39,057` mean prompt tok (`~66%` below ~115k full-context); paired McNemar vs `nomic` `+2.20 pp` (`b=23/c=12`, two-sided `p=0.0895`) |
| **LongMemEval-S** (`gpt-4o` Reader Control) | Stratified `n = 100` (`seed=42`, `94` ans + `6` abs) | `openai/gpt-4o-2024-08-06` (`temp=0`, chrono top-10, `nomic-embed-text`) / verbatim `openai/gpt-4o-2024-08-06` judge | **`73.00%`** (`73/100`, 95% Wilson CI `[63.57%, 80.73%]`) | vs published `gpt-4o` Full-Context `60.6%`, `Zep` `71.2%` (`gpt-4o`), and `Mastra OM` `84.23%` (`gpt-4o`, heavy ingest LLM) | **`$0.00` ingest LLM**; `$6.34` eval spend; `11.35 ms` warm search |
| **ZexueHe/MemoryArena** (`formal_reasoning_math`) | **`40 / 40` papers**, **`354` chained subtasks** (up to `16` steps) | `openai/gpt-5-mini` (`reasoning=low`) / verbatim `MathEnvironment.judge` on `openai/gpt-4o-2024-08-06` (`temp=0`) | **`33.62%`** micro (`119/354`), **`28.06%`** deep `k>=5`, **`35.88%`** macro progress, **`27.50%`** paper passrate (`11/40`) | vs verbatim `memoryarena_dense_rag` (identical `qwen3-embedding:0.6b`, `top_k=3`): `29.66%` micro (`105/354`), `23.98%` deep `k>=5`, `32.34%` progress, `25.00%` passrate (`10/40`) | **`+3.95 pp` micro (`14/354`) — exact paired McNemar `p = 0.0488`** (`b=29/c=15`); **`-43.5%` peak memory** (`2,827` vs `5,005` max tok); cheaper (`$1.94` vs `$2.00`); `314/314` hybrid (`0` fallback), `173.6 ms` mean recall |
| **ZexueHe/MemoryArena** (`formal_reasoning_phys`) | **`20 / 20` papers**, **`86` chained subtasks** | `gpt-6.3-astra` (`reasoning=low`) / verbatim `MathEnvironment.judge` on `gpt-6.3-astra` | **`75.00%`** paper passrate (`15/20`), `71.88%` avg progress, `66.28%` micro (`57/86`) | 4-way passrate tie with verbatim `memoryarena_bm25`, `memoryarena_dense_rag` (`72.85%` progress), and `memoryarena_long_context` (`75.0%` passrate each, `70.93%–72.09%` micro, `p >= 0.267`) | Lowest token footprint (`758.7` avg / `2,588` max tok), `88.98 ms` mean recall (`nomic-embed-text`) |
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

`scripts/verify_results.py` independently recomputes from the raw JSONL files:
- Full `500/500` LongMemEval-S accuracy (`459/500 = 91.80%`), Wilson 95% CI, per-category breakdown, `97.45%` all-gold `@15`, and exact paired McNemar vs Option A `nomic` (`448/500 = 89.60%`, `b=23/c=12`, `p = 0.0895`)
- `gpt-4o` reader control (`n = 100`, `73/100 = 73.00%`) and negative `gpt-5-nano` ablations (`58.00%`, `49.00%`)
- Full `40/40` `ZexueHe/MemoryArena` `formal_reasoning_math` micro accuracy (`119/354 = 33.62%` vs `105/354 = 29.66%`), exact paired McNemar (`b=29/c=15`, `p = 0.0488`), deep `k >= 5` (`28.06%` vs `23.98%`), chain-depth buckets, and `-43.5%` peak memory reduction (`2,827` vs `5,005` max tokens)
- `20/20` `ZexueHe/MemoryArena` `formal_reasoning_phys` 4-arm summary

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
| `sj-0.4.2-public-benchmark-results.tar.gz` | Deterministic archive of this repository's `README.md`, `docs/`, `scripts/`, `results/`, `SHA256SUMS.results` | see `SHA256SUMS.benchmarks` | Verified in release `SHA256SUMS.benchmarks` |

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
    subgraph CORE["Unmodified SpaceJar v0.4.2 Binary (270729da)"]
        EVID["Content-Addressed Evidence Store (SHA-256 Verbatim Bytes)"]
        LEDGER["Append-Only Format-3 Claim Ledger"]
        BM25["Native Tantivy BM25 Index"]
        VEC["Replaceable Vector Index (qwen3-embedding:0.6b, 1024-dim, $0 local)"]
        HYB["Deterministic Hybrid RRF Retrieval (12.2 ms p50)"]
        EVID --> LEDGER
        BM25 --> HYB
        VEC --> HYB
    end

    subgraph LME["LongMemEval-S (500/500 Conversational Memory)"]
        L1["Lossless Zero-LLM Session Ingest ($0)"] --> LEDGER
        L1 --> VEC
        HYB --> L2["Strict Per-Session First-Hit Dedup (Top-15)"]
        L2 --> L3["Chronological Order + Balanced Prompt (~39k tok)"]
        L3 --> L4["openai/gpt-5-mini (high) -> 91.80% (459/500)"]
    end

    subgraph MA["MemoryArena formal_reasoning_math (40/40 Papers, 354 Subtasks)"]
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

### 5.2 `ZexueHe/MemoryArena` `formal_reasoning_math` (`40 / 40` Papers, `354` Subtasks)

| Chain Depth Bucket | Papers | Subtasks | `sj_v042_stateful_v2` | `memoryarena_dense_rag` | Subtask Delta |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short (`2–6` steps) | `9` | `45` | **`42.22%`** (`19/45`, `3` pass) | `40.00%` (`18/45`, `2` pass) | `+2.22 pp` |
| Medium (`7–10` steps) | `19` | `157` | **`31.21%`** (`49/157`, `4` pass) | `27.39%` (`43/157`, `5` pass) | `+3.82 pp` |
| **Deep (`11–16` steps)** | **`12`** | **`152`** | **`33.55%`** (`51/152`, `4` pass) | `28.95%` (`44/152`, `3` pass) | **`+4.61 pp`** |
| **All Papers (`2–16` steps)** | **`40`** | **`354`** | **`33.62%`** (`119/354`, `11` pass) | `29.66%` (`105/354`, `10` pass) | **`+3.95 pp` (`p = 0.0488`)** |

---

## 6. Honest Disclosures, Negative Ablations & Licensing

1. **Negative `gpt-5-nano` ablations (`n = 100` stratified `seed=42`):** Lossy small-LLM extraction hurt severely compared to lossless SJ retrieval (`96.00%` on `n = 100`, `$1.32` eval): blind Two-Tier `gpt-5-nano` claim ingest scored **`58.00%`** (`$0.78` reader/judge eval in JSON + `$0.61` `gpt-5-nano` ingest extraction = `$1.39` total) and query-time `gpt-5-nano` Map-Reduce scored **`49.00%`** (`$0.49`) because `gpt-5-nano` (`reasoning=minimal`) dropped exact needles (`Spotify`, `500 Mbps`, `Sophia`) on long transcripts. Lossless SJ retrieval (`$0` ingest LLM) outperformed both by `+38` to `+47 pp`. Raw summaries are committed in [`results/longmemeval-s/ablations/`](results/longmemeval-s/ablations/).
2. **Sample variance disclosure (`n = 100` vs `n = 500`):** The `n = 100` stratified validation run scored `96.00%` (CI `[90.16%, 98.43%]`); full `500/500` scored **`91.80%`** (CI `[89.06%, 93.90%]`). Only the full `500/500` figure (`91.80%`) is reported as SpaceJar's canonical LongMemEval-S headline.
3. **MemoryArena split scope:** Our MemoryArena evaluations cover **100% of `formal_reasoning_math` (`40/40` papers, `354` subtasks)** and **100% of `formal_reasoning_phys` (`20/20` papers, `86` subtasks)**; we have not yet evaluated the web shopping, travel planning, or progressive search MemoryArena environments.
4. **Stateful `MemoryArena` API disclosure:** Official `ZexueHe/MemoryArena/run_math.py` passes `### BACKGROUND:` + `### PROBLEM:` to `wrap_user_prompt(query)` and only `subtask + solution` to `add_chunk()`. `SpacejarStatefulMemorySystem` strictly obeys this 2-method interface with zero runner modifications, and statefully records new `### BACKGROUND:` declarations seen in `wrap_user_prompt` into SpaceJar's ledger after wrapping the current turn (`112` background captures across `40` papers, `$0` LLM cost), whereas stateless `memoryarena_dense_rag` indexes only `add_chunk()`.
5. **Upstream `ZexueHe/memoryarena` dataset redaction:** Because `ZexueHe/memoryarena` lists `license: Unspecified` on HuggingFace, `results/memoryarena/*_public.jsonl` omits verbatim dataset `query`, `ground_truth`, and `memory_context` strings while preserving every `(paper_id, paper_name, query_id)`, model `response`, `is_correct`, `judge_raw`, token count, cost, latency, and `memory_stats` field verbatim so external auditors can join against official HF commit `da1a37c8b19280e18627ca01cf368195a5e1d92e`.
6. **Long-query ergonomics finding (resolved in `v0.4.3`):** During `formal_reasoning_math`, multi-kilobyte prompts (`> 4,096` UTF-8 bytes) hit `sj-core`'s 4,096-byte `SearchRequest` limit in `v0.4.2`, requiring client-side truncation in `sj_memory_arena_v2.py`. SpaceJar `v0.4.3` (`a247c5de`) resolves this natively inside `sjctl recall` while keeping `sj-core`'s `query search` invariant intact.

---

## 7. Reproducibility Pins

| Artifact / Model / Dataset | Pin / Exact Digest (SHA-256) |
| --- | --- |
| **Evaluated Release** | SpaceJar `v0.4.2` (`270729da54d2c2a1da30f01a261fef2917d7dddd`) |
| **Prebuilt Binaries Release** | SpaceJar `v0.4.3` (`a247c5de90630606fdd68608979638e7f4f8a4ec`) |
| **Embedder (`qwen3-embedding:0.6b`)** | Ollama `1024d`, `32k` ctx, `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d` |
| **Embedder (`nomic-embed-text:latest`)** | Ollama `768d`, `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` |
| **Dataset: `LongMemEval-S` (MIT)** | `xiaowu0162/longmemeval-cleaned` (`98d7416c24c778c2fee6e6f3006e7a073259d48f`), `longmemeval_s_cleaned.json` `sha256:d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` |
| **Dataset: `ZexueHe/memoryarena`** | HuggingFace `ZexueHe/memoryarena` (`da1a37c8b19280e18627ca01cf368195a5e1d92e`; `formal_reasoning_phys` test `20` papers / `86` subtasks; `formal_reasoning_math` test `40` papers / `354` subtasks; license unspecified upstream) |

---

## 8. Citation

> Pappas, E. (2026). *SpaceJar (`v0.4.2`): Local-First Grounded Graph and Memory Store — Canonical LongMemEval-S & MemoryArena Benchmark Card*. Evalon Labs. https://github.com/epappas/sj-benchmarks

```bibtex
@software{pappas2026spacejar_v042,
  author       = {Pappas, Evangelos},
  title        = {{SpaceJar v0.4.2: Local-First Grounded Graph and Memory Store}},
  year         = {2026},
  month        = dec,
  version      = {0.4.2},
  url          = {https://github.com/epappas/sj-benchmarks},
  note         = {Evaluated on commit 270729da54d2c2a1da30f01a261fef2917d7dddd; LongMemEval-S 500/500 = 91.80\% (\$0 ingest LLM), ZexueHe/MemoryArena formal\_reasoning\_math 40/40 = 33.62\% vs 29.66\% Dense RAG (McNemar p = 0.0488)}
}
```

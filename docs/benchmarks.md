[SpaceJar](../README.md) / System evidence

# SpaceJar Benchmarks & Qualification Report

**The SpaceJar adapter passed seven of eight capability checks at 0.2.0, with all nine self-hosted systems receiving a flushed-write caveat on C8.** This engineering report compiles reproducible capability, retrieval, vector-scale, end-to-end local GPU QA, canonical cloud-LLM (`v0.4.2` LongMemEval-S & `ZexueHe/MemoryArena`), agent-tooling, and durability benchmarks for SpaceJar (`sj`), executed on a single ARM64 Linux host (ARM64 GB10 Linux workstation) with SHA-256-sealed receipt bundles (zero external API spend across Sections 1–7; itemized OpenRouter spend disclosed in [Section 9](#9-canonical-cloud-llm--stateful-agent-benchmarks-v042-270729da) and the dedicated study pages: [LongMemEval-V2 Small](longmemeval-v2.md), [LongMemEval-S](longmemeval-s.md), and [MemoryArena](memoryarena.md)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/charts/system-tests-dark.svg">
  <img src="../assets/charts/system-tests-light.svg" width="960" alt="The historical test covers nine systems. The scan, fault tests and two-tool MCP schema are separate measurements.">
</picture>

## At a glance: what these system measurements cover

- **Exact search:** The 11.08 ms measurement is warm unfiltered server p50 on a GB10, 20 queries at 100k × 1,536 dimensions and a 1,024 MiB vector cache (`a666759d`). The first cold query took 2.16 s. With a 256 MiB cache the warm median rose to 1,099.1 ms.
- **Alternatives:** At 50k × 768 dimensions unfiltered, Qdrant HNSW had lower end-to-end p50 (3.26 vs 4.21 ms) with 0.9718 vs 1.0000 recall@10. On 2WikiMultiHopQA, hybrid text, vectors and paths retrieved all evidence in the top 10 for 84.76% of questions vs 41.43% for SpaceJar vectors alone.
- **Recovery:** The later KVM and LazyFS tests (`96e9db4e`) covered 18 guest cuts and 22 fault-injection cases including a final audit. Drive firmware, distributed replication and power loss during compaction remain outside scope.
- **MCP schemas:** The minimal two-tool `--toolset agent` profile measures 3,011 bytes (`<= 3,072 B`, live-verified on `v0.4.2` and `v0.4.3`). The nine-tool `--toolset memory` profile measured in [Section 6](#6-agent-dx--tooling-174--319) is separate.

These figures come from sealed internal engineering reports across multiple revisions and are separate from the 33-file public benchmark manifest (`SHA256SUMS.results`). All numbers below are transcribed verbatim from sealed benchmark receipts. Every positive finding is paired with its exact measurement conditions, trade-offs, and known limits ([Section 8](#8-honest-limitations--open-work)).

## Executive Summary

| Benchmark Domain | SpaceJar Result | Primary Baseline Comparison | Revision |
| --- | --- | --- | --- |
| **C1–C8 Capabilities (9 self-hosted systems)** | **7 PASS, 1 CAVEAT** (`flushed_writes_only`), 0 FAIL, 0 UNSUPPORTED | Next closest: OpenSearch 2.19, Qdrant 1.13, Cognee 1.6, Mem0 2.2, Graphiti 1.0 (`2 PASS, 1 CAVEAT` each) | `6dd0c8b2` |
| **High-Scale Exact Vector Search (`100k × 1,536d`, `585.94 MiB` raw)** | **`11.08 ms`** unfiltered, **`1.905 ms`** 1% `entity_types`, **`1.934 ms`** 1% `predicates+valid_at` warm srv p50, **`1.0000`** R@10 (`0` leaks); partial `256 MiB` prefix-pinned **`1,099.1 ms`** (zero cliff) | **`177.3×`** unfiltered (`1,964.8 -> 11.08 ms`), **`1,045×`** `entity_types` (`1,990.7 -> 1.905 ms`), **`984.5×`** `predicates+valid_at` (`1,904.0 -> 1.934 ms`) vs SJ `ba772bd4`; exact `ReadStats` across tested `1024`/`256`/`0 MiB` modes | `e1b433bd` (`a666759d`) |
| **Pre-Filtered Exact Vector Search (`50k × 768d`, 10% `entity_types`)** | **`1.54 ms`** srv / **`1.76 ms`** E2E p50, **`1.0000`** R@10 (`504.0` E2E QPS) | **`1.65×` faster E2E** than Qdrant `v1.13.6` Exact (`2.90 ms`) and HNSW (`2.91 ms`); `33.2×` faster than SJ `ba772bd4` (`51.15 ms` srv) | `96e9db4e` |
| **Unfiltered Exact Vector Search (`10k × 768d`)** | **`0.92 ms`** srv / **`1.10 ms`** E2E p50, **`1.0000`** R@10 (`771.7` E2E QPS) | **`2.51×` faster E2E** than Qdrant `v1.13.6` Exact (unrounded `2.754 / 1.097 ms`); `118×` faster srv than SJ `5ea7afbc` (unrounded `107.79 / 0.917 ms`) | `96e9db4e` |
| **Multi-Hop Evidence Recall (`2WikiMultiHopQA`, Full `12,576` dev / `54,957` passages)** | **`84.76%` All@10**, **`93.40%` R@10** (`bridge_comparison` **`70.34%`** All@10) | **`+46.37 pp` All@10** over Qdrant `v1.13.6` HNSW (`38.40%`, `p = 0.0001`); `bridge_comparison` `70.34%` vs `0.18%` | `ba772bd4` |
| **Conversational Memory (`LongMemEval-S`, `500` Qs)** | **`0/500`** default-`16 MiB` refusals; **`97.01%` R@10**, **`0.4135` R@1k tok** (1-RPC Chunk-Unified) | **`13.6×` higher R@1k tok** vs whole-session (`0.0303`); `+2.31 pp` R@10 over Qdrant HNSW (`94.69%`, `p = 0.0033`) | `ba772bd4` |
| **End-to-End Local GPU QA (`$0` Spend, `14b-32k` reader / `32b-32k` judge)** | **2Wiki (`n=500`, EM/F1, zero judge):** **`56.40%` EM / `63.48%` F1**; **LongMemEval (`470` ans):** **`30.85%`**; **PersonaMem (`238`):** **`0/238`** refusals, **`70.59%`** MC | **2Wiki:** **`+13.60 pp` EM / `+15.23 pp` F1** vs Qdrant HNSW (`42.80%`/`48.25%`, `p = 0.0001`, `-24.5%` tok); **LongMemEval:** **`+4.47 pp`** vs Qdrant HNSW (`26.38%`, `p = 0.00549`); **PersonaMem:** **`+5.46 pp`** vs `no_memory` (`65.13%`, `p = 0.041`) | `96e9db4e` |
| **Canonical Cloud-LLM `LongMemEval-S` (`500/500`, `$0` ingest LLM)** | **`91.80%`** (`459/500`, CI `[89.06%, 93.90%]`, `openai/gpt-5-mini` `high` / verbatim `gpt-4o-2024-08-06` `temp=0` judge); **`97.45%`** All-Gold `@15` (`98.30%` `@20`), **`12.25 ms`** mean search, `0/500` refusals | **`+2.20 pp`** vs SJ `nomic` `89.60%` (`448/500`, `p = 0.0895`; `+5.51 pp` temporal, `+3.31 pp` multi-session); `gpt-4o` reader `n=100`: **`73.00%`** at `$0` ingest | `270729da` (`v0.4.2`) |
| **Stateful Agent Chains (`ZexueHe/MemoryArena` `formal_reasoning_math`, `40/40` papers / `354` subtasks)** | **`33.62%`** micro (`119/354`), **`28.06%`** deep `k>=5`, **`35.88%`** progress, **`27.50%`** passrate (`11/40`), **`2,827`** max tok, `314/314` hybrid (`0` fallback) | **`+3.95 pp`** micro (`14/354`) vs verbatim `memoryarena_dense_rag` (`29.66%`, identical `qwen3-embedding:0.6b`, **paired McNemar `p = 0.0488`**), **`-43.5%` peak memory** (`2,827` vs `5,005` tok), cheaper (`$1.94` vs `$2.00`); `phys` (`20/20`) `75.0%` 4-way passrate tie (`71.88%` progress) at lowest tok (`758.7` avg) | `270729da` (`v0.4.2`) |
| **Agent DX (`#174` 50×5 Paired Skill & `#319` `--toolset memory`)** | **`95.6%`** clean (`32.8% -> 95.2%` CLI, `p = 6.62e-24`); **`-59.92%`** full MCP schema (`96e9db4e`, `25 -> 9` tools) | `llama3.1:8b` canary flipped `0/1 -> 1/1` (`passed`, `-14.1%` input tokens); `0` symlink isolation violations; `#319` paid pilot `SKIPPED / BLOCKED` | `6e9570f6` / `96e9db4e` |
| **Durability & Filesystem Guard (`#41` + `R-318`)** | **`18/18`** QEMU/KVM `ext4` cuts (`45/45` tokens, `e2fsck` clean); **`22/22`** LazyFS + neg control; **`6/6`** live FUSE D8 refusal | Closes QEMU `cache=none` unflushed-byte gap; physical drive caches & sweep-during-power-loss remain out of scope | `96e9db4e` |

## Hardware, Pinning & Receipt Provenance

### Evaluation Host & Pinned Tooling

| Component | Pinned Value |
| --- | --- |
| **Host** | ARM64 GB10 Linux workstation (`Linux 7.0.0-1019-nvidia`, `aarch64`, 20 ARM64 cores, `121 GiB` RAM, NVIDIA GB10, NVMe, Docker `29.6.2`) |
| **Toolchain** | `rustc 1.97.0 (2d8144b78 2026-07-07)`, `cargo 1.97.0` |
| **External API Spend** | `$0.00` for Sections 1–7 (local Ollama `0.32.13` over loopback `127.0.0.1`); itemized OpenRouter cloud-LLM spend for `v0.4.2` Section 9 (`$0.00` ingest LLM across all runs) |
| **Token Counter** | `o200k_base` via `tiktoken-rs@0.12.1` (evaluation-only in `sj-eval-footprint`; never linked into product binaries) |
| **Eval-Only Embedding Models** | `nomic-embed-text:latest` (`768d`, L2-normalized, `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`); `qwen3-embedding:0.6b` (`1024d`, `32k` ctx, `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`; caller-supplied / external HTTP embedder per internal engineering rulings R-257, R-317) |
| **Eval-Only Local LLMs** | `llama3.1:8b` (`sha256:46e0c10c039e019119339687c3c1757cc81b9da49709a3b3924863ba87ca666e`), `qwen2.5-coder:14b-32k` (`sha256:5a3d650d29ddc5d1258ef9975f9238bce30f4dd27b37b359eddcf179caaac7a0`), `qwen2.5-coder:32b-32k` (`sha256:ace72919a10a5a7ef6890acceac12e0c4cc73350454897c3177bc3c4ebe88b9c`) |
| **Pinned Qdrant** | `qdrant/qdrant:v1.13.6@sha256:bd67306b6cc77c98122cada2321eb60b20d00b19d26cb61c86681e7bd5951498` |
| **Pinned OpenSearch** | `opensearchproject/opensearch:2.19.2@sha256:69588c664014fa3d3260ed5dd337f8538fec94790dad00bfbe92301eaaaac240` |
| **Pinned Graphiti + FalkorDB** | `graphiti-core 1.0.1` + `falkordb/falkordb:v4.8.4@sha256:5682e67754c95308c79e7c9912a088768bb5397c98f61cc25178ff47be1bb609` |
| **Pinned Letta** | `letta/letta:0.16.8@sha256:aa66c3eeee13d2dfc40c650d709b550237ee31bfc91942a52fa488a13fa8c102` |
| **Other Self-Hosted Baselines** | `mem0ai 2.2.1` + Qdrant `v1.13.6`; `cognee 1.6.17`; SQLite `3.45.1` FTS5; Tantivy `0.26.2`; TencentDB MemoryCore `0.1.0+git-8dd01fed` (`8dd01fedd2741b75503a1c0b8acd3beb69e97a50`) |
| **Fault-Injection Tooling** | QEMU `8.2.2` + KVM (`/dev/kvm`), Linux guest `6.8.0-147-generic`, LazyFS `3edad01aa936b81fed9bd64e47e725fc5ef6c977` (MIT, external container) |

### Sealed Receipt Bundles

| Receipt Bundle | Commit SHA | Scope | `SHA256SUMS` Digest (SHA-256) |
| --- | --- | --- | --- |
| `stage1b-capabilities-6dd0c8b2` | `6dd0c8b267df3d9a305c94f3147cced9325da525` | Arm C C1–C8 across 9 self-hosted systems | `cdf89a60fe67d675bc9827662da8e4750e29d766d4e9252cd794a2dac9b8e4fe` |
| `stage1b-ollama-diagnostics-6dd0c8b2` | `6dd0c8b267df3d9a305c94f3147cced9325da525` | `#172` PersonaMem-32k, `#174` & `#319` pre-fix baselines | `9203515b966e20254694e8b508f19ce09742bc2d6f485fc2de1749b1e4a211943` |
| `stage1b-zero-llm-5ea7afbc` | `5ea7afbc0cf6e1e6e920750702ea9140139132fd` | Pre-Step-1/2 zero-LLM baselines (VectorDB, 2Wiki, LongMemEval) | `eaaa44728ae8dc66c1fec03dcccf1526064c34b26319380277c9bc2bd4debcf9` |
| `step1a-rebench-6e9570f6` | `6e9570f621b40f38f5631303c7876eab86688973` | `#174` 50×5 paired skill re-bench & `#319` `--toolset memory` | `857e609541d90db50708b5bb7dd2f10cc17e6c02dcc17b647abe353588895201` |
| `step1-step2-rebench-ba772bd4` | `ba772bd4810efd908339acf2247b42922319745c` | Bench A (`10k–50k`), Bench B (`100k × 1,536d`), Bench C (2Wiki), Bench D (LongMemEval) | `3ac771c8c820943982599e59037546c51bdfcb2ba34f05eb3db25b9ec26acfc9` |
| `track-ab-final-96e9db4e` | `96e9db4e86ca374eb34ea60e3353589ce406ecf0` | Track A2 pre-filter, `just eval vector-scale`, `#41` QEMU/KVM + LazyFS, live D8 FUSE refusal | `cad8d12436f571e2093c3b6b3447a3010387e10094acf258b5a4cdaa7b39d368` |
| `track2-100k-bench-a666759d` | `a666759df29eb96760602cdcb9bcf1d4b45f284a` (merged `e1b433bd`) | Track 2 `100k × 1,536d` (`1024` / `256` / `0 MiB` vector `ReadCache`, prefix-pinned partial slabs, exact `ReadStats`) | `b563ef14fbf9b4af37cd374eebe18fdf353e2df4f9a41374c681a316f45eb580` |
| `stage2-llm-evals-96e9db4e` | `96e9db4e86ca374eb34ea60e3353589ce406ecf0` | `$0` local GPU end-to-end QA: `#172` PersonaMem-32k, `#141` 2Wiki (`n=500` EM/F1), `#137` LongMemEval-S (`500` Qs), `#319` status + live `--toolset memory` probe | `5f16dc0537e65774bea188bfb5a9fb8742426e055034d46341c1966ec042af6b` |
| `evals-v0.4.2-270729da` | `270729da54d2c2a1da30f01a261fef2917d7dddd` | `v0.4.2` LongMemEval-S `500/500` (`gpt-6.3-astra`) & `ZexueHe/MemoryArena` `formal_reasoning_phys` (`20/20` papers, 4 arms) | `478d52808cdb463e29b1bda3a6df50692fd00e0d659d2edcfc71e851e5fccff0` |
| `evals-v0.4.2-canonical-optA-270729da` | `270729da54d2c2a1da30f01a261fef2917d7dddd` | `v0.4.2` canonical OpenRouter LongMemEval-S (`nomic`: `gpt-5-mini` `500/500` × 2, `gpt-4o` `n=100`, `gpt-4o` judge audit) | `ca285e47570c4799702afdccef0b81b7bc1e7a788a097cd846f266261f45feaf` |
| `evals-v0.4.2-sprintAB-270729da` | `270729da54d2c2a1da30f01a261fef2917d7dddd` | `v0.4.2` canonical LongMemEval-S `500/500` (`qwen3-embedding:0.6b` = `91.80%`), `n=100` ablations, & `ZexueHe/MemoryArena` `formal_reasoning_math` (`40/40` papers, `354` subtasks, `p=0.0488`) | `12579b5e47686070a4179a0c3ad9524358487ce59f410b685330577480850839` |

### Public Datasets

| Dataset | License | Pinned Commit / File | File SHA-256 |
| --- | --- | --- | --- |
| `xanhho/2WikiMultihopQA` (`dev.parquet`) | Apache-2.0 | `612bc5039a457880d9e7d84c3b0a4cf154b70e4f` (`12,576` Qs / `54,957` passages) | `c0d8b60b9026b728fb07ad74c5252a0f188f6942e8ba5c02df4dfa369502ea8d` |
| `xiaowu0162/longmemeval-cleaned` (`longmemeval_s_cleaned.json`) | MIT | `98d7416c24c778c2fee6e6f3006e7a073259d48f` (`500` Qs / `19,195` sessions / `60,028` chunks) | `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` |
| `bowen-upenn/PersonaMem-v1` (`32k` split) | MIT | `a8076d5608c93ba2a28983cd78aa99b01a163ae7` (`238` preference-evolution Qs / `33` shared contexts) | `questions_32k.csv`: `cccd34cf53e0bc4d9536c04cff5ca045156d9a4e227e83327112482840bbc93c`; `shared_contexts_32k.jsonl`: `217247ebfec9e8442fc53570c795ab69f21aad08745f7de78d9beab51b122d4a` |
| `ZexueHe/memoryarena` (`formal_reasoning_phys`, `formal_reasoning_math`) | Unspecified (upstream HF/GitHub) | `da1a37c8b19280e18627ca01cf368195a5e1d92e` (`split="test"`: `20` phys papers / `86` subtasks; `40` math papers / `354` subtasks) | Sealed verbatim in `evals-v0.4.2-270729da` and `evals-v0.4.2-sprintAB-270729da` |

## Evaluation & Qualification Architecture

SpaceJar is evaluated across three orthogonal layers: contract correctness and security capabilities, retrieval / vector-scale / end-to-end QA performance, and crash/power-loss durability on qualified filesystems.

```mermaid
flowchart TD
    subgraph L1["Layer 1: Capabilities & Contract Correctness"]
        CAP["sj-eval-capabilities (C1-C8, capability-adapter/v1)"]
        SRC["eval_source_explain (#158 Multi-Source Cascade)"]
        AGENT["Agent DX (#174 Skill 50x5 & #319 --toolset memory)"]
    end

    subgraph L2["Layer 2: Retrieval, Scale & End-to-End QA"]
        VEC["Exact & Pre-Filtered Vector Scan (10k-100k, ReadCache + A2 + Track 2)"]
        WIKI["2WikiMultiHopQA Full 12,576 (Text + Vector + Graph Paths)"]
        LME["LongMemEval-S 500 Qs & PersonaMem-32k (16 MiB Budget)"]
        QA["End-to-End QA: $0 Local GPU (Sec 5) & Canonical Cloud-LLM / MemoryArena (Sec 9)"]
    end

    subgraph L3["Layer 3: Durability & Filesystem Qualification (R-318)"]
        KVM["QEMU/KVM ext4 Power Cuts (18 cuts, e2fsck -fn)"]
        LFS["Docker LazyFS Unflushed-Byte Drops (22 cases + neg control)"]
        SYNC["Sync-Order strace Proof (just verify-sync-order)"]
        D8["Linux fstatfs Guard (D8: Refuse FUSE/Network Fail-Closed)"]
    end

    CORE["SpaceJar Unified Core (sjctl / sjd, Store Format 3)"]
    RECEIPTS["SHA-256 Sealed Receipt Bundles"]

    CORE --> L1
    CORE --> L2
    CORE --> L3
    L1 --> RECEIPTS
    L2 --> RECEIPTS
    L3 --> RECEIPTS
```

---

## 1. C1–C8 Capability Matrix (9 Self-Hosted Systems)

All nine systems were evaluated through the identical language-neutral `sj-eval/capability-adapter/v1` NDJSON protocol (`stage1b-capabilities-6dd0c8b2`, commit `6dd0c8b2`, historical `0.2.0` baseline). Every competitor was configured with its strongest documented native security, durability, and retrieval features enabled (OpenSearch Security Plugin RBAC, Qdrant HS256 JWT RBAC + `wait=True`, Cognee `ENABLE_BACKEND_ACCESS_CONTROL=true`, FalkorDB `--appendonly yes --appendfsync always`, SQLite `WAL` + `synchronous=FULL`). Zero systems were `NOT_MEASURED`.

| Cap | Capability | SJ (`0.2.0` / `6dd0c8b2`) | OpenSearch (`2.19.2`) | Qdrant (`v1.13.6`) | SQLite FTS5 (`3.45.1`) | Mem0 (`2.2.1`) | Graphiti (`1.0.1` + FalkorDB `4.8.4`) | Cognee (`1.6.17`) | Letta (`0.16.8`) | TencentDB MemoryCore (`0.1.0`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **C1** | Correction / retraction lineage | **PASS** | UNSUP | UNSUP | UNSUP | FAIL | FAIL | UNSUP | UNSUP | UNSUP |
| **C2** | As-of / bitemporal historical query | **PASS** | UNSUP | UNSUP | UNSUP | UNSUP | FAIL | UNSUP | UNSUP | UNSUP |
| **C3** | Byte-exact source citations (SHA-256) | **PASS** | UNSUP | UNSUP | UNSUP | UNSUP | UNSUP | UNSUP | UNSUP | UNSUP |
| **C4** | Delete / retraction propagation *(1)* | **PASS** | FAIL | FAIL | FAIL | **PASS** | **PASS** | FAIL | FAIL | FAIL |
| **C5** | Read-your-writes consistency | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** |
| **C6** | Retry idempotency & conflict refusal | **PASS** | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL |
| **C7** | Cross-principal isolation & negatives | **PASS** | **PASS** | **PASS** | UNSUP | FAIL | FAIL | **PASS** | FAIL | FAIL |
| **C8** | Crash-after-ack durability *(2)* | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) | **CAVEAT** (`flushed`) |
| **Totals** | **PASS / CAVEAT / FAIL / UNSUP** | **7 / 1 / 0 / 0** | 2 / 1 / 2 / 3 | 2 / 1 / 2 / 3 | 1 / 1 / 2 / 4 | 2 / 1 / 3 / 2 | 2 / 1 / 4 / 1 | 2 / 1 / 2 / 3 | 1 / 1 / 3 / 3 | 1 / 1 / 3 / 3 |

Key empirical observations from the adapter audit:

- **C1 / C2:** Mem0 and Graphiti cleanly suppressed retracted values from current reads, but lacked `replacement_claim_id` lineage links in their history schemas. In C2, Graphiti `1.0.1` exposed an upstream bug: `SearchMethod.bm25` respected `created_at <= snap_v1`, whereas `SearchMethod.cosine_similarity` on FalkorDB `v4.8.4` leaked future `prod_v2` edges despite passing official `SearchFilters`.
- **C4:** OpenSearch, Qdrant, SQLite FTS5, Letta, and MemoryCore all deleted the item cleanly from current reads and search, but hard deletion erased `explain` retraction lineage; Cognee raised `NoDataError (404)` after deleting the sole document in the dataset. Mem0 (`history` event `DELETE`) and Graphiti (`expired_at`) passed C4.
- **C6:** Deterministic IDs/upserts in OpenSearch, Qdrant, SQLite, Graphiti, and Cognee deduplicated identical replays, but silently overwrote or accepted conflicting payloads reusing the same `idempotency_token`. Mem0 returned an empty receipt (`results: []`) on replay; Letta and MemoryCore allocated fresh IDs on replay.
- **C7:** SpaceJar (mTLS X.509 certificates + `spacejar-memory-policy` v1), OpenSearch Security Plugin, Qdrant HS256 JWT RBAC, and Cognee (`ENABLE_BACKEND_ACCESS_CONTROL=true`) passed all 7 cross-principal, scope-fuzzing, spoofing, and filter-injection subchecks. Mem0, Graphiti, Letta, and MemoryCore rely on caller-supplied scope filters without per-principal RBAC enforcement.

**Capability scope notes:**

- *(1) C4 protocol scope:* Within the cross-system `sj-eval/capability-adapter/v1` protocol, C4 evaluates **claim-level retraction propagation without replacement** across entity retrieval, text search, and `explain` lineage so external systems are judged fairly without requiring custom source-cascade RPCs. SpaceJar's reference-counted multi-source cascade proposals (`#158`) are verified separately in `crates/sj-eval/tests/eval_source_explain/` (`just test`).
- *(2) C8 protocol scope:* Within `sj-eval-capabilities`, C8 exercises **abrupt process kill (`SIGKILL` / `docker kill`) and restart** (`flushed_writes_only`) for all 9 systems; it never claims physical power-loss or unflushed-write proof from a process kill. SpaceJar's `#41` QEMU/KVM `ext4` power-cut, Docker LazyFS unflushed-write, and D8 filesystem-guard qualification are reported separately in [Section 7](#7-durability--filesystem-qualification-41--r-318).

---

## 2. Exact & Pre-Filtered Vector Search vs Qdrant `v1.13.6`

### 2.1 Warm Persistent `sjd` vs Qdrant `v1.13.6` (`10k` / `15k` / `50k × 768d`)

Dataset: `xanhho/2WikiMultihopQA` passages embedded with `nomic-embed-text:latest` (`768d`, cosine, `1,000` queries × `3` runs, `top_k = 10`, `10%` filter selectivity, single-client sequential). Across three commits, SpaceJar progressed from uncached exact scan (`5ea7afbc`) -> bounded immutable `ReadCache` + fast `f64` dot-product scan (`ba772bd4`) -> cached per-snapshot entity-type and predicate/valid-time pre-filters (`96e9db4e`, Track A2).

| Scale | Mode | System / Revision | Recall@10 | Server p50 (ms) | Server p95 (ms) | E2E p50 (ms) | E2E QPS | Peak RSS (MiB) | Cold 1st Query (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **10k** | Unfiltered | SJ Exact (`5ea7afbc` baseline) | `1.0000` | `107.79` | `110.97` | `149.18` | `6.8` | — | — |
| **10k** | Unfiltered | SJ Exact (`ba772bd4` ReadCache) | `1.0000` | `0.90` | `1.37` | `1.17` | `698.8` | `40.7` | `115.3` |
| **10k** | Unfiltered | **SJ Exact (`96e9db4e` Track A2)** | **`1.0000`** | **`0.92`** | **`1.29`** | **`1.10`** | **`771.7`** | `40.9` | `102.8` |
| **10k** | Unfiltered | Qdrant `v1.13.6` Exact (`ba772bd4`) | `1.0000` | `0.90` | `1.53` | `2.75` | `358.4` | — | — |
| **10k** | Unfiltered | Qdrant `v1.13.6` HNSW (`ba772bd4`) | `1.0000` | `0.89` | `1.58` | `2.82` | `351.4` | — | — |
| **10k** | Filtered 10% | SJ `entity_types` (`ba772bd4` pre-A2) | `1.0000` | `10.62` | `11.41` | `11.32` | `85.9` | `44.8` | `131.5` |
| **10k** | Filtered 10% | **SJ `entity_types` (`96e9db4e` Track A2)** | **`1.0000`** | **`1.21`** | **`1.98`** | **`1.77`** | **`501.4`** | `47.9` | `116.5` |
| **10k** | Filtered 10% | **SJ `predicates+valid_at` in-window (`96e9db4e`)** | **`1.0000`** | **`1.18`** | **`1.83`** | **`1.73`** | **`505.7`** | `55.4` | `121.0` |
| **10k** | Filtered 0% | **SJ `predicates+valid_at` out-of-window (`96e9db4e`)** | **`1.0000`** | **`0.70`** | **`1.59`** | **`1.18`** | **`696.5`** | `17.1` | `12.2` |
| **10k** | Filtered 10% | Qdrant `v1.13.6` Exact (`ba772bd4`) | `1.0000` | `0.66` | `1.12` | `2.52` | `393.9` | — | — |
| **15k** | Unfiltered | SJ Exact (`5ea7afbc` -> `ba772bd4`) | `1.0000` | `165.14 -> 1.27` | `170.00 -> 1.66` | `206.45 -> 1.46` | `4.9 -> 605.3` | `55.7` | `166.6` |
| **15k** | Unfiltered | Qdrant `v1.13.6` Exact (`ba772bd4`) | `1.0000` | `1.10` | `1.80` | `3.24` | `303.4` | — | — |
| **50k** | Unfiltered | SJ Exact (`5ea7afbc` baseline) | `NOT_MEASURED` *(1)* | — | — | — | — | — | — |
| **50k** | Unfiltered | SJ Exact (`ba772bd4` ReadCache) | `1.0000` | `4.08` | `5.01` | `4.35` | `215.5` | `159.7` | `523.1` |
| **50k** | Unfiltered | **SJ Exact (`96e9db4e` Track A2)** | **`1.0000`** | **`3.90`** | **`4.81`** | **`4.21`** | **`219.4`** | `159.9` | `516.2` |
| **50k** | Unfiltered | Qdrant `v1.13.6` Exact (`ba772bd4`) | `1.0000` | `2.30` | `2.96` | `4.29` | `230.7` | — | — |
| **50k** | Unfiltered | Qdrant `v1.13.6` HNSW (`ba772bd4`) | `0.9718` | `1.25` | `1.97` | `3.26` | `299.9` | — | — |
| **50k** | Filtered 10% | SJ `entity_types` (`ba772bd4` pre-A2) | `1.0000` | `51.15` | `52.27` | `51.84` | `19.2` | `184.5` | `582.3` |
| **50k** | Filtered 10% | **SJ `entity_types` (`96e9db4e` Track A2)** | **`1.0000`** | **`1.54`** | **`2.10`** | **`1.76`** | **`504.0`** | `200.1` | `591.9` |
| **50k** | Filtered 10% | **SJ `predicates+valid_at` in-window (`96e9db4e`)** | **`1.0000`** | **`1.93`** | **`2.68`** | **`2.13`** | **`424.0`** | `247.4` | `638.5` |
| **50k** | Filtered 0% | **SJ `predicates+valid_at` out-of-window (`96e9db4e`)** | **`1.0000`** | **`0.80`** | **`1.82`** | **`1.36`** | **`579.4`** | `51.7` | `74.5` |
| **50k** | Filtered 10% | Qdrant `v1.13.6` Exact (`ba772bd4`) | `1.0000` | `0.98` | `1.71` | `2.90` | `337.3` | — | — |
| **50k** | Filtered 10% | Qdrant `v1.13.6` HNSW (`ba772bd4`) | `1.0000` | `0.98` | `1.64` | `2.91` | `337.3` | — | — |

*(1) At `5ea7afbc`, `50k × 768d` exceeded SpaceJar's old `64 MiB` contiguous-block vector read cap (`NOT_MEASURED`). Blocked streaming + `ReadCache` in `ba772bd4` and Track A2 pre-filter caching in `96e9db4e` removed this ceiling.*

Takeaways:

- **Pre-filter speedup:** Track A2 (`96e9db4e`) reduced `50k` 10%-filtered `entity_types` server p50 from `51.15 ms` to **`1.54 ms`** (`33.2×`) and E2E p50 to **`1.76 ms`**, outperforming Qdrant `v1.13.6` Exact E2E (`2.90 ms`) by **`1.65×`** at identical `1.0000` exact Recall@10.
- **Cold-start vs warm steady-state:** The first query after opening a cold store populates the immutable per-snapshot `ReadCache` (`102.8–121.0 ms` at `10k`; `516.2–638.5 ms` at `50k`). Subsequent queries on `sjd` hit the warm cache (`0.70–3.90 ms` server p50).
- **Exact vs approximate:** On `50k` unfiltered, Qdrant HNSW is faster on server latency (`1.25 ms` vs `3.90 ms`) and E2E (`3.26 ms` vs `4.21 ms`), at `0.9718` Recall@10 vs SpaceJar's exact `1.0000`.

### 2.2 High-Dimensional Scale Proofs (`11,500 × 1,536d` & `100,000 × 1,536d`)

**Automated `just eval vector-scale` (`11,500 × 1,536d`, `67.38 MiB` (`70,656,000` B) raw vectors, cold CLI fresh process per query, `96e9db4e`):** `7/7 PASS`.

| Case | Outcome | Recall@10 | Exact Order | Leaks | Scored | Bytes Read | p50 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `unfiltered_11500x1536d` | PASS | `1.0000` | `true` | `0` | `11,500` | `96,084,736` | `204.0` |
| `filter_entity_type_needle_1pct` | PASS | `1.0000` | `true` | `0` | `115` | `98,604,544` | `871.4` |
| `filter_predicate_active_window_valid_at_1pct` | PASS | `1.0000` | `true` | `0` | `115` | `96,803,072` | `207.4` |
| `negative_sub_block_budget_1mib` | PASS | — | — | `0` partial | — | `ERROR_CODE_READ_BUDGET_EXCEEDED` | `5.2` |
| `positive_provably_empty_short_circuit` | PASS | `1.0000` | `true` | `0` | `0` | `162,048` | `17.6` |
| `positive_other_tenant_visibility` | PASS | `1.0000` | `true` | `0` | `1` | `12,544` | `2.8` |
| `cli_vs_mcp_filtered_parity` | PASS | `1.0000` | `true` | `0` | `50` | `96,803,072` | `238.6` |

**`100,000 × 1,536d` High-Scale Exact Vector Proof (`ba772bd4` before vs `e1b433bd` / `a666759d` Track 2 after; `585.94 MiB` (`614,400,000` B) raw vectors, `5,461.89 MiB` disk, `125.2 s` ingest+compact incl. `17.4 s` compact at `a666759d`, seed `15420261221`):**

Track 2 (`e1b433bd` / `a666759d`, PR `#560`) added 8-way `exact_dot8_f64` scoring (up to 32 threads), prefix-pinned partial vector slabs (pinning the fitting prefix blocks in RAM and streaming the tail without LRU thrashing), a lazy `1024 MiB` vector `ReadCache` default, and `--read-cache-vector-mib` / `SJ_READ_CACHE_VECTOR_MIB` (`0..=65536 MiB`).

| Revision / Vector Cache Mode | Case (`top_k = 10`) | Recall@10 | Exact Top-10 | Leaks | Scored | Warm Srv p50 (ms) | Warm Srv p95 (ms) | Warm E2E p50 (ms) | Cold 1st Srv (ms) | `ReadStats` (`bytes_read` / objs) | `sjd` RSS / Peak HWM (MiB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ba772bd4` (old `512 MiB` cap) | `1_unfiltered_100k_1536d` (`20` Qs) | `1.0000` | `20/20` | `0` | `100,000` | `1,964.8` | — | — | `1,995.1` | — | `— / 533.5` |
| `ba772bd4` (old `512 MiB` cap) | `2_entity_types_1pct` (`20` Qs) | `1.0000` | `20/20` | `0` | `1,000` | `1,990.7` | — | — | `2,017.7` | — | `— / 577.5` |
| `ba772bd4` (old `512 MiB` cap) | `3_predicates_valid_at_1pct` (`20` Qs) | `1.0000` | `20/20` | `0` | `1,000` | `1,904.0` | — | — | `1,910.3` | — | `— / 577.6` |
| **`e1b433bd` (`a666759d`, default `1024 MiB`)** | **`1_unfiltered_100k_1536d` (`20` Qs)** | **`1.0000`** | **`20/20`** | **`0`** | `100,000` | **`11.08`** (`177.3×`) | `13.14` | **`12.04`** | `2,161.7` | `835,268,864` / `1` | `608.55 / 608.55` |
| **`e1b433bd` (`a666759d`, default `1024 MiB`)** | **`2_entity_types_1pct` (`20` Qs)** | **`1.0000`** | **`20/20`** | **`0`** | `1,000` | **`1.905`** (`1,045×`) | `2.455` | **`2.469`** | `198.0` | `855,953,920` / `2` | `654.10 / 654.10` |
| **`e1b433bd` (`a666759d`, default `1024 MiB`)** | **`3_predicates_valid_at_1pct` (`20` Qs)** | **`1.0000`** | **`20/20`** | **`0`** | `1,000` | **`1.934`** (`984.5×`) | `2.397` | **`2.291`** | `10.37` | `840,672,000` / `3` | `654.46 / 654.46` |
| `e1b433bd` (`a666759d`, partial `256 MiB`) | `1_unfiltered_100k_1536d` (`10` Qs) | `1.0000` | `10/10` | `0` | `100,000` | **`1,099.1`** (zero cliff) | `1,148.7` | `1,100.5` | `2,054.7` | `835,268,864` / `1` | `272.60 / 272.60` |
| `e1b433bd` (`a666759d`, partial `256 MiB`) | `2_entity_types_1pct` (`5` Qs) | `1.0000` | `5/5` | `0` | `1,000` | `1,111.4` | `1,161.4` | `1,112.8` | `1,192.3` | `855,953,920` / `2` | `320.84 / 320.84` |
| `e1b433bd` (`a666759d`, partial `256 MiB`) | `3_predicates_valid_at_1pct` (`5` Qs) | `1.0000` | `5/5` | `0` | `1,000` | `1,055.1` | `1,064.9` | `1,056.1` | `1,021.7` | `840,672,000` / `3` | `321.25 / 321.25` |
| `e1b433bd` (`a666759d`, disabled `0 MiB`) | `1_unfiltered_100k_1536d` (`5` Qs) | `1.0000` | `5/5` | `0` | `100,000` | `1,896.9` | `1,922.6` | `1,898.0` | `1,959.2` | `835,268,864` / `1` | `19.48 / 19.48` |

Additional `100,000 × 1,536d` invariant checks verified in `track2-100k-bench-a666759d`:

- **`4_negative_sub_block_1mib` (`default_1024mib` & `partial_256mib`):** PASS (`error_code = 24`, `ERROR_CODE_READ_BUDGET_EXCEEDED`, `"the query needs more than its read budget of 1048576 bytes"`, `0` partial results).
- **`5_positive_provably_empty_1mib` (`default_1024mib`):** PASS (`0.290 ms` srv / `0.854 ms` E2E, `590,592` bytes read vs `4.34 ms` at `ba772bd4`).
- **`6_live_sjctl_cli_parity_smoke` (`default_1024mib`):** PASS (`5,974.85 ms` cold CLI wall, `exact_id_order_match = true`).
- **Contract invariance across cache sizes:** `q0_top10_eids`, `Recall@10` (`1.0000`), `0` retired/other-tenant trap leaks, and exact `ReadStats` are bit-for-bit identical across `1024 MiB` and `256 MiB` for all three cases (`835,268,864` / `1`, `855,953,920` / `2`, and `840,672,000` bytes / `3` objects opened), and across `0 MiB` for `1_unfiltered_100k_1536d` (`835,268,864` bytes / `1` object opened), with zero transient memory spikes (`rss == peak_hwm` at every checkpoint).

**Scale boundary above `1 GiB`:** At the lazy `1024 MiB` default, `100,000 × 1,536d` (`585.94 MiB` raw) stays warm in `sjd` (`11.08 ms` unfiltered, `1.905–1.934 ms` 1%-filtered). Corpora exceeding the configured vector cache budget (`>= 1 GiB` at default, modeled above by `partial_256mib`) degrade smoothly via prefix-pinned partial slabs (`1,099.1 ms` vs `1,896.9 ms` uncached `0 MiB`, zero thrashing cliff), and operators can raise the budget up to `65536 MiB` via `--read-cache-vector-mib` / `SJ_READ_CACHE_VECTOR_MIB`. For `1M+` vectors or high-concurrency workloads where approximate recall is acceptable, dedicated ANN indexes remain faster and official multi-concurrency `VectorDBBench` remains open.

---

## 3. Multi-Hop Evidence Recall (`2WikiMultiHopQA`)

Dataset: `xanhho/2WikiMultihopQA` (`Apache-2.0`), full dev split (**`12,576` questions**, **`54,957` unique passages**, **`104,296` directed mention edges**) and stratified Tier A (**`2,500` questions**, **`14,039` passages**, **`8,393` edges**). Embeddings: `nomic-embed-text:latest` (`768d`).

### 3.1 Full Dev Split (`12,576` Questions / `54,957` Passages)

| Arm (Revision) | R@5 | R@10 | All@5 | All@10 | NDCG@10 | MRR@10 | `bridge_cmp` All@10 | Srv p50 (ms) | E2E p50 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **SJ Native Hybrid Text+Vec+Paths (`ba772bd4`)** | **`85.20%`** | **`93.40%`** | **`66.41%`** | **`84.76%`** | **`0.8719`** | `0.9481` | **`70.34%`** | `12.64` | `13.42` |
| SJ Native Hybrid Vec+Paths (`ba772bd4`) | `81.69%` | `90.44%` | `59.69%` | `77.54%` | `0.8462` | `0.9556` | `48.96%` | `10.37` | `11.06` |
| SJ Vector Exact (`ba772bd4`) *(1)* | `67.79%` | `70.60%` | `37.12%` | `41.43%` | `0.7374` | **`0.9559`** | `0.25%` | `4.54` | `4.92` |
| SJ Lexical (`ba772bd4`; `5ea7afbc` `66.75 ms` srv) | `59.10%` | `63.40%` | `26.36%` | `31.58%` | `0.6419` | `0.8588` | `0.91%` | `7.48` | `8.59` |
| SJ Lexical + Paths (`5ea7afbc` baseline) | `60.91%` | `65.39%` | `29.97%` | `35.11%` | `0.5909` | `0.7213` | `1.13%` | `86.41` | `232.93` |
| Qdrant `v1.13.6` Dense HNSW (pinned `5ea7afbc`) | `63.23%` | `65.82%` | `34.30%` | `38.40%` | `0.6919` | `0.9142` | `0.18%` | `2.08` | `45.15` *(2)* |
| SQLite FTS5 (pinned `5ea7afbc`) | `63.50%` | `68.32%` | `29.74%` | `36.82%` | `0.6928` | `0.9235` | `0.91%` | `90.97` | `90.99` |
| Tantivy BM25 `dictionary-v1` (pinned `5ea7afbc`) | `59.10%` | `63.40%` | `26.36%` | `31.58%` | `0.6419` | `0.8588` | `0.91%` | **`1.14`** | **`2.13`** |

### 3.2 Stratified Tier A (`2,500` Questions / `14,039` Passages)

| Arm (Revision) | R@5 | R@10 | All@5 | All@10 | NDCG@10 | `bridge_cmp` All@10 | Srv p50 (ms) | E2E p50 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **SJ Native Hybrid Text+Vec+Paths (`ba772bd4`)** | **`92.52%`** | **`96.23%`** | **`82.20%`** | **`90.44%`** | **`0.9149`** | **`79.34%`** | `3.69` | `4.12` |
| SJ Native Hybrid Vec+Paths (`ba772bd4`) | `90.74%` | `94.67%` | `77.68%` | `86.88%` | `0.9119` | `70.20%` | `2.63` | `2.95` |
| SJ Vector Exact (`ba772bd4`; `5ea7afbc` `172.54 ms` srv) | `70.93%` | `73.48%` | `42.00%` | `45.84%` | `0.7645` | `0.18%` | `1.26` | `1.47` |
| Qdrant `v1.13.6` Dense Exact (pinned `5ea7afbc`) | `70.93%` | `73.48%` | `42.00%` | `45.84%` | `0.7645` | `0.18%` | `0.99` | `43.93` *(2)* |
| Qdrant `v1.13.6` Dense HNSW (pinned `5ea7afbc`) | `70.93%` | `73.48%` | `42.00%` | `45.84%` | `0.7645` | `0.18%` | `1.25` | `44.17` *(2)* |
| SQLite FTS5 (pinned `5ea7afbc`) | `65.69%` | `70.77%` | `32.40%` | `40.32%` | `0.7142` | `0.91%` | `23.54` | `23.55` |
| Tantivy BM25 `dictionary-v1` (pinned `5ea7afbc`) | `61.46%` | `66.06%` | `28.92%` | `34.32%` | `0.6640` | `0.91%` | **`0.78`** | **`1.96`** |

**Notes:**

- *(1)* At `5ea7afbc`, `sj_vector_exact` was `NOT_MEASURED` on the full `54,957`-passage dev corpus because `~164 MiB` of vectors exceeded the old `64 MiB` cap. Blocked exact scans in `ba772bd4` unlocked the full dev corpus at `4.54 ms` server p50.
- *(2) Transport artifact disclosure:* On pinned `5ea7afbc` Bench C runs, Qdrant's Python REST client incurred a **`+43 ms` TCP delayed-ACK transport penalty** (`45.15 ms` E2E vs `2.08 ms` server p50 on Full dev; `44.17 ms` vs `1.25 ms` on Tier A). Compare **server-side `Srv p50`** (`2.08 ms` Qdrant HNSW vs `4.54 ms` SJ Vector Exact vs `12.64 ms` SJ Native Hybrid) for fair engine latency.

### 3.3 Paired Bootstrap Highlights & Exact `#141` Strict-CI Edge Case

- **vs Qdrant HNSW (Full `12,576`):** `sj_native_hybrid_text_vec` gains **`+46.37 pp` All@10** (`95% CI [+45.44, +47.28]`, `p = 0.0001`), `+27.58 pp` R@10 (`[+27.04, +28.13]`), and wins on both `2+` hop questions (`+57.77 pp` All@10) and `1`-hop direct `comparison` questions (`+10.59 pp` All@10).
- **Exact `#141` strict-CI disclosure (Full `12,576`, `sj_native_hybrid_text_vec` vs `sj_vector_exact`):** The `#141` keep-on-by-default rule requires `2+` hop gain strictly above `0` AND `1`-hop loss within `-1.00 pp`. On `R@10`, `2+` hops gain `+30.16 pp` (`[+29.61, +30.69]`) and `1`-hop changes by `-0.30 pp` (`[-0.59, -0.02]`) — **passes both point estimate and strict 95% CI**. On `All@10`, `2+` hops gain `+57.34 pp` (`[+56.27, +58.39]`) and `1`-hop changes by `-0.59 pp` (`[-1.18, -0.03]`) — **passes the point-estimate rule (`-0.59 pp > -1.00 pp`), while the strict 95% CI lower bound (`-1.18 pp`) exceeds `-1.00 pp` by `0.18 pp`**.

---

## 4. Conversational Memory Recall (`LongMemEval-S` & `PersonaMem-32k`)

### 4.1 `LongMemEval-S` (`500` Qs: `470` Answerable + `30` Abstain; `19,195` Sessions / `60,028` Chunks)

**Default `16 MiB` Read-Budget Proof (`ba772bd4` vs `5ea7afbc`):** Lifting the default read budget from `1 MiB` to `16 MiB` eliminated every default-budget refusal across all 500 questions — **`500/500` refusals -> `0/500` refusals** on both `sjctl` (no `--max-read-bytes` flag) and `sjd` gRPC (bytes read: p50 `2.74 MiB`, p95 `3.27 MiB`, max `3.70 MiB`). Re-verified on `96e9db4e` (`0/500` refusals, `500/500` top-10 and top-20 exact parity vs `ba772bd4`).

| Arm (Revision) | R@5 | R@10 | All@10 | NDCG@10 | MRR@10 | R@1k tok (`o200k_base`) | Mean Returned Tokens | Srv p50 (ms) | E2E p50 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **SJ 1-RPC Chunk-Unified (`ba772bd4`)** | `92.75%` | **`97.01%`** | **`93.83%`** | `0.9103` | `0.9131` | **`0.4135`** | **`7,341`** | `10.18` | `11.72` |
| **SJ 1-RPC Session+Chunk (`ba772bd4`)** | **`93.52%`** | **`97.02%`** | `93.19%` | **`0.9205`** | **`0.9309`** | `0.0303` | `26,817` | `9.75` | `10.95` |
| SJ 2-RPC Hybrid RRF (`ba772bd4`; `5ea7afbc` `67.36 ms` E2E) | `93.52%` | `97.02%` | `93.19%` | `0.9205` | `0.9309` | `0.0303` | `26,817` | `10.04` | `12.71` |
| SJ Vector Exact (`ba772bd4`; `5ea7afbc` `44.28 ms` E2E) | `90.02%` | `94.69%` | `90.85%` | `0.8785` | `0.8838` | `0.3989` | `6,885` | `0.80` | `1.31` |
| SJ Lexical Claim (`ba772bd4`; `5ea7afbc` `23.23 ms` E2E) | `90.99%` | `94.88%` | `90.21%` | `0.8953` | `0.9065` | `0.0303` | `26,820` | `9.16` | `11.31` |
| Qdrant `v1.13.6` Dense HNSW (pinned `5ea7afbc`) | `90.02%` | `94.69%` | `90.85%` | `0.8785` | `0.8838` | `0.3989` | `6,885` | `0.53` | `2.31` |
| SQLite FTS5 whole-session (pinned `5ea7afbc`) | `91.65%` | `95.43%` | `90.43%` | `0.9054` | `0.9200` | `0.0303` | `25,871` | `0.80` | **`0.82`** |
| Tantivy BM25 `dictionary-v1` (pinned `5ea7afbc`) | `90.99%` | `94.88%` | `90.21%` | `0.8953` | `0.9065` | `0.0303` | `26,820` | **`0.51`** | `1.93` |
| Oracle Ceiling (pinned `5ea7afbc`) | `99.89%` | `100.00%` | `100.00%` | `1.0000` | `1.0000` | `0.4764` | `1,345` | — | — |

**Transparent Chunk-Unified vs Session+Chunk trade-off:**

- **Schema difference:** The two 1-RPC hybrid arms use distinct ingest/entity schemas: **Chunk-Unified** co-locates lexical claims and `768d` dense vectors on `4,800`-character chunk entities so a single RPC returns focused chunks directly (`7,341` mean tokens), whereas **Session+Chunk** stores lexical claims on whole-session entities and aggregates chunk vectors back to whole sessions (`26,817` mean tokens). Note that Qdrant `v1.13.6` Dense HNSW and SJ Vector Exact are already chunk-indexed (`0.3989` `R@1k tok`, `6,885` mean tokens).
- **1-RPC Chunk-Unified** (`sj_native_hybrid_text_vec`) delivers **`13.63×` higher `R@1k tok`** (`0.4135` vs `0.0303`), **`3.65×` smaller returned prompts** (`7,341` vs `26,817` mean tokens), and `+0.64 pp` higher `All@10` (`93.83%` vs `93.19%`) at `11.72 ms` E2E p50 (`5.75×` faster than the old `67.36 ms` 2-RPC baseline).
- Relative to **1-RPC Session+Chunk** (`sj_native_hybrid_text_vec_session_agg`), Chunk-Unified trades **`-1.02 pp` NDCG@10** (`95% CI [-1.91, -0.18]`, `p = 0.0210`) and **`-1.77 pp` MRR@10** (`[-3.06, -0.56]`, `p = 0.0042`), while keeping `R@10` statistically identical (`-0.01 pp`, `p = 0.9801`).
- Both 1-RPC hybrid arms outperform Qdrant `v1.13.6` Dense HNSW across every quality metric (`+2.31` to `+2.32 pp` R@10, `+3.18` to `+4.20 pp` NDCG@10, `+2.93` to `+4.71 pp` MRR@10, all `p <= 0.0033`), while Qdrant, Tantivy, and SQLite remain faster in raw query latency (`0.51–0.80 ms` server p50).

### 4.2 Pre-Fix Local Baseline: `#172` `PersonaMem-32k` (`238` Preference-Evolution Qs, `6dd0c8b2`)

Run locally with `qwen2.5-coder:14b-32k` (`$0` spend, diagnostic baseline prior to the `16 MiB` default lift; see [Section 5.1](#51-172-personamem-32k-238-preference-evolution-qs-96e9db4e) for the post-fix `96e9db4e` `0/238` refusal + native hybrid run):

- **Retrieval parity (`W = ±2` turn window):** SpaceJar lexical `sjctl query search` matched Tantivy `dictionary-v1` identically (`0.0000` delta: `R@5 = 10.38%`, `R@10 = 17.00%`, `MRR@10 = 0.2733`, `Hit@10 = 59.66%`).
- **Downstream QA (`238` Qs, adequate read budget):** `sj_top5` scored **`71.01%`** (`169/238`, `+6.72 pp` over `no_memory` `64.29%`, exact McNemar `p = 0.0113`), matching `bm25_top5` (`71.43%`, `170/238`, `p = 1.0000`) and sitting within `1.68 pp` of `oracle_context` (`72.69%`, `173/238`, `p = 0.6177`). Under the old `1 MiB` default budget, `202/238` queries fell back to empty context (`67.65%` accuracy), motivating the `16 MiB` default verified in Section 5.1.

---

## 5. End-to-End Local GPU QA & LLM-Judged Evals (`$0` Spend, R-317)

Executed on ARM64 GB10 Linux workstation (NVIDIA GB10, Ollama `0.32.13`, `$0.00` external API spend, internal-only per internal engineering rulings R-317, receipt bundle `stage2-llm-evals-96e9db4e`, commit `96e9db4e`). Reader: `qwen2.5-coder:14b-32k` (`temperature = 0.0`, `seed = 42`). Binary correctness judge (LongMemEval only): `qwen2.5-coder:32b-32k` (`temperature = 0.0`, `seed = 42`). Canonical cloud-LLM evaluations on shipped `v0.4.2` (`LongMemEval-S` & `ZexueHe/MemoryArena`) are reported in [Section 9](#9-canonical-cloud-llm--stateful-agent-benchmarks-v042-270729da); cloud-LLM `2Wiki`/`PersonaMem` and paid `#319` Anthropic runs remain unmeasured / blocked.

### 5.1 `#172` `PersonaMem-32k` (`238` Preference-Evolution Qs, `96e9db4e`)

Exact apples-to-apples match with the `6dd0c8b2` protocol (`238` Qs: `139` `track_full_preference_evolution` + `99` `recalling_the_reasons_behind_previous_updates`, `33` shared contexts, `qwen2.5-coder:14b-32k`, exact multiple-choice option match, zero LLM judge).

- **Default `16 MiB` read-budget proof (`--max-read-bytes` omitted):** **`0/238` refusals** on both `sj_lexical` and `sj_native_hybrid_text_vec` (eliminating `202/238` refusals at `6dd0c8b2`'s old `1 MiB` default).
- **Native hybrid retrieval lift (`W = ±2` primary window, `8.32` mean dual-channel RRF hits/query):** `sj_native_hybrid_text_vec` improves every core retrieval metric over `sj_lexical` by **`+3.47` to `+8.82 pp` (`p <= 0.0301`; `p <= 0.0005` for `R@5`/`R@10`/`MRR@10`/`Hit@5`)**: `R@5` `10.38% -> 13.84%` (`+3.47 pp`, `p = 0.0001`), `R@10` `17.00% -> 21.26%` (`+4.26 pp`, `p = 0.0001`), `MRR@10` `0.2733 -> 0.3260` (`+5.27 pp`, `p = 0.0002`), `Hit@5` `43.28% -> 52.10%` (`+8.82 pp`, `p = 0.0005`), `Hit@10` `59.66% -> 65.13%` (`+5.46 pp`, `p = 0.0301`).

| Arm (`96e9db4e`, `n = 238`) | Default Refusals | R@5 (`±2`) | Hit@5 (`±2`) | Mean Ctx Tokens (`o200k_base`) | MC Accuracy (`n = 238`) | Wilson 95% CI | Delta vs `no_memory` (Exact McNemar `p`) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `no_memory` | — | — | — | `0` | `65.13%` (`155/238`) | `[58.87%, 70.90%]` | baseline |
| `sj_lexical` | **`0/238`** | `10.38%` | `43.28%` | `750.7` | **`70.59%`** (`168/238`) | `[64.51%, 76.01%]` | **`+5.46 pp`** (`p = 0.0410`, `24` up / `11` down) |
| **`sj_native_hybrid_text_vec`** | **`0/238`** | **`13.84%`** | **`52.10%`** | `778.1` | **`70.59%`** (`168/238`) | `[64.51%, 76.01%]` | **`+5.46 pp`** (`p = 0.0410`, `24` up / `11` down) |

By question type (`0` parse failures across all arms): on `recalling_the_reasons_behind_previous_updates` (`99` Qs), `sj_native_hybrid_text_vec` leads at `81.82%` (`81/99`) vs `sj_lexical` `78.79%` (`78/99`) and `no_memory` `74.75%` (`74/99`); on `track_full_preference_evolution` (`139` Qs), `sj_lexical` reaches `64.75%` (`90/139`) vs `sj_native_hybrid_text_vec` `62.59%` (`87/139`) and `no_memory` `58.27%` (`81/139`), yielding an exact overall tie between hybrid and lexical (`p = 1.00`, `9` up / `9` down).

### 5.2 `#141` `2WikiMultiHopQA` (`n = 500` Stratified Dev, Pure Normalized EM & Token F1, `96e9db4e`)

Stratified sample of `n = 500` questions from the full `12,576` dev split (seed `20261222`: `208` `compositional`, `121` `comparison`, `109` `bridge_comparison`, `62` `inference`), scored purely with official SQuAD/HotpotQA/2WikiMultiHopQA **Normalized Exact Match (EM) and Token F1** (zero LLM judge). Retrieval spot-check confirmed `10/10` exact top-10 parity between `96e9db4e` and `ba772bd4`.

| Arm (`n = 500`, `14b-32k` reader) | Retrieval R@10 / All@10 | Mean Ctx Tokens (`o200k_base`) | Normalized EM (95% CI) | Token F1 (95% CI) | `compositional` EM / F1 (`208`) | `bridge_cmp` EM (`109`) |
| --- | --- | --- | --- | --- | --- | --- |
| `no_memory` | — | `0` | `23.60%` `[20.00, 27.40]` | `27.77%` `[24.14, 31.51]` | `3.85%` / `7.57%` | `45.87%` |
| `sj_lexical` | `63.20%` / `30.40%` | `1,150.7` | `38.40%` `[34.20, 42.80]` | `42.61%` `[38.45, 46.78]` | `10.58%` / `14.02%` | `64.22%` |
| `qdrant_dense_hnsw` | `66.00%` / `39.20%` | `1,626.0` | `42.80%` `[38.40, 47.20]` | `48.25%` `[44.11, 52.41]` | `21.15%` / `26.47%` | `61.47%` |
| **`sj_native_hybrid_text_vec`** | **`93.55%` / `85.00%`** | **`1,227.6`** (`-24.5%` vs Qdrant) | **`56.40%`** `[52.00, 60.80]` | **`63.48%`** `[59.55, 67.46]` | **`41.83%` / `51.61%`** | **`75.23%`** |

Paired bootstrap (`n = 500`, `10,000` resamples):

- **vs `qdrant_dense_hnsw`:** **`+13.60 pp` EM** (`95% CI [+9.80, +17.60]`, `p = 0.0001`) and **`+15.23 pp` F1** (`[+11.33, +19.15]`, `p = 0.0001`), while using **`-24.5%` fewer context tokens** (`1,227.6` vs `1,626.0` `o200k_base` mean).
- **vs `sj_lexical`:** **`+18.00 pp` EM** (`[+14.20, +22.00]`, `p = 0.0001`) and **`+20.87 pp` F1** (`[+17.06, +24.80]`, `p = 0.0001`).
- **vs `no_memory`:** **`+32.80 pp` EM** (`[+28.00, +37.60]`, `p = 0.0001`) and **`+35.71 pp` F1** (`[+31.04, +40.40]`, `p = 0.0001`).

### 5.3 `#137` `LongMemEval-S` (`500` Qs: `470` Answerable + `30` Abstain, `96e9db4e`)

Full `500`-question evaluation (`qwen2.5-coder:14b-32k` reader, `num_ctx = 14336`, uniform `45,000`-character context ceiling; `qwen2.5-coder:32b-32k` binary correctness judge). Retrieval at `96e9db4e` verified **`0/500`** default-`16 MiB` refusals and `500/500` top-10/top-20 parity vs `ba772bd4`.

| Arm (`96e9db4e`, `500` Qs) | Raw Top-10 Tok (`o200k_base`) | Reader Ctx Tok (`o200k_base`) | Truncated Qs | Answerable Acc (`n = 470`, `32b` judge) | Prog. Abstain (`n = 30`) | `32b` Judge Abstain (`n = 30`) | Answerable False-Abstain (`FP / 470`) | Combined `500` (`judge470+prog30` / `judge500`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `no_memory` | `0` | `0` | `0/500` | `0.00%` (`0/470`) | `30/30` (`100.0%`) | `23/30` (`76.7%`) | `470/470` | `6.0%` / `4.6%` |
| `qdrant_dense_hnsw` | `6,885` | `7,125` | `0/500` | `26.38%` (`124/470`) | `29/30` (`96.7%`) | `23/30` (`76.7%`) | `299/470` | `30.6%` / `29.4%` |
| **`sj_native_hybrid_text_vec`** | `7,341` | **`7,580`** | **`0/500`** | **`30.85%`** (`145/470`) | **`29/30`** (`96.7%`) | `23/30` (`76.7%`) | `284/470` | `34.8%` / `33.6%` |
| `sj_lexical_claim` | `26,650` | `9,523` | **`500/500`** | `32.55%` (`153/470`) | `28/30` (`93.3%`) | `21/30` (`70.0%`) | `257/470` | `36.2%` / `34.8%` |

Paired comparisons & transparent local-model disclosures:

- **Equal-granularity win vs Qdrant HNSW:** At matched chunk granularity (`7,580` vs `7,125` reader tokens, `0/500` truncated, identical `29/30` programmatic abstention), `sj_native_hybrid_text_vec` outperforms `qdrant_dense_hnsw` on answerable accuracy by **`+4.47 pp`** (`30.85%` vs `26.38%`, `95% CI [+1.49, +7.45]`, exact McNemar **`p = 0.00549`**, `37` up / `16` down; all-500 judge `+4.20 pp`, `p = 0.00549`).
- **vs `sj_lexical_claim`:** The `-1.70 pp` difference (`30.85%` vs `32.55%`) is **not statistically significant** (exact McNemar `p = 0.332`, `95% CI [-4.68, +1.28]`, `22` up / `30` down), while `sj_lexical_claim` requires `9,523` vs `7,580` reader tokens (`sj_native_hybrid_text_vec` saves `20.4%` reader tokens; `sj_lexical_claim` is `+25.6%` larger even after truncating **`500/500`** queries from `26,650` raw top-10 tokens at the `45,000`-char ceiling).
- **Local `14b-32k` over-abstention & `32b-32k` judge strictness bias:** Absolute LongMemEval accuracy is heavily suppressed by `qwen2.5-coder:14b-32k` over-abstaining on answerable multi-session/temporal questions (**`FP = 257–299/470`** across retrieval arms: `single-session-assistant` reaches `92.86%` (`52/56`) on all three arms, `single-session-user` `56.25–76.56%`, `knowledge-update` `37.50–47.22%`, while `multi-session` drops to `5.79–9.92%`, `temporal-reasoning` to `1.57–4.72%`, and `single-session-preference` to `0.00–3.33%`). Separately, the `qwen2.5-coder:32b-32k` judge scored only `23/30` (`76.7%`) on `no_memory` `_abs` questions where programmatic verification confirmed `30/30` (`100.0%`) exact abstention. For canonical cloud-LLM `LongMemEval-S` evaluations (`openai/gpt-5-mini` / `gpt-4o-2024-08-06` official `temp=0` judge) on shipped `v0.4.2`, see [Section 9.1](#91-canonical-longmemeval-s-500--500-full-split--gpt-4o-control).

### 5.4 `#319` Memory Replacement (Track 3 Status & Live `96e9db4e` Schema Probe)

- **Pilot / matrix status:** **`SKIPPED / BLOCKED`** (strictly enforcing internal engineering rulings R-205/R-206: zero private fixture files copied to the ARM64 GB10 Linux workstation, zero private fixture prose quoted, zero external API calls). Claude Code CLI and the private `#319` fixture remain strictly on the local x86_64 workstation; local Ollama models were already disproved for `/v1/messages` `StructuredOutput` tool-call parsing in `stage1b-ollama-diagnostics-6dd0c8b2`. Unblocking requires an owner-authorized paid Anthropic API `Phase::Pilot` / `Phase::Full` run (R-210).
- **Live `96e9db4e` `sjctl mcp --toolset memory` probe:** `25 -> 9` tools (`44,975 -> 18,025` B default JSON = **`-59.92%`**, `-26,950` B; `42,662 -> 17,103` B compact JSON), **`0` top-level `oneOf`/`anyOf`/`allOf` combinator violations**.

---

## 6. Agent DX & Tooling (`#174` & `#319`)

### 6.1 `#174` Paired `50 × 5` Skill Evaluation (`qwen2.5-coder:14b-32k`, `250` Pairs)

Evaluated on `50` tasks (`25` CLI + `25` MCP) × `5` seeds (`0` contamination violations confirmed by automated negative probes) comparing no skill, `skills/sj/SKILL.md` at `6dd0c8b2`, and updated SJ Agent Skill at `6e9570f6`:

| Slice (`n` pairs) | No Skill | With Skill (`6dd0c8b2`) | With Skill (`6e9570f6`) | Delta (`6e9570f6` vs `6dd0c8b2`) | Exact McNemar `p` |
| --- | --- | --- | --- | --- | --- |
| **Primary Clean (All 50 / `250` pairs)** | `2.0%` (`5/250`) | `64.4%` (`161/250`) | **`95.6%`** (`239/250`) | **`+31.2 pp`** (`78` up / `0` down) | `6.62e-24` |
| **Clean CLI (25 tasks / `125` pairs)** | `4.0%` (`5/125`) | `32.8%` (`41/125`) | **`95.2%`** (`119/125`) | **`+62.4 pp`** (`78` up / `0` down) | `6.62e-24` |
| **Clean MCP (25 tasks / `125` pairs)** | `0.0%` (`0/125`) | `96.0%` (`120/125`) | **`96.0%`** (`120/125`) | `0.0 pp` (`0` regressed) | `1.00` |
| **Strict-Valid (All 50 / `250` pairs)** | — | `58.8%` (`147/250`) | **`92.4%`** (`231/250`) | **`+33.6 pp`** (`84` up / `0` down) | `1.03e-25` |
| **Exact Target Match (All 50 / `250` pairs)** | — | `60.4%` (`151/250`) | **`91.6%`** (`229/250`) | **`+31.2 pp`** (`78` up / `0` down) | `6.62e-24` |

Against no-skill (`2.0%`), `6e9570f6` improves primary clean pass rate by **`+93.6 pp`** (`234` improved / `0` regressed, exact McNemar `p = 7.24e-71`; task-level majority-of-5 `1/50 -> 48/50`, `p = 1.42e-14`).

### 6.2 `#319` `sjctl mcp --toolset memory` & Symlink Isolation Fix (`6e9570f6`)

Aggregate instrumentation metrics only (per internal engineering rulings R-205/R-206, zero private fixture content is disclosed; see [Section 5.4](#54-319-memory-replacement-track-3-status--live-96e9db4e-schema-probe) for the live `96e9db4e` schema probe and pilot status):

| Metric | Before (`6dd0c8b2`, default full toolset) | After (`6e9570f6`, `sjctl mcp --toolset memory`) | Delta |
| --- | --- | --- | --- |
| **Full MCP `tools/list` schema** | `25` tools (`41,729` B compact JSON) | `9` tools (`17,099` B compact JSON) | **`-59.0%`** (`-24,630` B) |
| **Read-only MCP subset (`#319` harness)** | `16` SJ tools (`28,893` B; `20` total w/ 4 built-ins) | `7` SJ tools (`13,361` B; `11` total w/ 4 built-ins) | **`-53.8%`** (`-15,532` B) |
| **`--claude` symlink preflight isolation** | `correctness_failure` (`1` isolation violation) | **`passed`** (`0` isolation violations) | Resolved |
| **`llama3.1:8b` local canary completion** | `infrastructure_failure` (`0/1` completed) | **`passed`** (`1/1` completed, `0` isolation violations) | Flipped `0/1 -> 1/1` |
| **`llama3.1:8b` SJ canary input tokens** | `19,612` tokens | **`16,838`** tokens | **`-14.1%`** (`-2,774` tokens) |
| **Turn-matched 3-turn SJ/file token ratio** | `2.08×` (`19,591` vs `9,416`) | **`1.79×`** (`16,838` vs `9,416`) | `-0.29×` *(1)* |

*(1) The raw single-run SJ/file ratio (`0.96×`, `16,838` vs `17,511`) was confounded by the file arm taking 5 turns (3 `StructuredOutput` attempts) while SJ completed in 3 turns (1st-try `StructuredOutput`); the turn-matched 3-turn ratio (`1.79×`, Turn-1 ratio `1.88×`) is reported alongside it for transparency.*

---

## 7. Durability & Filesystem Qualification (`#41` + `R-318`)

Executed on merged `main` (`96e9db4e`, receipt bundle `track-ab-final-96e9db4e`) under internal engineering rulings R-318 and documented in SpaceJar operator guides:

| Qualification Layer | Harness & Configuration | Result | Key Verified Invariants |
| --- | --- | --- | --- |
| **1. Guest-VM Abrupt Power-Cut (`#41`)** | `just qa powerloss`: QEMU `8.2.2` + KVM (`/dev/kvm`, `aarch64`), guest Linux `6.8.0-147-generic`, raw `256 MiB` `ext4` (`data=ordered,barrier,journal_checksum`), `cache=none,aio=threads`, `8` barrier cuts (incl. `8,000 ms` delays) + `10` random cuts (seed `41`) | **PASS (`18/18` cuts, `0` violations)** | `45/45` acknowledged tokens bit-identical after final boot; `174/174` cited reads matched; `14` in-doubt batches cleanly resolved (`7` `in_flight` refused mutated replay with `ERROR_CODE_TOKEN_PAYLOAD_CONFLICT`, `7` `unknown` cleanly replayed); `e2fsck -fn` clean (`1262/65536` files, `0.0%` non-contiguous) |
| **2. Unflushed-Write Fault Injection (LazyFS)** | `scripts/powerloss/lazyfs/run-lazyfs.sh`: Docker container with pinned LazyFS `3edad01` (MIT) + `SJ_ALLOW_UNQUALIFIED_FS=1`; `4` post-commit `clear-cache+remount`, `9` barrier `clear-cache+SIGKILL`, `8` syscall-crash points, `1` final audit | **PASS (`22/22` cases, `0` violations)** | **Anti-false-positive negative control passed** (missing `fsync()` dropped `4096 B -> 0 B` on `clear-cache`; proper `fsync()` + dir `fsync()` retained `4096 B` bit-identically); `21/21` ack tokens, `235/235` cumulative receipts, `470/470` cited reads bit-identical *(1)* |
| **3. Live Filesystem Guard (Owner Decision D8)** | Linux `fstatfs(2)` on opened store root directory descriptor against a real mounted `fuseblk` (`0x65735546`) filesystem | **PASS (`6/6` cases, `0` violations)** | `sjctl init` refused when `SJ_ALLOW_UNQUALIFIED_FS` is unset, `"0"`, or `"true"` with `ERROR_CODE_UNSUPPORTED_PLATFORM` and **`0` directories created**; `sjctl init` and `sjctl status` succeed only with exact `"1"`, and reopening an existing store without `"1"` fails closed |
| **4. Directory Sync-Order Proof** | `just verify-sync-order` (`scripts/verify-sync-order.sh` `strace` verification inside `just ci`) | **PASS** | Verifies file-then-directory `fsync` ordering on `sjctl init` and `sjctl write` publication |

*(1) Per Ramos et al. (VLDB 2024), LazyFS models unflushed file-data loss in its user-space page cache, not directory-entry or inode metadata loss. Directory-entry durability and sync ordering are covered alongside LazyFS by `just qa powerloss` (QEMU/KVM `ext4` + `e2fsck -fn`) and `just verify-sync-order`.*

**Explicitly out of scope for durability claims:** physical storage-drive or RAID-controller volatile write caches that ignore flush barriers, background compaction/sweep interrupted by power loss, and distributed replication across nodes.

---

## 8. Honest Limitations & Open Work

1. **Exact vector scan vs approximate nearest-neighbor (ANN) at multi-gigabyte scale:** SpaceJar is an exact-recall scan engine (`1.0000` Recall@10), not an approximate nearest-neighbor service. With Track 2 (`e1b433bd` / `a666759d`), `100,000 × 1,536d` (`585.94 MiB` raw vectors) fits inside the lazy `1024 MiB` default vector `ReadCache` and runs at `11.08 ms` warm server p50 unfiltered (`1.905–1.934 ms` at 1% selectivity). For `>= 1 GiB` vector corpora that exceed the default budget, SpaceJar now pins fitting prefix blocks in RAM without LRU cliffing (`1,099.1 ms` at `256 MiB` vs `1,896.9 ms` at `0 MiB`) and allows operators to raise the vector cache up to `65536 MiB` via `--read-cache-vector-mib` / `SJ_READ_CACHE_VECTOR_MIB`. Dedicated ANN indexes (such as Qdrant HNSW) remain faster at `1M+` vectors or high concurrency when approximate recall is acceptable.
2. **Single-client vs multi-concurrency `VectorDBBench`:** Section 2 measures single-client sequential latency and QPS (`1,000` queries × `3` runs on `2WikiMultiHopQA` `768d`; `20`-query scale proof at `100k × 1,536d`). Official multi-concurrency `VectorDBBench` workloads (`1M+` vectors, `16–128` concurrent clients) remain open and have not been executed.
3. **Cold-start cache warming & `>= 1 GiB` streaming budget:** The first vector query after opening a cold store builds the per-snapshot `ReadCache` (`103–638 ms` at `10k–50k × 768d`; `2,162 ms` unfiltered at `100k × 1,536d`); single-shot cold `sjctl` CLI queries pay this cost on every invocation, whereas persistent `sjd` serves warm steady-state queries in `0.70–3.90 ms` (`10k–50k × 768d`) and `1.91–11.08 ms` (`100k × 1,536d`) server p50. Corpora `>= 1 GiB` above the `1024 MiB` default prefix-pin without cliffing and can be tuned via `--read-cache-vector-mib` / `SJ_READ_CACHE_VECTOR_MIB` up to `65536 MiB`, while ANN indexes and official multi-concurrency `VectorDBBench` remain open.
4. **Ingest throughput and on-disk footprint:** Because SpaceJar writes immutable content-addressed segments, cryptographic source-evidence spans, and a non-pruning outcome ledger, ingest time (`25.2 s` vs `20.1 s` Qdrant at `50k`; `575 s` vs `21.3 s` Qdrant for `54,957` 2Wiki passages with full graph+claims) and disk usage (`1.10 GiB` vs `0.68 GiB` at `50k`) are higher than pure vector or BM25 indexes without provenance or history.
5. **Local diagnostic LLMs (Section 5) vs cloud frontier LLMs (Section 9):** Section 5 (`96e9db4e`) used `$0` local Ollama models (`qwen2.5-coder:14b-32k`, `32b-32k` judge, `llama3.1:8b`), with `14b-32k` over-abstention (`FP = 257–299/470`) and `32b-32k` `_abs` strictness (`23/30` vs programmatic `30/30`) transparently disclosed in Section 5.3. Canonical cloud-LLM evaluations (`openai/gpt-5-mini`, `openai/gpt-4o-2024-08-06` reader & official `temp=0` judge) are now completed on shipped `v0.4.2` in [Section 9](#9-canonical-cloud-llm--stateful-agent-benchmarks-v042-270729da) and the dedicated study pages ([LongMemEval-V2 Small](longmemeval-v2.md), [LongMemEval-S](longmemeval-s.md), [MemoryArena](memoryarena.md)); the paid multi-replicate `#319` Anthropic matrix remains **`SKIPPED / BLOCKED`** pending separate owner authorization.
6. **Single-node architecture & durability boundaries:** SpaceJar targets a single node on a qualified local Unix filesystem (SpaceJar operator guides, Reference). Distributed consensus/replication, physical drive firmware/controller volatile caches, and sweep-during-power-loss are not qualified.

---

## 9. Canonical Cloud-LLM & Stateful Agent Benchmarks (`v0.4.2`, `270729da`)

Executed against the unmodified shipped `v0.4.2` (`270729da`) ARM64 release binaries on an ARM64 GB10 Linux workstation with `$0.00` ingest LLM cost (local GB10 embeddings via Ollama) and verbatim official `openai/gpt-4o-2024-08-06` (`temperature = 0`, 100% LLM-judged abstention, zero regex shortcuts) grading via OpenRouter. For the complete `v0.4.3` and `v0.4.2` benchmark pages with charts, ablations and citations, see [LongMemEval-V2 Small](longmemeval-v2.md), [LongMemEval-S](longmemeval-s.md), [MemoryArena](memoryarena.md), and [Reproducibility](reproducibility.md).

### 9.1 Canonical `LongMemEval-S` (`500 / 500` Full Split & `gpt-4o` Control)

| Run (`v0.4.2`, `$0` ingest LLM) | Scope | Embedder (`$0` GB10) | Reader / Packing | All-Gold `@K` | Overall | Answerable | Abstention | Mean Search | Eval Spend |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `canonical_gpt5mini_full10` | `500/500` | `nomic-embed-text` | `gpt-5-mini` `med`, top-10 unsorted | `93.83%` (`441/470`) | `85.40%` (`427/500`) | `85.11%` (`400/470`) | `90.00%` (`27/30`) | `11.37 ms` warm (`73.5 ms` cold) | `$4.06` |
| `canonical_gpt5mini_full15_chrono` | `500/500` | `nomic-embed-text` | `gpt-5-mini` `med`, top-15 chrono | `96.38%` (`453/470`) | `89.60%` (`448/500`) | `89.57%` (`421/470`) | `90.00%` (`27/30`) | `11.37 ms` warm (`73.5 ms` cold) | `$5.59` |
| **`lme500_qwen3_full15_gpt5mini_high`** | **`500/500`** | **`qwen3-embedding:0.6b`** | **`gpt-5-mini` `high`, top-15 chrono** | **`97.45%`** (`458/470`; `98.30%` `@20`) | **`91.80%`** (`459/500`, CI `[89.06%, 93.90%]`) | **`91.91%`** (`432/470`) | **`90.00%`** (`27/30`) | **`12.25 ms`** (`p50: 12.21`) | **`$6.44`** |
| `canonical_gpt4o_full10_chrono_n100` | `n=100` (`seed=42`) | `nomic-embed-text` | `gpt-4o-2024-08-06`, top-10 chrono | `91.49%` (`86/94`) | **`73.00%`** (`73/100`, CI `[63.57%, 80.73%]`) | `72.34%` (`68/94`) | `83.33%` (`5/6`) | `11.35 ms` warm | `$6.34` |

- **Per-category `500/500` (`qwen3` vs `nomic`):** `single-session-assistant` `100.00%` (`56/56`), `single-session-user` `98.44%` (`63/64`), `knowledge-update` `93.06%` (`67/72`), `temporal-reasoning` **`92.91%`** (`118/127`, **`+5.51 pp`**), `abstention` `90.00%` (`27/30`), `multi-session` **`85.95%`** (`104/121`, **`+3.31 pp`**), `single-session-preference` `80.00%` (`24/30`). Paired McNemar overall: `b=23/c=12`, net `+11` (`+2.20 pp`), two-sided `p = 0.0895` (zero regressions in any category).
- **Error X-Ray & negative ablations:** Only **`10 / 500` questions (`2.0%`; `10 / 41` misses)** lacked a gold session in top-15; **`28 / 41` misses (`68.3%`)** were `gpt-5-mini` reader synthesis misses with all gold sessions present (plus `3 / 41` abstention misses). On `n = 100` (`seed=42`), lossless SJ retrieval (`96.00%`, CI `[90.16%, 98.43%]`) outperformed lossy `gpt-5-nano` Two-Tier ingest (`58.00%`) and `gpt-5-nano` Map-Reduce (`49.00%`) by `+38` to `+47 pp`.

### 9.2 Official `ZexueHe/MemoryArena` (`formal_reasoning_phys` & `formal_reasoning_math`)

- **`formal_reasoning_math` (`40/40` papers, `354` subtasks, up to `16` steps; `openai/gpt-5-mini` `low` + verbatim `openai/gpt-4o-2024-08-06` judge; identical `qwen3-embedding:0.6b`):**
  - **`sj_v042_stateful_v2`** (shipped `v0.4.2` `sjctl` + symbol index + predecessor anchor + stateful `### BACKGROUND:` capture on official 2-method API, `$0` ingest LLM): **`33.62%`** micro (`119/354`, CI `[28.89%, 38.69%]`), **`28.06%`** deep `k>=5` (`55/196`), **`35.88%`** macro progress, **`27.50%`** final-step passrate (`11/40`), `2,136.8` avg / **`2,827`** max memory tok, `$1.94` total, `314/314` hybrid (`0` fallback), `66` symbol hits, `112` background captures, `173.6 ms` mean recall.
  - **`memoryarena_dense_rag`** (verbatim MemoryArena `top_k=3` baseline): `29.66%` micro (`105/354`, CI `[25.14%, 34.62%]`), `23.98%` deep `k>=5` (`47/196`), `32.34%` macro progress, `25.00%` passrate (`10/40`), `1,775.8` avg / `5,005` max memory tok, `$2.00` total.
  - **Paired significance & depth scaling:** **`+3.95 pp` micro (`14/354`, `b=29/c=15`, exact paired McNemar `p = 0.0488`)** and **`-43.5%` lower peak memory tokens**, with subtask margin widening monotonically with chain depth: `+2.22 pp` (`2–6` steps) → `+3.82 pp` (`7–10` steps) → **`+4.61 pp`** (`11–16` steps).
- **`formal_reasoning_phys` (`20/20` papers, `86` subtasks; `gpt-6.3-astra` `low`, `nomic-embed-text`, bundle `evals-v0.4.2-270729da`):** `75.00%` (`15/20`) 4-way passrate tie across `sj_v042_hybrid` (`71.88%` avg progress, `66.28%` micro), `memoryarena_bm25`, `memoryarena_dense_rag`, and `memoryarena_long_context`, with SJ achieving the lowest token footprint (`758.7` avg / `2,588` max tok) at `88.98 ms` mean recall.

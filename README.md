# SpaceJar

**A local-first, auditable graph and memory engine for AI agents. Every remembered claim traces to exact SHA-256 source bytes and keeps its correction history over time.**

`One local directory`  ·  `SHA-256 citations`  ·  `BM25 + Exact Vector + Graph`  ·  `2-tool MCP (3,011 B)`  ·  `$0 ingest LLM`

[What is SpaceJar?](#what-is-spacejar) · [Competency radar](#competency-profile) · [Leaderboard standing](#where-spacejar-stands-on-public-leaderboards) · [How to use it](#how-to-use-spacejar) · [Validation runbooks](docs/runbooks.md) · [Cite](#cite)

| [UI agent memory](docs/longmemeval-v2.md) | [Conversation memory](docs/longmemeval-s.md) | [Evidence recall](docs/longmemeval-s.md) | [Agent tasks](docs/memoryarena.md) |
| :---: | :---: | :---: | :---: |
| **+8.32** | **91.80%** | **97.45%** | **5 of 5** |
| LAFS gain | Correct answers | All gold @15 | Lower peak tokens |
| V2 Small · 451 Qs | S · 459/500 (`91.64%` macro) | S · 458/470 | vs dense RAG |

SpaceJar `v0.4.3` ran LongMemEval-V2 Small, Travel, Search and WebShop. Version `v0.4.2` ran LongMemEval-S, Math and Physics.

**What to watch.** On MemoryArena WebShop, SpaceJar trailed dense RAG by `0.036` mean reward. On Progressive Search, both systems solved `1/30` chains with GPT-4.1 mini. [See all five paired outcomes](docs/memoryarena.md).

---

## What is SpaceJar?

Most AI memory tools overwrite old facts in place, rely on lossy LLM summaries at write time, or store vector chunks with no link back to the original document. **SpaceJar** is a single-node, append-only **Format-3 knowledge graph and memory store** (`sjctl` CLI, native MCP server, and optional `sjd` gRPC server) built around four guarantees:

```text
  Original text / files          Append-only Format-3 directory          CLI · MCP · gRPC (sjd)
  ─────────────────────          ──────────────────────────────          ──────────────────────
  "Moving HQ: ship all   ──►  • SHA-256 verbatim Sources & byte spans ──► • Hybrid recall (BM25 +
   orders to Austin."         • Cited Claims + atomic Retractions          exact vectors + graph)
                              • Immutable Snapshots (as-of travel)       • Decoded quotes + hashes
                              • BM25 + Exact Vector + Graph indexes      • Full correction lineage
```

1. **Verifiable evidence, not bare snippets:** Every claim cites exact half-open byte spans inside SHA-256 content-addressed sources.
2. **Corrections without amnesia:** Updating a fact atomically retracts the old claim with a reason and replacement link, while pinned snapshots still answer *as-of* the earlier state.
3. **One hybrid engine, zero daemon required:** Use `sjctl` directly against a local folder or plug `sjctl mcp --toolset agent` into Claude Code / Cursor (`2` tools, `3,011 B` schema). Run `sjd` when you want warm sub-12 ms multi-query serving or mTLS RBAC.
4. **Zero-LLM ingest:** SpaceJar indexes verbatim records and optional external embeddings (`Ollama` or OpenAI-compatible) without calling a generative LLM at write time.

| When SpaceJar fits best | When another engine fits better |
| --- | --- |
| AI agents that need **citations, audit trails, retractions and as-of history** | **1M+ vector** high-concurrency workloads where approximate HNSW recall is acceptable |
| **Multi-hop entity/relation + text + vector** memory in one local store | Distributed multi-node clusters requiring active-active replication |
| **Low-overhead MCP memory** (`3,011 B` 2-tool schema, single local directory) | Workloads requiring physical row deletion / in-place erasure of committed claims |

This repository publishes evaluation harnesses, cryptographic receipts, charts and prebuilt Apache-2.0 Linux binaries. The engine source repository is private. See [Getting Started](docs/getting-started.md) for the complete user guide.

---

## Competency profile

The radar chart below plots **six head-to-head competencies measured on the same host and datasets** comparing SpaceJar against pinned Qdrant `v1.13.6` HNSW — showing both where SpaceJar leads (epistemic contracts, multi-hop graph recall, multi-hop QA, chat recall and filtered search) and where an approximate vector index stays faster (unfiltered raw vector scan).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/charts/competency-radar-dark.svg">
  <img src="assets/charts/competency-radar-light.svg" width="960" alt="Six-axis competency radar comparing SpaceJar vs Qdrant v1.13.6 HNSW across epistemic contracts (100% vs 29%), 2Wiki multi-hop recall (84.8% vs 38.4%), 2Wiki QA F1 (63.5% vs 48.3%), LongMemEval-S recall (97.0% vs 94.7%), 50k filtered E2E speed (100% vs 60%), and 50k unfiltered E2E speed (77% vs 100%).">
</picture>

[Full 9-system capability matrix, 100k vector scale & KVM/LazyFS durability report](docs/benchmarks.md)

---

## Where SpaceJar stands on public leaderboards

Each benchmark tests a different layer of agent memory. The table summarizes **what each score means** and **where it sits relative to published baselines** (as of `2026-12-30`; see [`docs/data/published.json`](docs/data/published.json)).

| Benchmark | What it actually tests | SpaceJar result | Standing vs published baselines | Status & audit link |
| --- | --- | --- | --- | --- |
| **[LongMemEval-V2 Small](docs/longmemeval-v2.md)** (`451` Qs, `v0.4.3`) | Remembering 200 multi-step Web & Enterprise UI trajectories and rejecting flawed premises across 1–200 s latency budgets | **`fast`:** `57.87% @ 0.436 s`<br>**`verified`:** `67.63% @ 10.832 s`<br>**LAFS gain:** **`+8.3175`** (`64.08` vs `55.76` ref) | **2.95× the gain of the `#1` published Small entry** (`AgentRunbook-C v2 Online`, `+2.823`); dominates `AgentRunbook-R` (`58.6% @ 26.9 s`) on both accuracy and latency; `AgentRunbook-C` still leads at `108.3 s` | Author-verified via official `step_1` + `step_2` validators & `7/7` privacy tests; official listing pending ([receipts](results/longmemeval-v2-small/)) |
| **[LongMemEval-S](docs/longmemeval-s.md)** (`500` Qs, `v0.4.2`) | Recalling facts, preference updates, temporal order and abstention across ~115k-token chat histories | **`91.80%`** (`459/500`, CI `[89.06%, 93.90%]`; `91.64%` 6-cat macro), **`97.45%`** all-gold @15, **`$0` ingest LLM**, `12.25 ms` search | Top tier on `gpt-5-mini` beside heavy-ingest-LLM `Mastra OM` (`94.87%` 6-cat macro, Gemini 2.5 Flash ingest). On `gpt-4o` (`n=100` control): **`73.00%`** vs published `Zep` `71.2%` & Full Context `60.2%` *(different protocols/samples)* | Official prediction file submitted ([LongMemEval#74](https://github.com/xiaowu0162/LongMemEval/issues/74)); 500 raw logs committed ([receipts](results/longmemeval-s/)) |
| **[ZexueHe/MemoryArena](docs/memoryarena.md)** (All 5 envs, `170` sessions) | Whether memory helps an agent finish chained tasks (Travel, Math, Physics, Search, WebShop) vs trivia QA | **Wins** Travel (`+5.34 pp` slots, `p=1.79e-7`) & Math (`+3.95 pp`, `p=0.0488`); **ties** Physics (`15/20`) & Search (`1/30`); **trails** WebShop (`-0.036`); **5/5 lower peak tokens** | Paired head-to-head against verbatim upstream `memoryarena_dense_rag` using identical local embeddings (`-4.5%` to `-65.5%` peak memory tokens) | Follow-up posted ([MemoryArena#7](https://github.com/ZexueHe/MemoryArena/issues/7#issuecomment-8218033144)); redacted receipts committed ([receipts](results/memoryarena/)) |
| **[System Capabilities C1–C8](docs/benchmarks.md)** (`9` self-hosted systems) | Epistemic contracts: lineage, as-of history, SHA-256 citations, retraction, idempotency, RBAC & crash durability | **`7 PASS / 1 CAVEAT / 0 FAIL`**; `11.08 ms` `100k × 1,536d` warm scan; `18/18` KVM + `22/22` LazyFS cuts | **Highest contract pass count** across 9 tested systems (next closest: OpenSearch, Qdrant, Mem0, Graphiti, Cognee at `2 PASS / 1 CAVEAT` each) | Sealed internal receipts across historical revisions ([report](docs/benchmarks.md)) |

**What these scores mean in practice:**
- **Fast retrieval + optional verification scales cleanly:** On LongMemEval-V2 Small, both modes query the exact same local store. Adding `verified` (`10.8 s`) lifted flawed-premise detection by **+46 correct answers** (`42.19% → 78.12%`).
- **Lossless retrieval beats cheap LLM summarization:** On LongMemEval-S, storing verbatim sessions with local embeddings (`$0` ingest LLM) hit **97.45% all-gold @15** and **91.80% accuracy**, outperforming `gpt-5-nano` extraction (`58%`) and map-reduce (`49%`) by **+38 to +47 pp** on a paired `n=100` sample.
- **Structured memory cuts prompt spikes, with honest failure modes:** Across all five MemoryArena environments, peak memory tokens dropped `4.5%–65.5%`, while WebShop exposed a clear failure mode (aggressive non-terminal page clipping and noisy boilerplate entities — published unmodified).

### Latency vs accuracy frontier (`LongMemEval-V2 Small`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/charts/v2-frontier-dark.svg">
  <img src="assets/charts/v2-frontier-light.svg" width="960" alt="The verified mode exceeds AgentRunbook-R in accuracy at lower latency. AgentRunbook-C still leads at 108.3 seconds.">
</picture>

[Read V2 methods and category breakdown](docs/longmemeval-v2.md) · [Inspect `submission_overview.json`](results/longmemeval-v2-small/submission_overview.json) · [Upstream leaderboard](https://xiaowu0162.github.io/longmemeval-v2/)

### Task completion and token footprint (`ZexueHe/MemoryArena`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/charts/arena-pairs-dark.svg">
  <img src="assets/charts/arena-pairs-light.svg" width="960" alt="SpaceJar improved Travel slot and Math subtask accuracy. Physics paper pass and Search accuracy tied. WebShop mean reward fell from 0.3130 to 0.2773.">
</picture>

[Inspect all 5 cohorts, depth/category tables and redactions](docs/memoryarena.md) · [Inspect LongMemEval-S categories and ablations](docs/longmemeval-s.md)

---

## How to use SpaceJar

### 1. Run the 60-second local demo (zero daemon, zero API keys)

```sh
git clone https://github.com/epappas/sj-benchmarks.git && cd sj-benchmarks
./scripts/demo.sh
```

`scripts/demo.sh` downloads and SHA-256-verifies the `v0.4.3` Linux `x86_64` binary (cached locally after the first run), initializes a temporary store, stores a cited customer address, atomically corrects it, recalls both current truth and retraction history, and time-travels back to snapshot `v1`:

```text
▸ 4. Recall latest truth + full retraction lineage + SHA-256 citations
  ● standing  delivery_address = "42 Canal St, Austin"
    quote: "Moving HQ: ship all future orders to 42 Canal St, Austin." [28:85] sha256:a156692eb03a…
  ○ retracted delivery_address = "100 Harbor Way, Boston"  (Customer relocated headquarters)
    quote: "Customer confirmed delivery address: 100 Harbor Way, Boston." [26:86] sha256:0aa6d44a6908…

▸ 5. Time-travel as-of snapshot v1 (before the relocation)
  ● standing  delivery_address = "100 Harbor Way, Boston"
    quote: "Customer confirmed delivery address: 100 Harbor Way, Boston." [26:86] sha256:0aa6d44a6908…
  ○ retracted: none
```

Under the hood, the entire workflow is four `sjctl` commands:

```sh
export SJ_STATE="$PWD/store"
sjctl init --schema examples/quickstart/schema.json

# 1. Remember a cited fact
sjctl remember --subject "Acme Corp" --subject-type Customer \
  --predicate delivery_address --value "100 Harbor Way, Boston" \
  --quote "Customer confirmed delivery address: 100 Harbor Way, Boston."

# 2. Atomically correct it (retracts v1 with reason + new source quote)
sjctl remember --subject "Acme Corp" \
  --predicate delivery_address --value "42 Canal St, Austin" \
  --quote "Moving HQ: ship all future orders to 42 Canal St, Austin." \
  --replaces <CLAIM_ID> --reason "Customer relocated headquarters"

# 3. Recall latest truth + full retraction history + SHA-256 quotes
sjctl recall --query "Acme Corp"

# 4. Time-travel as-of snapshot v1
sjctl recall --query "Acme Corp" --snapshot <SNAPSHOT_V1>
```

Pass `--keep ./my-demo` to inspect the store interactively afterward, or `--raw` to print the full JSON response.

### 2. Attach SpaceJar to an AI coding agent over MCP (`3,011 B` schema)

Point Claude Code, Cursor, or any stdio MCP client at `sjctl mcp --toolset agent` to expose just two compact tools (`recall` and `remember`):

```json
{
  "mcpServers": {
    "spacejar": {
      "command": "/path/to/sj-0.4.3-x86_64-unknown-linux-gnu/sjctl",
      "args": ["--state", "/path/to/my-memory", "mcp", "--toolset", "agent"],
      "env": {
        "SJ_EMBED_URL": "http://127.0.0.1:11434/api/embed",
        "SJ_EMBED_MODEL": "qwen3-embedding:0.6b",
        "SJ_EMBED_DIM": "1024"
      }
    }
  }
}
```

Omit `env` for pure lexical/graph mode (`$0`, zero external dependencies), or keep it for automatic local hybrid BM25 + exact vector RRF via Ollama.

[Complete Getting Started guide (CLI, MCP toolsets, warm `sjd` server, `sjd-gpu`)](docs/getting-started.md)

---

## Validate the scores yourself

Run a complete cryptographic audit and metric recomputation offline in under 1 second (Python 3.10+, zero third-party packages, zero API keys):

```sh
git clone https://github.com/epappas/sj-benchmarks.git
cd sj-benchmarks
sha256sum -c SHA256SUMS.results
python3 scripts/verify_results.py
python3 scripts/generate_charts.py --check
```

Need a step-by-step guide to verify raw release logs, smoke-test the binary, or re-run any benchmark end-to-end?

| Step-by-step runbook | Cost / Time | What it verifies |
| --- | --- | --- |
| **[Runbook 1: Cryptographic & Metric Audit](docs/runbooks.md#runbook-1-audit-committed-receipts-and-recompute-scores)** | `$0` · `< 30 s` | `33/33` `SHA256SUMS.results`, every headline CI / `p`-value / LAFS integral, `12/12` SVGs, and the 902-row V2 release archive |
| **[Runbook 2: Shipped Binary & MCP Smoke Test](docs/runbooks.md#runbook-2-smoke-test-the-shipped-v043-binary-and-mcp-schema)** | `$0` · `~2 min` | Release checksums, live `remember` / `--replaces` / `recall` / `--snapshot` time travel, and exact `3,011 B` 2-tool MCP schema |
| **[Runbook 3: Re-Run LongMemEval-S & V2 Small](docs/runbooks.md#runbook-3-re-run-longmemeval-s-and-longmemeval-v2-small)** | Paid LLM API | Upstream `evaluate_qa.py` grading, Ollama embeddings, `spacejar_memory.py` two-mode harness, and `step_1`/`step_2` validators |
| **[Runbook 4: Re-Run MemoryArena (All 5 Envs)](docs/runbooks.md#runbook-4-re-run-zexuehememoryarena-all-5-environments)** | Paid LLM API | Local memory servers (`memoryarena_server.py`, `spacejar_ma_server.py`), all 4 paired runners, and redaction verification |

[Full verification scope, release assets & dataset pins](docs/reproducibility.md) · [License](LICENSE)

---

## Cite

Pappas, E. (2026). *SpaceJar public benchmarks, v0.4.2 and v0.4.3*. Evalon Labs.
[Repository](https://github.com/epappas/sj-benchmarks) · [BibTeX](docs/reproducibility.md#citation)

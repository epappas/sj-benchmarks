[SpaceJar](../README.md) / Validation & reproduction runbooks

# Step-by-step validation and reproduction runbooks

These four runbooks take you from a **30-second offline cryptographic audit** (`$0`) to **full end-to-end paid reruns** of every published benchmark.

| Runbook | Time & cost | Requirements | What it proves |
| --- | --- | --- | --- |
| [Runbook 1: Audit committed receipts](#runbook-1-audit-committed-receipts-and-recompute-scores) | `< 30 s` · `$0` | Git, Python 3.10+, `sha256sum` | All 33 receipt digests, every headline accuracy/CI/`p`-value/LAFS integral, 12 deterministic SVGs, and 902 raw V2 logs |
| [Runbook 2: Smoke-test shipped `v0.4.3` binary](#runbook-2-smoke-test-the-shipped-v043-binary-and-mcp-schema) | `~2 min` · `$0` | Linux `x86_64`, `curl`, Python 3 | Release SHA-256 integrity, live citations/retractions/as-of time travel, and exact `3,011 B` 2-tool MCP schema |
| [Runbook 3: Re-run LongMemEval-S & V2 Small](#runbook-3-re-run-longmemeval-s-and-longmemeval-v2-small) | Hours · Paid API | Ollama, upstream datasets, `OPENROUTER_API_KEY` | Independent end-to-end scoring with official harnesses & validators |
| [Runbook 4: Re-run MemoryArena (All 5 Envs)](#runbook-4-re-run-zexuehememoryarena-all-5-environments) | Hours · Paid API | `MEMORYARENA_REPO`, `faiss-cpu`, `pyserini`, Ollama, `OPENROUTER_API_KEY` | Head-to-head paired evaluation of SpaceJar vs verbatim `memoryarena_dense_rag` |

---

## Runbook 1: Audit committed receipts and recompute scores

**Goal:** Independently verify every file hash and recompute every published headline number from committed raw judgments and aggregates. **Zero API keys, zero pip installs, zero model downloads.**

### Step 1 — Clone the repository

```sh
git clone https://github.com/epappas/sj-benchmarks.git
cd sj-benchmarks
```

### Step 2 — Verify byte integrity of all 33 committed result files

```sh
sha256sum -c SHA256SUMS.results
```

**Expected output:** `33` consecutive `OK` lines and exit code `0`.

### Step 3 — Recompute all headline metrics from raw logs

Run with Python assertions enabled (do **not** pass `-O`):

```sh
python3 scripts/verify_results.py
```

**Expected output (`< 1 s`, exit code `0`):**

| Printed `[OK]` line | Independently recomputed from committed files |
| --- | --- |
| `SHA256SUMS.results verified (33 files)` | Re-hashes every file in `results/` directly in Python |
| `LongMemEval-S 500/500 (qwen3)` | `459/500 = 91.80%`, Wilson 95% CI `[89.06%, 93.90%]`, `458/470 = 97.45%` all-gold @15, 7/7 category counts, `10` ret / `28` syn / `3` abs misses |
| `LongMemEval-S 500/500 (nomic Opt A)` | `448/500 = 89.60%`; exact two-sided McNemar `b=23/c=12`, `p = 0.0895` |
| `LongMemEval-S gpt-4o control (n=100)` | `73/100 = 73.00%` |
| `LongMemEval-S n=100 ablations` | Lossless `96%`, two-tier nano `58%`, map-reduce nano `49%` |
| `LongMemEval-V2 Small (451/451)` | Weighted `240` web + `211` ent accuracy & latency, shared 100+100 haystack IDs, `0/902` truncations, exact log-latency LAFS `64.0823` vs `55.7648` (`+8.3175`) |
| `MemoryArena formal_reasoning_math` | `119/354 (33.62%)` vs `105/354 (29.66%)`, deep `k>=5`, 3 depth buckets, McNemar `b=29/c=15`, `p = 0.0488`, max tokens `2,827` vs `5,005` |
| `MemoryArena formal_reasoning_phys` | `15/20 = 75.00%` 4-way passrate tie (`57/86` vs `61/86` / `61/86` / `62/86`), redaction assertions |
| `MemoryArena group_travel_planner` | `24.00%` vs `20.60%` SPS, `389/1,742` vs `296/1,742` slots, McNemar `b=204/c=111`, `p = 1.787e-07`, `1,356` entity hits |
| `MemoryArena progressive_search` | `1/30` tie, `2.86%` vs `1.51%` final recall, `898.78` vs `3,800.25` avg tokens, `2,129` vs `6,170` max tokens, zero canary assertions |
| `MemoryArena bundled_shopping` | `0.2773` vs `0.3130` avg LLM reward, 5/5 categories, sign test `33/52` (`p = 0.0503`), `4,339` vs `5,506` max tokens |

### Step 4 — Verify deterministic chart parity

```sh
python3 scripts/generate_charts.py --check
```

**Expected output:** Re-runs `verify_results.py`, cross-checks `docs/benchmarks.md`, `docs/data/published.json`, and `README.md`, and prints `Checked 12 SVGs.` with exit code `0`.

### Step 5 — Audit the 902 raw per-question LongMemEval-V2 logs (optional, `~27 MB`)

The per-question V2 JSONLs live on [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3) to keep git history compact:

```sh
mkdir -p /tmp/lmev2-audit && cd /tmp/lmev2-audit
base=https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3
curl -fsSLO "$base/sj-0.4.3-longmemeval-v2-small-submission.tar.gz"
curl -fsSLO "$base/SHA256SUMS.lmev2"
sha256sum -c SHA256SUMS.lmev2
tar -tzf sj-0.4.3-longmemeval-v2-small-submission.tar.gz | grep per_question.jsonl
```

**Expected result:** `SHA256SUMS.lmev2` prints `OK`, and the archive contains all four `per_question.jsonl` files (`fast/{web,enterprise}` and `verified/{web,enterprise}` = `902` graded rows total).

---

## Runbook 2: Smoke-test the shipped `v0.4.3` binary and MCP schema

**Goal:** Independently verify the shipped Linux `x86_64` binary checksums, live citations/retractions/as-of time travel, and the exact `3,011 B` 2-tool MCP schema.

```sh
(
  set -eu
  work="$(mktemp -d)" && cd "$work"
  base=https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3
  name=sj-0.4.3-x86_64-unknown-linux-gnu
  curl -fsSLO "$base/$name.tar.gz"
  curl -fsSLO "$base/SHA256SUMS"
  sha256sum -c SHA256SUMS
  tar -xzf "$name.tar.gz"
  SJ="./$name/sjctl"

  cat > schema.json <<'JSON'
  {"entityTypes":{"names":["Customer"]},"predicates":[{"predicate":{"id":"delivery_address","version":1},"subjectTypes":["Customer"],"literals":{"types":["LITERAL_TYPE_STRING"]},"cardinality":"CARDINALITY_SINGLE"}]}
JSON
  "$SJ" --state ./store init --schema schema.json

  "$SJ" --state ./store remember --subject "Acme Corp" --subject-type Customer \
    --predicate delivery_address --value "100 Harbor Way, Boston" \
    --quote "Customer confirmed delivery address: 100 Harbor Way, Boston." \
    --source-label "ticket-1042.txt" > v1.json

  CLAIM_V1=$(python3 -c 'import json; print(json.load(open("v1.json"))["claimId"])')
  SNAP_V1=$(python3 -c 'import json; print(json.load(open("v1.json"))["snapshot"])')

  "$SJ" --state ./store remember --subject "Acme Corp" \
    --predicate delivery_address --value "42 Canal St, Austin" \
    --quote "Moving HQ: ship all future orders to 42 Canal St, Austin." \
    --source-label "email-2026-06.txt" \
    --replaces "$CLAIM_V1" --reason "Customer relocated headquarters" > v2.json

  # Verify latest recall (Austin active + Boston retracted with replacement link + SHA-256 quotes)
  "$SJ" --state ./store recall --query "Acme Corp" > latest.json
  # Verify as-of snapshot recall (Boston active, retracted empty)
  "$SJ" --state ./store recall --query "Acme Corp" --snapshot "$SNAP_V1" > hist.json

  python3 - <<'PY'
import json
latest = json.load(open("latest.json"))
hist = json.load(open("hist.json"))
assert latest["results"][0]["claims"][0]["object"] == "42 Canal St, Austin"
assert latest["results"][0]["retracted"][0]["object"] == "100 Harbor Way, Boston"
assert hist["results"][0]["claims"][0]["object"] == "100 Harbor Way, Boston"
assert hist["results"][0]["retracted"] == []
print("[OK] Live citation, retraction lineage, and as-of snapshot verified.")
PY

  # Verify exact 2-tool MCP --toolset agent schema size (3,011 bytes)
  printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"audit","version":"1"}}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
    | "$SJ" --state ./store mcp --toolset agent \
    | python3 -c 'import sys, json; t=json.loads(list(sys.stdin)[-1])["result"]["tools"]; raw=json.dumps(t,separators=(",",":")); assert [x["name"] for x in t]==["recall","remember"] and len(raw)==3011, (t, len(raw)); print(f"[OK] MCP --toolset agent verified: {len(t)} tools, {len(raw)} compact bytes")'
)
```

---

## Runbook 3: Re-run LongMemEval-S and LongMemEval-V2 Small

### Part A — Independently re-grade our official LongMemEval-S submission (`~$1–$2` judge cost)

You can score SpaceJar's committed 500-question hypotheses directly with the unmodified upstream `xiaowu0162/LongMemEval` judge (`evaluate_qa.py`):

```sh
git clone https://github.com/xiaowu0162/LongMemEval.git
cd LongMemEval
# Download longmemeval_s_cleaned.json from xiaowu0162/longmemeval-cleaned (commit 98d7416c)
export OPENAI_API_KEY="your-key"
python3 src/evaluation/evaluate_qa.py gpt-4o \
  /path/to/sj-benchmarks/results/longmemeval-s/lme500_qwen3_full15_gpt5mini_high_official_submission.jsonl \
  /path/to/longmemeval_s_cleaned.json
```

### Part B — Re-run LongMemEval-S reader + judge from retrieved contexts

1. Install dependencies and pull the pinned Ollama embedder:
   ```sh
   pip install -r requirements.txt
   ollama pull qwen3-embedding:0.6b
   export OPENROUTER_API_KEY="your-key"
   ```
2. Embed chunks/queries (optional if re-generating dense embeddings from `longmemeval_s_cleaned.json`):
   ```sh
   python3 scripts/longmemeval/embed_qwen3.py \
     --lme-json /path/to/longmemeval_s_cleaned.json \
     --meta-json /path/to/longmemeval_s_chunks.meta.json \
     --out-dir ./out-qwen3 --all500
   ```
3. Run the canonical reader + official `gpt-4o-2024-08-06` (`temperature=0`) judge with a hard cost circuit breaker (`--max-cost-usd`):
   ```sh
   python3 scripts/longmemeval/run_longmemeval.py \
     --ctx-json /path/to/retrieved_contexts.json \
     --out-dir ./out-lme500 \
     --tag lme500_rerun \
     --arm sj_qwen3_full15 \
     --reader-model openai/gpt-5-mini \
     --reader-reasoning high \
     --sort-by-date --balanced-prompt --always-llm-judge-abstention \
     --max-cost-usd 10.0
   ```

### Part C — Re-run LongMemEval-V2 Small (`fast` + `verified` over one shared store)

1. Clone upstream `xiaowu0162/LongMemEval-V2` at commit `2cc8c540bdb87fe6761629b585e727e1c4704520`, pull pinned Ollama models (`qwen3-embedding:4b`, `qwen3.5:9b`), and install the SpaceJar `v0.4.3` binaries (`sjctl` + `sjd` or `sjd-gpu`).
2. Copy [`scripts/longmemeval-v2/spacejar_memory.py`](../scripts/longmemeval-v2/spacejar_memory.py) into `memory_modules/` and register `"spacejar"` in `memory_modules/memory.py`.
3. Verify the query-privacy suite passes (`7/7`):
   ```sh
   pytest tests/test_query_privacy.py
   ```
4. Build **one shared persisted SpaceJar store per domain** (`web` and `enterprise`) via unmodified `evaluation/harness.py --memory-type spacejar --save-memory --skip-evaluation`.
5. Run both operating points (`fast` and `verified`) via `--load-memory-dir <shared_store>` using the exact `--memory-config-path` JSON overrides documented in [`results/longmemeval-v2-small/SYSTEM_DESCRIPTION.md`](../results/longmemeval-v2-small/SYSTEM_DESCRIPTION.md).
6. Run upstream `step_1` and `step_2` submission validators against the resulting archive to verify structural compliance and recompute the exact 2-point LAFS integral.

---

## Runbook 4: Re-run `ZexueHe/MemoryArena` (All 5 environments)

### Prerequisites

```sh
pip install -r requirements.txt
ollama pull qwen3-embedding:0.6b
export OPENROUTER_API_KEY="your-key"
```

For `group_travel_planner`, `progressive_search` and `bundled_shopping`, also clone `ZexueHe/MemoryArena` (`6cd9de14b71915e39ac742a20dc33785e14b6aab`), install its environment dependencies (`faiss-cpu`, `pyserini`), download the upstream corpus indexes (`Tevatron/browsecomp-plus-corpus`, `joanna690/websearch-embeddings`, `ai-hyz/MemoryArena-product-db`), and export `MEMORYARENA_REPO=/path/to/MemoryArena`.

### 1. Formal Reasoning Math (`40/40` papers)

Note: running with the `v0.4.3` binary changes the engine from the committed `v0.4.2` receipt (`sj-core`/`sj-server`/`sj-proto` are unchanged).

```sh
# Terminal 1 — Start the SpaceJar + Dense RAG memory server
python3 scripts/memoryarena/memoryarena_server.py \
  --sjctl /path/to/sj-0.4.3-x86_64-unknown-linux-gnu/sjctl \
  --port 18421

# Terminal 2 — Run paired head-to-head (pass --limit-papers 3 for a low-cost smoke run first)
python3 scripts/memoryarena/run_memoryarena.py \
  --dataset /path/to/formal_reasoning_math_test.json \
  --out-dir ./out-math40 \
  --arms sj_v042_stateful_v2 memoryarena_dense_rag \
  --max-cost-usd 6.0
```

### 2. Group Travel Planner, Progressive Search & Bundled Shopping (`v0.4.3`)

Start the unified `v0.4.3` FastAPI memory server in Terminal 1:

```sh
python3 scripts/memoryarena/spacejar_ma_server.py \
  --sjctl /path/to/sj-0.4.3-x86_64-unknown-linux-gnu/sjctl \
  --sjd /path/to/sj-0.4.3-x86_64-unknown-linux-gnu/sjd \
  --port 18422
```

Run any paired cohort in Terminal 2 (start with small `--limit` / `--per-category` before full cohorts). Note that `run_travel_paired.py` and `run_shopping_paired.py` also expect upstream MemoryArena's `env_server.py` (`--env-server-url`, default `http://127.0.0.1:18425`), and `run_shopping_paired.py` expects its warmed WebShop `launch_lite` server (`--upstream-webshop-url`, default `http://127.0.0.1:36004`):

```sh
# Group Travel Planner (committed cohort: --limit 50)
python3 scripts/memoryarena/run_travel_paired.py \
  --arms spacejar_v043 memoryarena_dense_rag \
  --memory-server-url http://127.0.0.1:18422 \
  --limit 50 --out-root ./out-travel

# Progressive Search (committed cohort: --limit 30)
python3 scripts/memoryarena/run_search_paired.py \
  --arms spacejar_v043 memoryarena_dense_rag \
  --memory-server-url http://127.0.0.1:18422 \
  --limit 30 --out-root ./out-search

# Bundled Shopping / WebShop (committed cohort: --per-category 6 -> 30 bundles)
python3 scripts/memoryarena/run_shopping_paired.py \
  --arms spacejar_v043 memoryarena_dense_rag \
  --memory-server-url http://127.0.0.1:18422 \
  --per-category 6 --out-root ./out-shopping
```

All exact model digests, dataset commits, release asset hashes, and BibTeX citations are listed in [Reproducibility & Pins](reproducibility.md).

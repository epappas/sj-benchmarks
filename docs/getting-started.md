[SpaceJar](../README.md) / Getting started

# What is SpaceJar and how to use it

SpaceJar is a **local-first, append-only graph and memory store** (Store Format 3 / Codec 5) designed for AI agents and applications that need verifiable recall, correction lineage, and time-travel queries inside a single local directory.

## Mental model

```mermaid
flowchart LR
    SRC["Verbatim Sources<br/>(SHA-256 content-addressed)"] --> EV["Byte-Span Evidence<br/>([byteStart, byteEnd) + SHA-256)"]
    EV --> CL["Cited Claims & Atomic Retractions<br/>(Subject · Predicate · Object · Reason)"]
    CL --> IDX["One Format-3 Store Directory<br/>BM25 + Exact Vectors + Graph + Immutable Snapshots"]
    IDX --> CLI["sjctl CLI<br/>(Zero daemon)"]
    IDX --> MCP["sjctl mcp<br/>(2 / 9 / 30 tools over stdio)"]
    IDX --> SJD["sjd / sjd-gpu<br/>(Warm gRPC, mTLS RBAC, 1–12 ms)"]
```

- **Sources & Evidence:** Every stored fact cites exact half-open byte offsets (`[byteStart, byteEnd)`) inside a SHA-256 hashed verbatim source.
- **Claims & Retractions:** Updating a fact never silently destroys history. A correction atomically writes the new claim and retracts the old claim with a reason, replacement UUID, and supporting quote.
- **Immutable Snapshots:** Every write returns a namespace-bound snapshot pin (`<gen>@<hex>`). Queries default to latest or pin any historical snapshot for exact *as-of* reads.
- **Three Retrieval Channels:** Native Tantivy BM25 word search, exact L2-normalized cosine/dot vector scans (with pre-ranking filters), and 1–3 hop graph traversal fused deterministically via Reciprocal Rank Fusion (RRF).

## Choosing an operating mode

| Mode | Command | Best for | Trade-off |
| --- | --- | --- | --- |
| **Local CLI** | `sjctl --state ./store <cmd>` | Scripts, single-user memory, CI checks, zero background processes | Cold per-process open latency on large vector stores |
| **Agent MCP (stdio)** | `sjctl --state ./store mcp --toolset agent` | Claude Code, Cursor, Codex and custom agents (`2` tools, `3,011 B` schema) | Local single-user development mode unless started with mTLS `--policy` |
| **Warm gRPC Server** | `sjd` / `sjd-gpu` + `sjctl --server <host:port>` | Low-latency multi-query serving (`1.5–12 ms` warm p50), mTLS RBAC, GPU PageRank (`sjd-gpu`) | Requires running a local daemon process |

---

## Walkthrough 1: 60-second CLI demo (live-tested on `v0.4.3`)

### Step 1 — Download and verify the `v0.4.3` Linux `x86_64` binary

```sh
mkdir -p ~/sj-demo && cd ~/sj-demo
base=https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3
name=sj-0.4.3-x86_64-unknown-linux-gnu
curl -fsSLO "$base/$name.tar.gz"
curl -fsSLO "$base/SHA256SUMS"
sha256sum -c SHA256SUMS
tar -xzf "$name.tar.gz"
export PATH="$PWD/$name:$PATH"
```

*(For Linux `aarch64` GPU hosts, substitute `sj-gpu-0.4.3-aarch64-unknown-linux-gnu.tar.gz` and `SHA256SUMS.gpu`; see [Reproducibility](reproducibility.md#prebuilt-v043-release-assets-and-checksums).)*

### Step 2 — Initialize a local store

`--state <dir>` always precedes the command name:

```sh
cat > schema.json <<'JSON'
{
  "entityTypes": {"names": ["Customer"]},
  "predicates": [
    {
      "predicate": {"id": "delivery_address", "version": 1},
      "subjectTypes": ["Customer"],
      "literals": {"types": ["LITERAL_TYPE_STRING"]},
      "cardinality": "CARDINALITY_SINGLE"
    }
  ]
}
JSON

sjctl --state ./store init --schema schema.json
```

### Step 3 — Remember a cited fact, then atomically correct it

```sh
sjctl --state ./store remember \
  --subject "Acme Corp" --subject-type Customer \
  --predicate delivery_address \
  --value "100 Harbor Way, Boston" \
  --quote "Customer confirmed delivery address: 100 Harbor Way, Boston." \
  --source-label "ticket-1042.txt" > v1.json

CLAIM_V1=$(python3 -c 'import json; print(json.load(open("v1.json"))["claimId"])')
SNAP_V1=$(python3 -c 'import json; print(json.load(open("v1.json"))["snapshot"])')

sjctl --state ./store remember \
  --subject "Acme Corp" \
  --predicate delivery_address \
  --value "42 Canal St, Austin" \
  --quote "Moving HQ: ship all future orders to 42 Canal St, Austin." \
  --source-label "email-2026-06.txt" \
  --replaces "$CLAIM_V1" \
  --reason "Customer relocated headquarters" > v2.json
```

### Step 4 — Recall latest truth, lineage, and time-travel as-of `v1`

```sh
# Latest view: returns Austin as standing claim + Boston under retracted[] with SHA-256 evidence
sjctl --state ./store recall --query "Acme Corp" | python3 -m json.tool

# Time-travel view: returns Boston as standing claim with retracted: []
sjctl --state ./store recall --query "Acme Corp" --snapshot "$SNAP_V1" | python3 -m json.tool
```

Example excerpt returned by `sjctl --state ./store recall --query "Acme Corp"`:

```json
{
  "evidence": {
    "<ev-v2-uuid>": {
      "byteStart": 28,
      "byteEnd": 85,
      "quote": "Moving HQ: ship all future orders to 42 Canal St, Austin.",
      "sourceSha256": "a156692eb03a629c56076aef2fc0d138041e3337c29445c220bac8a3de5bba23"
    }
  },
  "results": [
    {
      "labels": ["Acme Corp"],
      "type": "Customer",
      "claims": [
        { "predicate": "delivery_address", "object": "42 Canal St, Austin" }
      ],
      "retracted": [
        {
          "predicate": "delivery_address",
          "object": "100 Harbor Way, Boston",
          "reason": "Customer relocated headquarters",
          "replacementClaimId": "<claim-v2-uuid>"
        }
      ]
    }
  ],
  "retrievalMode": "lexical"
}
```

### Step 5 — Enable local hybrid vector recall (optional, `$0` via Ollama)

SpaceJar intentionally ships with no built-in embedding model. To turn on automatic hybrid BM25 + exact vector RRF for `remember`, `recall`, `query similar` and `query hybrid`, point it at a local Ollama or OpenAI-compatible endpoint:

```sh
ollama pull qwen3-embedding:0.6b

export SJ_EMBED_URL="http://127.0.0.1:11434/api/embed"
export SJ_EMBED_MODEL="qwen3-embedding:0.6b"
export SJ_EMBED_DIM="1024"

# Now remember auto-embeds and recall switches to retrievalMode: "hybrid"
sjctl --state ./store recall --query "where do we ship orders?" | python3 -m json.tool
```

---

## Walkthrough 2: Connect SpaceJar to an AI agent over MCP

`sjctl mcp` speaks standard JSON-RPC over stdio and offers three toolsets:

| Flag | Tools exposed | Schema size | Recommended use |
| --- | ---: | ---: | --- |
| `--toolset agent` | `2` (`recall`, `remember`) | `3,011 B` compact JSON | Everyday coding and personal agents (minimal context overhead) |
| `--toolset memory` | `9` (`prepare`, `write`, `receipt`, `query_{retrieve,paths,explain,entity,context,search}`) | `17,103 B` compact JSON | Structured multi-hop graph workflows and source-span inspection |
| `--toolset all` *(default)* | `30` (full CLI parity except `where`/`mcp`/hooks) | `49,328 B` compact JSON | Power users, schema evolution (`extend_schema`), backup/restore |

### Generic `.mcp.json` / Cursor / IDE config

```json
{
  "mcpServers": {
    "spacejar": {
      "command": "/absolute/path/to/sjctl",
      "args": ["--state", "/absolute/path/to/store", "mcp", "--toolset", "agent"],
      "env": {
        "SJ_EMBED_URL": "http://127.0.0.1:11434/api/embed",
        "SJ_EMBED_MODEL": "qwen3-embedding:0.6b",
        "SJ_EMBED_DIM": "1024"
      }
    }
  }
}
```

### Claude Code CLI registration

```sh
claude mcp add --scope project spacejar -- \
  /absolute/path/to/sjctl --state /absolute/path/to/store mcp --toolset agent
```

> **Note on MCP arguments:** Every MCP tool argument uses `snake_case` keys and JSON string values (e.g. `{"query": "Acme Corp", "limit": "5"}`). Operator tools (`init`, `compact`, `backup`, `restore`, `extend_schema`) are refused unless the server is explicitly started with `--mode operator` or a secured policy granting `"operator": true`.

---

## Structured multi-entity writes & warm server serving

- **Batch atomic graph writes:** For graphs with multiple entity types, structural relations (`relationTypes`), and file-backed evidence spans, author a `draftVersion: 1` JSON file, verify byte spans locally with `sjctl prepare --draft draft.json --out write.json`, and commit atomically with `sjctl write --file write.json`. Replaying the unchanged `write.json` is strictly idempotent; reusing the same token with a mutated payload fails closed with `ERROR_CODE_TOKEN_PAYLOAD_CONFLICT`.
- **Additive schema evolution:** Append new entity types, relations, or predicate versions to an existing store without invalidating old snapshot pins using `sjctl --state ./store extend-schema --schema extension.json`.
- **Warm persistent server (`sjd`):** For high-frequency queries (`1.5–12 ms` warm server p50), launch `sjd` against your store root and pass `--server 127.0.0.1:<port>` to `sjctl` or `sjctl --server 127.0.0.1:<port> mcp`. See [`scripts/longmemeval-v2/spacejar_memory.py`](../scripts/longmemeval-v2/spacejar_memory.py) and [`scripts/memoryarena/spacejar_ma_server.py`](../scripts/memoryarena/spacejar_ma_server.py) for complete Python integration examples.

## Explicit boundaries (what SpaceJar does NOT do)

- **No built-in LLM or embedding weights:** Retrieval and storage are deterministic; optional embeddings come from an external endpoint you control.
- **No physical erasure of committed claims:** Retraction removes a claim from standing recall while preserving audit lineage and pinned snapshots.
- **Single-node qualified local filesystem:** SpaceJar checks the mount via Linux `fstatfs(2)` and refuses unqualified FUSE/network filesystems by default; distributed consensus and drive-firmware volatile write caches are out of scope.
- **Private engine source:** This public repository provides binaries, evaluation harnesses, and receipts under Apache-2.0.

[Next: Step-by-step Validation & Reproduction Runbooks →](runbooks.md)

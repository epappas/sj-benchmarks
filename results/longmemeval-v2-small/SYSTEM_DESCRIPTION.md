# SpaceJar (`v0.4.3`) — LongMemEval-V2 System Description

## 1. System Overview

**SpaceJar** is a local-first, append-only Format-3 knowledge graph and hybrid retrieval engine (`sjd-gpu` daemon + `sjctl` CLI, shipped release `v0.4.3`) that unifies structured entity/relation graph storage, content-addressed SHA-256 verbatim evidence passages, BM25 full-text search, and dense cosine vector search inside a single persisted store.

In `spacejar_memory.py` (`memory_type = "spacejar"`), every past UI trajectory is indexed **once** per domain into a persisted SpaceJar Format-3 store (`memory_state/sj_store`), and both latency operating points (`fast` and `verified`) serve queries directly over that **exact same persisted store** via a warm local `sjd-gpu` daemon with zero benchmark metadata access.

## 2. Offline Memory Indexing (`insert`, Shared Across Operating Points)

Executed once per domain via unmodified `evaluation/harness.py --save-memory --skip-evaluation`:

1. **Action Target Resolution & Lossless Structural AXTree Compaction:**
   - Following the dataset convention that `state[i].action` produces `state[i]` from `state[i-1]`, each action (`click`, `fill`, `select_option`, etc.) is annotated with its target element label from the pre-state AXTree.
   - Empty layout wrappers and redundant `StaticText` duplicates are stripped while preserving all literal UI labels, interactive roles, states (`checked`, `selected`, `expanded`, `disabled`, `required`, `value`), and consecutive multiplicities (`[xN]`).
   - Exact state-transition diffs (`added_ui`: newly appeared AXTree lines relative to the previous state) are computed deterministically.
2. **Trajectory Note Distillation (Local `qwen3.5:9b`, `think=False`, JSON-constrained):**
   - Each trajectory's annotated action sequence, agent thoughts, interactive landmarks, and state-transition diffs are distilled into up to three grounded note types: `procedure`, `gotcha`, and `surfaces`.
3. **Dense Embeddings (Local `qwen3-embedding:4b`, 2560-dim L2-normalized):**
   - Batched embeddings are generated for every `Trajectory`, `State`, and `Note` entity.
4. **Chunked Atomic SpaceJar Format-3 Graph Persistence (`sjctl write`):**
   - Entities: `Trajectory`, `State`, `Page` (normalized URL), and `Note`.
   - Structural graph relations: `IN_TRAJECTORY` (`State -> Trajectory`), `NEXT_STATE` (`State -> State`), `AT_URL` (`State -> Page`), and `ABOUT_TRAJECTORY` (`Note -> Trajectory`).
   - Every entity stores SHA-256 content-addressed verbatim `Source` + `Content` + `Evidence` + `search_text` `Claim` + canonical `Label` + 2560-dim `EntityVector`.

## 3. Online Retrieval Operating Points (`--load-memory-dir`, Shared Persisted Store)

Both operating points load the exact same persisted `memory_state/` via `SpaceJarMemory.reconcile_loaded_memory_config()` and warm `sjd-gpu` during `_load_backend()`. When `query_image` is supplied (29/451 questions), a single local `qwen3.5:9b` (`num_ctx=4096`, `think=False`, 768px JPEG) vision pass extracts visible literal UI titles/headings/controls to enrich retrieval.

### Operating Point 1: `fast` (`0.436s` avg; domain p50: `0.220s` web / `0.225s` enterprise; zero text-query LLM)
1. **Deterministic Query Faceting:** Extracts quoted literals, multi-word UI surface terms, stopword-filtered BM25 terms, and deterministic comparison subqueries (`vs` / `across` / `among` / `between`).
2. **Parallel SpaceJar Hybrid + Graph Retrieval (`sjd-gpu`):**
   - Parallel `sjctl query similar` (`State` 65, `Note` 24, `Trajectory` 16) and `sjctl query search` (BM25 over claims, labels, and full source passages).
   - Reciprocal Rank Fusion (RRF) with trajectory/note graph coherence and exact page-title/URL boost, selecting up to `7` diverse states (`max_per_traj=3`, `max_per_page=2`).
   - Parallel native `sjctl query neighbors` graph expansion along `NEXT_STATE` (`incoming` pre-state, `outgoing` post-state) and `AT_URL` page peers.
3. **Complete-Coverage Rendering & Interleaved Screenshots:**
   - Granular, priority-ordered `MemoryContextItem` chunks: provenance header, top-5 distilled notes, top-3 trajectory workflows, and top-7 `+/-1` state slices interleaved with up to `2` center-state screenshots.
   - Top center states receive generous untruncated budgets (`15,000` chars Ranks 1–2, `10,500` chars Rank 3) with truthful `AXTree coverage: COMPLETE` / `Controls inventory: COMPLETE` stamps.
   - **Exact `memory_params` passed via `--memory-config-path`:** `mode="fast"`, `top_k_states=7`, `top_k_notes=5`, `top_k_trajs=3`, `max_per_traj=3`, `max_per_page=2`, `max_screenshots=2`, `max_context_chars=68000`, `max_state_render_chars=8500`, `use_graph_neighbors=true`, `enable_query_image_caption=true`, `prompt_build_max_workers=1`.

### Operating Point 2: `verified` (`10.832s` avg; domain p50: `10.313s` web / `11.474s` enterprise)
Extends `fast` over the exact same persisted SpaceJar store with two low-cost grounded passes (`qwen/qwen3.5-flash-02-23`, non-thinking `reasoning.effort=none`):
1. **Structured Surface Planner:** Decomposes multi-surface comparisons (up to 6 forms/pages/tabs) into focused surface queries; SpaceJar executes batched per-surface `query similar` + `query search` + `query neighbors` in parallel and renders Ranks 1–6 with untruncated `17,000`-char center budgets.
2. **Grounded Evidence & Presupposition Audit (`<= 450` words):** Inspects the retrieved verbatim SpaceJar evidence surface-by-surface, extracts exact literal counts/labels/fields/actions, and explicitly flags false premises when target surfaces are shown with `COMPLETE` coverage. The full verbatim SpaceJar slices and screenshots remain attached right after the verification note for the official reader.
3. **Exact `memory_params` passed via `--memory-config-path` (explicit overrides over class defaults, recorded in each run's `runtime_inputs/memory_config.json`):** `mode="verified"`, `top_k_states=9`, `top_k_notes=6`, `top_k_trajs=3`, `max_per_traj=4`, `max_per_page=2`, `max_screenshots=2`, `max_context_chars=105000`, `max_state_render_chars=9500`, `enable_planner=true`, `planner_model="qwen/qwen3.5-flash-02-23"`, `verifier_model="qwen/qwen3.5-flash-02-23"`, `verifier_max_tokens=900`, `verifier_reasoning_effort="none"`, `use_graph_neighbors=true`, `enable_query_image_caption=true`, `prompt_build_max_workers=4`.

## 4. Official Evaluation Configuration & Results (`LME-V2-Small`, `n = 451`)

- **Harness & Metrics:** Unmodified upstream `evaluation/harness.py` and `evaluation/qa_eval_metrics.py`; passes `tests/test_query_privacy.py` (`7/7`).
- **Official Reader:** `qwen/qwen3.5-9b` (thinking enabled via `--reasoning-effort medium`, `temperature=0.6`, `top_p=0.95`, `top_k=20`, `max_completion_tokens=20000`, `memory_context_max_tokens=200000`; `0` truncated contexts and `0` empty responses across all `902` evaluations).
- **Official Judge:** `openai/gpt-5.2` (`evaluator_reasoning_effort=medium`, `evaluator_max_completion_tokens=4096`).
- **Hardware:** NVIDIA GB10 (`sjd-gpu` + local Ollama `qwen3-embedding:4b` & `qwen3.5:9b`); OpenRouter API for official reader, official judge, and OP2 `qwen/qwen3.5-flash-02-23` planner/verifier.

| Operating Point | Overall (`n=451`) | Web (`n=240`) | Enterprise (`n=211`) | Non-Abs | Abs (Flawed-Premise) | Static | Dynamic | Procedure | Gotchas | Avg Query Latency (Web / Ent p50) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`fast`** | **57.87%** | 65.42% | 49.29% | 64.09% | 42.19% | 55.56% | 59.06% | 65.09% | 41.38% | **0.436s** (`0.220s` / `0.225s`) |
| **`verified`** | **67.63%** | 72.50% | 62.09% | 63.47% | **78.12%** | **73.02%** | **66.93%** | **66.98%** | 37.93% | **10.832s** (`10.313s` / `11.474s`) |

- **Combined 2-Point Official LAFS (`small`, `T_MIN=1.0s .. T_MAX=200.0s`):**
  - Reference Frontier LAFS: `55.7648`
  - SpaceJar Submission LAFS: **`64.0823`** (exact value recorded in `submission_overview.json`)
  - **Official LAFS Gain: `+8.3175`**

## 5. Reproducibility & Public Receipts

- Single-file backend: `spacejar_memory.py` (included in this package; drop into `memory_modules/` and register in `memory_modules/memory.py`).
- SpaceJar `v0.4.3` binaries (`x86_64` and `aarch64` GPU) and public benchmark receipts: `https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3`.

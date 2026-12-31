[SpaceJar](../README.md) / Reproducibility

# How to audit and reproduce this repository

For full copy-pasteable walkthroughs (offline audit, binary smoke test, LongMemEval-S/V2 and MemoryArena reruns), see the **[Step-by-step validation & reproduction runbooks](runbooks.md)** and **[Getting Started](getting-started.md)**.

Run from the root of the repository with Python 3.10+ and assertions enabled. No API keys, model downloads or third-party packages are required for local verification.

```sh
sha256sum -c SHA256SUMS.results
python3 scripts/verify_results.py
python3 scripts/generate_charts.py --check
```

## Verification boundaries

| Evidence layer | Scope and source | What local checks establish |
| --- | --- | --- |
| Manifest (`SHA256SUMS.results`) | [33 committed result files](../SHA256SUMS.results), including V2 system card | Byte-for-byte integrity of committed receipts |
| LongMemEval-V2 Small | [`results/longmemeval-v2-small/`](../results/longmemeval-v2-small/) | Weighted domain aggregates, shared 100+100 haystack IDs, 0/902 truncation, single-point and 2-point LAFS integral |
| LongMemEval-S | [`results/longmemeval-s/`](../results/longmemeval-s/) | Raw 500-row reader/judge logs, accuracy, Wilson CI, all-gold @15, 7 categories, paired McNemar, GPT-4o control and nano summaries |
| MemoryArena | [`results/memoryarena/`](../results/memoryarena/) | Redacted JSONLs across all 5 environments, scores, depth/category tables, paired tests and token telemetry |
| Charts and external snapshot | [`scripts/generate_charts.py`](../scripts/generate_charts.py) + [`docs/data/published.json`](data/published.json) | Deterministic SVG rebuild parity against committed receipts and dated external references |
| V2 raw question logs | [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3) (`SHA256SUMS.lmev2`) | All 902 per-question V2 records, `run_args.json` and `runtime_inputs/` (outside git manifest) |
| System tests (C1–C8, 100k scan, KVM/LazyFS) | [Engineering report](benchmarks.md) | Historical measurements across multiple revisions (outside the 33-file manifest) |

`scripts/verify_results.py` does not rerun model inference, rejudge answers or establish upstream leaderboard acceptance. The SpaceJar engine source repository is private.

## Evaluated engine versions

| Release | Engine commit | Benchmarks run on this release | Notes |
| --- | --- | --- | --- |
| `v0.4.3` | `a247c5de90630606fdd68608979638e7f4f8a4ec` | LongMemEval-V2 Small, MemoryArena Travel, Search and WebShop | Adds native `<= 4,096`-byte UTF-8 word-boundary bounding and punctuation-only hybrid recall inside `sjctl recall`; core storage, indexing and retrieval crates unchanged from v0.4.2 |
| `v0.4.2` | `270729da54d2c2a1da30f01a261fef2917d7dddd` | LongMemEval-S, MemoryArena Math and Physics | Evaluated using unmodified shipped ARM64 binaries |

## Prebuilt v0.4.3 release assets and checksums

Apache-2.0 Linux binaries (built in `rust:1.97.0-bookworm`, `glibc 2.36`, zero link-time CUDA `DT_NEEDED` in CPU binaries) and verification archives are attached to [Release `v0.4.3`](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3):

| Asset | Target / Contents | Size | Checksum file / SHA-256 |
| --- | --- | ---: | --- |
| `sj-0.4.3-x86_64-unknown-linux-gnu.tar.gz` | Linux `x86_64` CPU (`sjctl`, `sjd`, `LICENSE`, `BUILD-INFO`) | 46,005,983 B | `SHA256SUMS`: `b8412f333dbe408b0d748beb3c60323045ed2b17f36cee522969388d862396ef` |
| `sj-gpu-0.4.3-aarch64-unknown-linux-gnu.tar.gz` | Linux `aarch64` GPU (`sjctl`, `sjd-gpu`, `sj-cugraph-worker`, profiles, `LICENSE`, `BUILD-INFO`) | 44,537,405 B | `SHA256SUMS.gpu`: `a08fcec4fe643fd0229da80e036476932baa4314f67bbc58e6010477bfd8f3c4` |
| `sj-0.4.2-public-benchmark-results.tar.gz` | Deterministic archive of `v0.4.2` LongMemEval-S and MemoryArena receipts | — | Verified by release `SHA256SUMS.benchmarks` |
| `sj-0.4.3-longmemeval-v2-small-submission.tar.gz` | Validated 2-point LongMemEval-V2 Small archive (902 raw `per_question.jsonl` rows, `run_args.json`, `runtime_inputs/`, system card, adapter) | ~27 MB | Verified by release `SHA256SUMS.lmev2` |

## Model and dataset pins

| Artifact | Pin / SHA-256 digest |
| --- | --- |
| `qwen3-embedding:0.6b` (Ollama, 1,024d, 32k ctx) | `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d` |
| `nomic-embed-text:latest` (Ollama, 768d) | `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` |
| `qwen3-embedding:4b` (Ollama, 2,560d, 40k ctx, V2 Small) | `sha256:df5bd2e3c74cd8d069d21dc038f1b359fcdc9458fce1c99bd43c9eb1518ff907` |
| `qwen3.5:9b` (Ollama, V2 ingest notes & 29 image queries) | `sha256:56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90` |
| `xiaowu0162/longmemeval-v2` + `LongMemEval-V2` (Apache-2.0) | Upstream commit `2cc8c540bdb87fe6761629b585e727e1c4704520` (451 Qs, 200 shared trajectories) |
| `xiaowu0162/longmemeval-cleaned` (MIT) | Commit `98d7416c24c778c2fee6e6f3006e7a073259d48f`; `longmemeval_s_cleaned.json` `sha256:d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` |
| `ZexueHe/memoryarena` (license unspecified upstream) | HuggingFace `da1a37c8b19280e18627ca01cf368195a5e1d92e`; upstream repo `6cd9de14b71915e39ac742a20dc33785e14b6aab` (plus `Tevatron/browsecomp-plus-corpus`, `joanna690/websearch-embeddings`, `ai-hyz/MemoryArena-product-db`) |

## Rerunning paid benchmarks

The CLI smoke test in the [README](../README.md#how-to-use-spacejar) verifies the v0.4.3 x86-64 CPU binary only. Reproducing end-to-end scores requires the matching engine release, upstream datasets and environment dependencies (`MEMORYARENA_REPO` with `faiss-cpu` and `pyserini` for Travel, Search and WebShop), local Ollama models and paid evaluation API credentials (`OPENROUTER_API_KEY`).

Note that running the Math example below with the v0.4.3 binary changes the engine from the committed v0.4.2 receipt:

```sh
pip install -r requirements.txt
export OPENROUTER_API_KEY="your-key"
python3 scripts/memoryarena/memoryarena_server.py \
  --sjctl /path/to/sj-0.4.3-x86_64-unknown-linux-gnu/sjctl \
  --port 18421

# In a second terminal:
python3 scripts/memoryarena/run_memoryarena.py \
  --dataset /path/to/formal_reasoning_math_test.json \
  --out-dir ./out-math40 \
  --arms sj_v042_stateful_v2 memoryarena_dense_rag
```

## Citation

> Pappas, E. (2026). *SpaceJar public benchmarks for v0.4.2 and v0.4.3*. Evalon Labs. https://github.com/epappas/sj-benchmarks

```bibtex
@software{pappas2026spacejar,
  author       = {Pappas, Evangelos},
  title        = {{SpaceJar: Local-First Grounded Graph and Memory Store — Public Benchmark Suite}},
  year         = {2026},
  month        = dec,
  version      = {0.4.3},
  url          = {https://github.com/epappas/sj-benchmarks},
  note         = {v0.4.3 (a247c5de): LongMemEval-V2 Small 451/451 +8.3175 LAFS gain, MemoryArena Travel 24.00\% vs 20.60\% SPS (slot p = 1.79e-7), Search 3.33\% tie (-65.5\% peak tok), WebShop 0.2773 vs 0.3130 reward (sign p = 0.0503); v0.4.2 (270729da): LongMemEval-S 500/500 91.80\% (\$0 ingest LLM), MemoryArena Math 40/40 33.62\% vs 29.66\% (p = 0.0488), Physics 20/20 75.00\% passrate tie}
}
```

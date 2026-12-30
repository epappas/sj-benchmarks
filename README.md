# SpaceJar

**Local-first memory for AI agents. Trace a claim to its exact source and see what changed over time.**

`One local directory`  ·  `SHA-256 citations`  ·  `2 MCP tools · 3 KB`  ·  `$0 ingest LLM on LongMemEval-S`

[Verify results](#verify-the-results) · [Try the CLI](#try-the-cli) · [Explore the system](docs/benchmarks.md) · [Cite](#cite)

| [UI memory](docs/longmemeval-v2.md) | [Conversation](docs/longmemeval-s.md) | [Evidence](docs/longmemeval-s.md) | [Agent tasks](docs/memoryarena.md) |
| :---: | :---: | :---: | :---: |
| **+8.32** | **91.80%** | **97.45%** | **5 of 5** |
| LAFS gain | Correct answers | All gold @15 | Lower peak tokens |
| V2 Small · 451 questions | S · 459/500 | S · 458/470 | vs dense RAG |

SpaceJar v0.4.3 ran LongMemEval-V2 Small, Travel, Search and WebShop.
Version 0.4.2 ran LongMemEval-S, Math and Physics.

**What to watch.** WebShop reward fell by 0.036. Both Search runs solved 1 of 30 chains.
[See all five paired outcomes](docs/memoryarena.md).

## What SpaceJar stores

A customer changes their delivery address. An agent needs the current address,
the previous one and the message that changed it. SpaceJar keeps that history
with the evidence in one append-only Format-3 directory.

| Need | SpaceJar | What to compare |
| --- | --- | --- |
| Local operation | CLI or MCP without a daemon | Warm benchmarks used a server |
| Evidence | SHA-256 citations to exact source bytes | Only SpaceJar passed C3 in the historical test |
| Corrections | Retractions and as-of queries | C1 and C2 check lineage and history |
| Retrieval | BM25, exact vectors and graph traversal | Approximate search can be faster |
| Agent setup | Two MCP tools in a 3,011 B schema | The larger memory toolset is separate |
| Recovery | 18/18 KVM cuts and 22/22 LazyFS cases | Physical drive caches remain untested |

[System tests and trade-offs](docs/benchmarks.md) cover several historical revisions.
This repository publishes evaluation code, results and binaries. The engine source is private.

## How much time can the agent spend on memory?

On **LongMemEval-V2 Small**, both modes searched the same stored history per domain.
The reader answered 451 questions in each run.

| Mode | Accuracy | Mean memory query | Query strategy |
| --- | ---: | ---: | --- |
| fast | 57.87% | 0.436 s | Hybrid search and graph expansion |
| verified | 67.63% | 10.832 s | Adds planning and evidence checks |

LAFS measures the best accuracy available across time budgets from 1 to 200 seconds,
weighted equally on a log scale. Adding both modes raised the reference score from 55.76 to 64.08.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/charts/v2-frontier-dark.svg">
  <img src="assets/charts/v2-frontier-light.svg" width="960" alt="The verified mode exceeds AgentRunbook-R in accuracy at lower latency. AgentRunbook-C still leads at 108.3 seconds.">
</picture>

**Where the gain came from.** The verified run answered 46 more flawed-premise questions
correctly and two fewer of the other questions. Both runs used local model-generated notes.
The chart times memory queries only. The reader and judge ran separately.

[Read the V2 methods](docs/longmemeval-v2.md) · [Inspect the score](results/longmemeval-v2-small/submission_overview.json) · [Published leaderboard](https://xiaowu0162.github.io/longmemeval-v2/)

## Can an agent answer from past conversations?

On **LongMemEval-S**, GPT-5 mini answered **459 of 500** questions correctly.
The 95% Wilson interval was 89.06% to 93.90%.

SpaceJar indexed the original sessions with local embeddings and **$0 in ingest LLM charges**.
The reader and judge cost $6.44. The top 15 results included every required session
for 458 of 470 answerable questions.

Of 41 errors, 28 occurred even with every required session retrieved.
On a separate 100-question sample, lossless retrieval scored 96%.
Two GPT-5 nano variants scored 58% for extraction and 49% for map-reduce.

[See all seven categories, controls and ablations](docs/longmemeval-s.md)

## Does memory help agents finish tasks?

Across **MemoryArena**, SpaceJar used fewer peak memory tokens in every tested cohort.
Task performance varied. Math and Physics covered full splits. The other three used subsets.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/charts/arena-pairs-dark.svg">
  <img src="assets/charts/arena-pairs-light.svg" width="960" alt="SpaceJar improved Travel slot and Math subtask accuracy. Physics paper pass and Search accuracy tied. WebShop mean reward fell from 0.3130 to 0.2773.">
</picture>

Math used 20.3% more tokens on average. Search and WebShop averages count empty first
turns differently across systems. Both Search runs were near the floor with GPT-4.1 mini.

[Inspect the paired cohorts, tests and redactions](docs/memoryarena.md)

## Verify the results

Allow about 30 seconds after cloning. Use Python 3 with assertions enabled.
No API keys, model downloads or third-party packages are needed.

```sh
git clone https://github.com/epappas/sj-benchmarks.git
cd sj-benchmarks
python3 scripts/verify_results.py
```

The verifier checks 33 files against [the manifest](SHA256SUMS.results) and
recomputes headline metrics from logged judgments and V2 aggregates.
The 902 V2 question records are in the [release archive](https://github.com/epappas/sj-benchmarks/releases/tag/v0.4.3).

[Verification scope, dataset pins and paid reruns](docs/reproducibility.md)

## Try the CLI

Allow about 60 seconds on Linux x86-64 with a fast connection.
This downloads the v0.4.3 CPU release, checks the archive and prints CLI help.

```sh
(
  set -eu
  cd "$(mktemp -d)"
  base=https://github.com/epappas/sj-benchmarks/releases/download/v0.4.3
  name=sj-0.4.3-x86_64-unknown-linux-gnu
  curl -fsSLO "$base/$name.tar.gz"
  curl -fsSLO "$base/SHA256SUMS"
  sha256sum -c SHA256SUMS
  tar -xzf "$name.tar.gz"
  "./$name/sjctl" help
)
```

[ARM64 GPU build and checksums](docs/reproducibility.md) · [License](LICENSE)

## Cite

Pappas, E. (2026). *SpaceJar public benchmarks, v0.4.2 and v0.4.3*. Evalon Labs.
[Repository](https://github.com/epappas/sj-benchmarks) · [BibTeX](docs/reproducibility.md#citation)

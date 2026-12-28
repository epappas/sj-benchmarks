#!/usr/bin/env python3
"""Embed LongMemEval-S chunks & queries via local Ollama with `qwen3-embedding:0.6b` (1024-dim, 32k ctx).

Embeds the exact seed=42 stratified n=100 chunks FIRST (saves `lme100_qwen3_06b.npz` & prints
exact dense+hybrid recall lift vs nomic-embed-text!), and optionally continues through all 60,028
chunks for full 500/500 (`--all500`). Uses official Qwen3-Embedding query instruction prefix.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

LME_PATH = Path("longmemeval_s_cleaned.json")
EMB_META_PATH = Path("longmemeval_s_chunks.meta.json")
NOMIC_NPZ_PATH = Path("longmemeval_s_nomic.npz")
OUT_DIR = Path("./out-qwen3")
OLLAMA_URL = "http://127.0.0.1:11434/api/embed"
QUERY_INSTRUCT = (
    "Instruct: Given a user question about past conversations, retrieve relevant "
    "conversation excerpts or memory facts.\nQuery: "
)


def stratified_100(lme: list[dict[str, Any]], seed: int = 42) -> list[int]:
    groups: dict[tuple[str, bool], list[int]] = collections.defaultdict(list)
    for idx, q in enumerate(lme):
        groups[(q["question_type"], "_abs" in q["question_id"])].append(idx)
    exact = {k: len(v) * 100 / len(lme) for k, v in groups.items()}
    floors = {k: int(exact[k]) for k in groups}
    for k in sorted(groups.keys(), key=lambda k: (-(exact[k] - floors[k]), k))[: 100 - sum(floors.values())]:
        floors[k] += 1
    rng = random.Random(seed)
    chosen: list[int] = []
    for k in sorted(groups.keys()):
        pool = list(groups[k])
        rng.shuffle(pool)
        chosen.extend(sorted(pool[: floors[k]]))
    chosen.sort()
    return chosen


def embed_batch(texts: list[str], model: str, keep_alive: str | int = "10m") -> np.ndarray:
    payload = {"model": model, "input": texts, "keep_alive": keep_alive}
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        arr = np.asarray(json.loads(r.read().decode("utf-8"))["embeddings"], dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.where(norms > 1e-12, norms, 1.0)


def eval_dense_recall(
    lme: list[dict[str, Any]],
    indices: list[int],
    sid_to_chunks: dict[str, list[int]],
    chunk_sids: list[str],
    chunk_embs: np.ndarray,
    query_embs: np.ndarray,
    label: str,
) -> None:
    hits10 = hits15 = hits20 = ans = 0
    for qi in indices:
        q = lme[qi]
        if "_abs" in q["question_id"]:
            continue
        ans += 1
        gold = set(q["answer_session_ids"])
        c_idx = []
        seen = set()
        for sid in q["haystack_session_ids"]:
            if sid not in seen:
                seen.add(sid)
                c_idx.extend(sid_to_chunks[sid])
        scores = chunk_embs[c_idx] @ query_embs[qi]
        order = np.argsort(-scores, kind="mergesort")
        sids: list[str] = []
        seen_s = set()
        for pos in order:
            s = chunk_sids[c_idx[int(pos)]]
            if s not in seen_s:
                seen_s.add(s)
                sids.append(s)
                if len(sids) >= 20:
                    break
        hits10 += int(gold.issubset(set(sids[:10])))
        hits15 += int(gold.issubset(set(sids[:15])))
        hits20 += int(gold.issubset(set(sids[:20])))
    print(
        f"DENSE_RECALL [{label}] (n_ans={ans}): "
        f"AllGold@10={hits10}/{ans} ({100*hits10/ans:.2f}%) | "
        f"AllGold@15={hits15}/{ans} ({100*hits15/ans:.2f}%) | "
        f"AllGold@20={hits20}/{ans} ({100*hits20/ans:.2f}%)",
        flush=True,
    )


def main() -> None:
    global LME_PATH, EMB_META_PATH, NOMIC_NPZ_PATH, OUT_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--lme-json", default=str(LME_PATH))
    ap.add_argument("--meta-json", default=str(EMB_META_PATH))
    ap.add_argument("--nomic-npz", default=str(NOMIC_NPZ_PATH))
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--model", default="qwen3-embedding:0.6b")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--all500", action="store_true")
    args = ap.parse_args()
    LME_PATH, EMB_META_PATH, NOMIC_NPZ_PATH, OUT_DIR = Path(args.lme_json), Path(args.meta_json), Path(args.nomic_npz), Path(args.out_dir)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    lme = json.loads(LME_PATH.read_text(encoding="utf-8"))
    meta = json.loads(EMB_META_PATH.read_text(encoding="utf-8"))
    chunk_texts: list[str] = meta["chunk_texts"]
    chunk_sids: list[str] = meta["chunk_sids"]
    sid_to_chunks: dict[str, list[int]] = collections.defaultdict(list)
    for i, sid in enumerate(chunk_sids):
        sid_to_chunks[sid].append(i)

    s100 = stratified_100(lme, seed=42)
    s100_cidxs = sorted({ci for qi in s100 for sid in lme[qi]["haystack_session_ids"] for ci in sid_to_chunks[sid]})
    print(f"[Embed Qwen3] model={args.model} total_chunks={len(chunk_texts)} n100_chunks={len(s100_cidxs)}", flush=True)

    # 1. Embed ALL 500 queries with official Qwen3-Embedding query instruction (~5s)
    q_texts = [f"{QUERY_INSTRUCT}{q['question']}" for q in lme]
    q_batches = []
    for st in range(0, len(q_texts), args.batch_size):
        q_batches.append(embed_batch(q_texts[st : st + args.batch_size], args.model))
    query_embs = np.vstack(q_batches)
    dim = int(query_embs.shape[1])
    print(f"[Embed Qwen3] Embedded 500 queries (dim={dim})", flush=True)

    # Allocate full (60028, dim) float32 array (only ~245 MB) so indices stay 1:1 with chunk_texts!
    out_npz = OUT_DIR / ("lme500_qwen3_06b.npz" if args.all500 else "lme100_qwen3_06b.npz")
    chunk_embs = np.zeros((len(chunk_texts), dim), dtype=np.float32)

    s100_cache = OUT_DIR / "lme100_qwen3_06b.npz"
    if args.all500 and s100_cache.exists():
        cached = np.load(s100_cache)
        chunk_embs = np.asarray(cached["chunk_embeddings"], dtype=np.float32).copy()
        query_embs = np.asarray(cached["query_embeddings"], dtype=np.float32).copy()
        s100_set = set(s100_cidxs)
        ordered = [i for i in range(len(chunk_texts)) if i not in s100_set]
        s100_saved = True
        print(f"[Embed Qwen3] Reused {len(s100_set)} cached n=100 embeddings; remaining={len(ordered)}", flush=True)
    elif args.all500:
        s100_set = set(s100_cidxs)
        ordered = s100_cidxs + [i for i in range(len(chunk_texts)) if i not in s100_set]
        s100_saved = False
    else:
        ordered = s100_cidxs
        s100_saved = False

    t0 = time.perf_counter()
    for pos in range(0, len(ordered), args.batch_size):
        idxs = ordered[pos : pos + args.batch_size]
        txts = [chunk_texts[i][:24000] for i in idxs]
        is_last = (pos + args.batch_size >= len(ordered))
        embs = embed_batch(txts, args.model, keep_alive=0 if is_last else "10m")
        chunk_embs[idxs] = embs
        done = min(pos + args.batch_size, len(ordered))
        if done % 1024 == 0 or done == len(ordered):
            rate = done / max(time.perf_counter() - t0, 1e-6)
            rem_min = (len(ordered) - done) / max(rate, 1e-6) / 60.0
            print(f"  [Embed Qwen3] {done}/{len(ordered)} ({rate:.1f}/s, ETA {rem_min:.1f}m)", flush=True)
        if not s100_saved and done >= len(s100_cidxs):
            s100_saved = True
            np.savez(OUT_DIR / "lme100_qwen3_06b.npz", chunk_embeddings=chunk_embs, query_embeddings=query_embs)
            eval_dense_recall(lme, s100, sid_to_chunks, chunk_sids, chunk_embs, query_embs, "qwen3-0.6b n=100")
            if NOMIC_NPZ_PATH.exists():
                nomic = np.load(NOMIC_NPZ_PATH)
                eval_dense_recall(lme, s100, sid_to_chunks, chunk_sids, nomic["chunk_embeddings"], nomic["query_embeddings"], "nomic-embed n=100")

    if args.all500:
        np.savez(OUT_DIR / "lme500_qwen3_06b.npz", chunk_embeddings=chunk_embs, query_embeddings=query_embs)
        eval_dense_recall(lme, list(range(len(lme))), sid_to_chunks, chunk_sids, chunk_embs, query_embs, "qwen3-0.6b ALL500")
        if NOMIC_NPZ_PATH.exists():
            nomic = np.load(NOMIC_NPZ_PATH)
            eval_dense_recall(lme, list(range(len(lme))), sid_to_chunks, chunk_sids, nomic["chunk_embeddings"], nomic["query_embeddings"], "nomic-embed ALL500")
    print("EMBED_QWEN3_DONE", flush=True)


if __name__ == "__main__":
    main()

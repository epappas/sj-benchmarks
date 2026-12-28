#!/usr/bin/env python3
"""MemoryArena HTTP Memory Server (v2) for `formal_reasoning_math` (16-step chains).

Supports 4 paired arms over MemoryArena's exact HTTP contract (`/memory/initialize`,
`/memory/add`, `/memory/wrap_user_prompt`, `/memory/close`):
  1. `sj_v042_stateful_v2`     — SpacejarStatefulMemorySystem (shipped v0.4.2 sjctl + qwen3-embedding:0.6b
                                 + exact LaTeX symbol index + predecessor anchor + chronological budget)
  2. `memoryarena_bm25`        — Verbatim MemoryArena BM25Okapi baseline (top_k=3)
  3. `memoryarena_dense_rag`   — Verbatim MemoryArena cosine Dense RAG (identical qwen3-embedding:0.6b, top_k=3)
  4. `memoryarena_long_context`— Verbatim MemoryArena LongContext ceiling (full prior history)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import math
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Sequence

import requests
import tiktoken
from rank_bm25 import BM25Okapi

from sj_memory_arena_v2 import SpacejarStatefulMemorySystem


class VerbatimBM25:
    def __init__(self, max_tokens: int = 2048, top_k: int = 3) -> None:
        self.max_tokens = max_tokens
        self.top_k = top_k
        self.tokenizer = tiktoken.encoding_for_model("gpt-4o-mini")
        self._chunks: List[str] = []
        self._corpus: List[List[str]] = []
        self._bm25: Optional[BM25Okapi] = None

    def _split(self, chunk: str) -> List[str]:
        toks = self.tokenizer.encode(chunk, disallowed_special=())
        if len(toks) <= self.max_tokens:
            return [chunk]
        return [self.tokenizer.decode(toks[i : i + self.max_tokens]) for i in range(0, len(toks), self.max_tokens)]

    @staticmethod
    def _tok(text: str) -> List[str]:
        return re.findall(r"[a-z0-9]+", text.lower())

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        for piece in self._split(chunk):
            if piece.strip():
                self._chunks.append(piece)
                self._corpus.append(self._tok(piece))
                self._bm25 = BM25Okapi(self._corpus)
        return {"chunks": len(self._chunks)}

    def wrap_user_prompt(self, prompt: str) -> str:
        lines = ["<memory_context>"]
        if not self._chunks or self._bm25 is None:
            lines.append("None")
        else:
            q_terms = self._tok(prompt)
            if not q_terms:
                lines.append("None")
            else:
                scores = self._bm25.get_scores(q_terms)
                ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[: self.top_k]
                for idx, _ in ranked:
                    lines.append(f"<memory>{self._chunks[idx]}</memory>")
        lines.append("</memory_context>")
        lines.append(f"User: {prompt}")
        return "\n".join(lines)

    def get_stats(self) -> Dict[str, Any]:
        return {"chunks": len(self._chunks)}

    def close(self) -> None:
        pass


class VerbatimDenseRAG:
    def __init__(
        self,
        embed_url: str = "http://127.0.0.1:11434/api/embed",
        embed_model: str = "qwen3-embedding:0.6b",
        max_tokens: int = 2048,
        top_k: int = 3,
    ) -> None:
        self.embed_url = embed_url
        self.embed_model = embed_model
        self.max_tokens = max_tokens
        self.top_k = top_k
        self.tokenizer = tiktoken.encoding_for_model("gpt-4o-mini")
        self._chunks: List[str] = []
        self._embeddings: List[List[float]] = []

    def _split(self, chunk: str) -> List[str]:
        toks = self.tokenizer.encode(chunk, disallowed_special=())
        if len(toks) <= self.max_tokens:
            return [chunk]
        return [self.tokenizer.decode(toks[i : i + self.max_tokens]) for i in range(0, len(toks), self.max_tokens)]

    def _embed(self, text: str) -> List[float]:
        r = requests.post(
            self.embed_url,
            json={"model": self.embed_model, "input": text[:20000], "keep_alive": "15m"},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["embeddings"][0]

    @staticmethod
    def _norm(v: Sequence[float]) -> float:
        return math.sqrt(sum(x * x for x in v))

    def _cosine(self, q: Sequence[float], qn: float, d: Sequence[float]) -> float:
        denom = qn * self._norm(d)
        return (sum(a * b for a, b in zip(q, d)) / denom) if denom > 0 else 0.0

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        for piece in self._split(chunk):
            if piece.strip():
                self._chunks.append(piece)
                self._embeddings.append(self._embed(piece))
        return {"chunks": len(self._chunks)}

    def wrap_user_prompt(self, prompt: str) -> str:
        lines = ["<memory_context>"]
        if not self._embeddings:
            lines.append("None")
        else:
            q_emb = self._embed(prompt)
            qn = self._norm(q_emb)
            scored = [(self._cosine(q_emb, qn, emb), idx) for idx, emb in enumerate(self._embeddings)]
            top = sorted(scored, key=lambda x: x[0], reverse=True)[: self.top_k]
            hits = [self._chunks[idx] for score, idx in top if score > 0]
            if hits:
                for chunk in hits:
                    lines.append(f"<memory>{chunk}</memory>")
            else:
                lines.append("None")
        lines.append("</memory_context>")
        lines.append(f"User: {prompt}")
        return "\n".join(lines)

    def get_stats(self) -> Dict[str, Any]:
        return {"chunks": len(self._chunks)}

    def close(self) -> None:
        pass


class VerbatimLongContext:
    def __init__(self) -> None:
        self._chunks: List[str] = []

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        if chunk.strip():
            self._chunks.append(chunk)
        return {"chunks": len(self._chunks)}

    def wrap_user_prompt(self, prompt: str) -> str:
        lines = ["<memory_context>"]
        if not self._chunks:
            lines.append("None")
        else:
            for chunk in self._chunks:
                lines.append(f"<memory>{chunk}</memory>")
        lines.append("</memory_context>")
        lines.append(f"User: {prompt}")
        return "\n".join(lines)

    def get_stats(self) -> Dict[str, Any]:
        return {"chunks": len(self._chunks)}

    def close(self) -> None:
        pass


class ServerState:
    def __init__(self, sjctl_path: str, work_root: str) -> None:
        self.sjctl_path = sjctl_path
        self.work_root = work_root
        self.lock = threading.Lock()
        self.sessions: Dict[str, tuple[str, Any, threading.Lock]] = {}
        self.tokenizer = tiktoken.encoding_for_model("gpt-4o-mini")

    def initialize(self, user_id: str, name: str) -> Dict[str, Any]:
        if name == "sj_v042_stateful_v2":
            obj: Any = SpacejarStatefulMemorySystem(
                sjctl_path=self.sjctl_path,
                user_id=user_id,
                work_root=self.work_root,
                embed_model="qwen3-embedding:0.6b",
                embed_dim=1024,
                top_k=6,
                max_context_tokens=2800,
            )
        elif name == "memoryarena_bm25":
            obj = VerbatimBM25(max_tokens=2048, top_k=3)
        elif name == "memoryarena_dense_rag":
            obj = VerbatimDenseRAG(embed_model="qwen3-embedding:0.6b", max_tokens=2048, top_k=3)
        elif name == "memoryarena_long_context":
            obj = VerbatimLongContext()
        else:
            raise ValueError(f"Unsupported memory_system_name: {name}")

        with self.lock:
            old = self.sessions.pop(user_id, None)
            if old is not None:
                old[1].close()
            self.sessions[user_id] = (name, obj, threading.Lock())
        return {"status": "ok", "user_id": user_id, "memory_system_name": name}

    def _get(self, user_id: str, name: str) -> tuple[Any, threading.Lock]:
        with self.lock:
            entry = self.sessions.get(user_id)
        if entry is None:
            raise KeyError(f"User {user_id} not initialized")
        if entry[0] != name:
            raise ValueError(f"Mismatched memory_system for {user_id}")
        return entry[1], entry[2]

    def add(self, user_id: str, name: str, chunk: str) -> Dict[str, Any]:
        obj, slock = self._get(user_id, name)
        with slock:
            resp = obj.add_chunk(chunk)
        return {"status": "ok", "user_id": user_id, "response": resp}

    def wrap(self, user_id: str, name: str, question: str) -> Dict[str, Any]:
        obj, slock = self._get(user_id, name)
        with slock:
            prompt = obj.wrap_user_prompt(question)
        mem_ctx = prompt.split("<memory_context>", 1)[1].split("</memory_context>", 1)[0] if "<memory_context>" in prompt else ""
        mem_toks = len(self.tokenizer.encode(mem_ctx, disallowed_special=()))
        return {"status": "ok", "user_id": user_id, "prompt": prompt, "memory_context": mem_ctx, "memory_tokens": mem_toks}

    def close_session(self, user_id: str, name: str) -> Dict[str, Any]:
        with self.lock:
            entry = self.sessions.pop(user_id, None)
        if entry is None:
            return {"status": "ok", "stats": {}}
        obj, slock = entry[1], entry[2]
        with slock:
            stats = obj.get_stats()
            obj.close()
        return {"status": "ok", "user_id": user_id, "stats": stats}


def make_handler(state: ServerState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send(self, code: int, obj: Dict[str, Any]) -> None:
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._send(200, {"status": "ok"}) if self.path == "/health" else self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path == "/memory/initialize":
                    res = state.initialize(req["user_id"], req["memory_system_name"])
                elif self.path == "/memory/add":
                    res = state.add(req["user_id"], req["memory_system_name"], req["chunk"])
                elif self.path == "/memory/wrap_user_prompt":
                    res = state.wrap(req["user_id"], req["memory_system_name"], req["question"])
                elif self.path == "/memory/close":
                    res = state.close_session(req["user_id"], req["memory_system_name"])
                else:
                    self._send(404, {"error": f"unknown path {self.path}"})
                    return
                self._send(200, res)
            except Exception as exc:
                self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18421)
    ap.add_argument("--sjctl", default=shutil.which("sjctl") or "sjctl")
    ap.add_argument("--work-root", default=os.path.join(tempfile.gettempdir(), "sj-memoryarena-stores"))
    args = ap.parse_args()
    state = ServerState(args.sjctl, args.work_root)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    print(f"MEMORYARENA_V2_READY http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

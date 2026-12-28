#!/usr/bin/env python3
"""Spacejar Stateful Memory System (v2) for ZexueHe/MemoryArena.

Drop-in MemoryArena backend implementing the exact 2-method contract:
  - `add_chunk(chunk: str)`
  - `wrap_user_prompt(prompt: str) -> str`

Backed by ACTUAL shipped SJ v0.4.2 `sjctl` (`init`, `remember`, `recall`) with live
`qwen3-embedding:0.6b` (1024-dim, 32k context) via local Ollama.

Key v2 upgrades over naive chunk RAG:
  1. Concise Result Extraction + Symbol Indexing: extracts exact LaTeX/domain symbols
     (`\\eqref{...}`, `\\ref{...}`, `Lemma/Theorem/Prop/Eq/Day ...`) and stores a compact
     distilled result claim in SJ while preserving the full verbatim chunk in SJ's
     content-addressed `Evidence` store.
  2. Multi-Signal Retrieval: fuses SJ v0.4.2 hybrid BM25 + qwen3-embedding RRF with
     exact symbol-match hits AND immediate predecessor anchoring (`step_{k-1}`), so
     12-16 step interdependent chains never drop an immediate prerequisite or named lemma.
  3. Chronological Ordering + State-First Formatting: orders recalled steps oldest -> newest
     within a tight token budget (`<= max_context_tokens`), avoiding both top-3 truncation
     and full-history scratchwork dilution.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import tiktoken

SCHEMA_DEF = {
    "entityTypes": {"names": ["StepRecord"]},
    "predicates": [
        {
            "predicate": {"id": "step_result", "version": 1},
            "subjectTypes": ["StepRecord"],
            "literals": {"types": ["LITERAL_TYPE_STRING"]},
        },
        {
            "predicate": {"id": "symbols", "version": 1},
            "subjectTypes": ["StepRecord"],
            "literals": {"types": ["LITERAL_TYPE_STRING"]},
        },
    ],
}

SYMBOL_RE = re.compile(
    r"(?:\\(?:eq)?ref\{([^}]+)\}|\\label\{([^}]+)\}|"
    r"\b(Lemma|Theorem|Proposition|Corollary|Definition|Equation|Eq\.?|Remark|Assumption|"
    r"Condition|Notation|Section|Sec\.?|Appendix|Claim|Conjecture|Example|Day|Step|Part)"
    r"\s*[~]?\s*\(?([A-Z]?[0-9]+(?:\.[0-9]+)*[a-z]?)\)?)",
    re.IGNORECASE,
)

_CANON_KIND = {
    "equation": "eq",
    "eq.": "eq",
    "eq": "eq",
    "section": "sec",
    "sec.": "sec",
    "sec": "sec",
}

_BG_EXTRACT_RE = re.compile(
    r"###\s*BACKGROUND:\s*\n(.*?)(?:\n\s*###\s*PROBLEM:|\Z)",
    re.DOTALL | re.IGNORECASE,
)


def extract_symbols(text: str) -> List[str]:
    found: List[str] = []
    seen: Set[str] = set()
    for m in SYMBOL_RE.finditer(text):
        if m.group(1) or m.group(2):
            tok = (m.group(1) or m.group(2)).strip().lower()
            tok = re.sub(r"\s+", " ", tok)
        else:
            kind = m.group(3).strip().lower()
            kind = _CANON_KIND.get(kind, kind)
            num = m.group(4).strip().lower()
            tok = f"{kind} {num}"
        if tok and tok not in seen:
            seen.add(tok)
            found.append(tok)
    return found[:32]


def extract_background(prompt: str) -> Optional[str]:
    m = _BG_EXTRACT_RE.search(prompt or "")
    if not m:
        return None
    bg = m.group(1).strip()
    if not bg or bg.lower().rstrip(".") in ("no information provided", "none", "n/a", "empty"):
        return None
    return bg


def distill_step(chunk: str, tokenizer: Any, max_val_tokens: int = 420) -> str:
    """Create a compact, result-focused distillation of a task+solution chunk without
    requiring an extra LLM call: preserves the Task statement AND the concluding boxed/final
    result equations while trimming verbose middle scratchwork."""
    toks = tokenizer.encode(chunk, disallowed_special=())
    if len(toks) <= max_val_tokens:
        return chunk.strip()
    if "## solution:" in chunk:
        task_part, sol_part = chunk.split("## solution:", 1)
        t_toks = tokenizer.encode(task_part.strip(), disallowed_special=())[:180]
        s_toks = tokenizer.encode(sol_part.strip(), disallowed_special=())
        # Keep the beginning (definitions/setup) + the end (final boxed/concluded answer!)
        rem = max_val_tokens - len(t_toks) - 16
        if len(s_toks) <= rem:
            sol_keep = sol_part.strip()
        else:
            head_n = max(48, rem // 3)
            tail_n = max(96, rem - head_n)
            sol_keep = (
                tokenizer.decode(s_toks[:head_n]).strip()
                + "\n...\n"
                + tokenizer.decode(s_toks[-tail_n:]).strip()
            )
        return f"{tokenizer.decode(t_toks).strip()}\n## solution: {sol_keep}"
    head = tokenizer.decode(toks[: max_val_tokens // 2])
    tail = tokenizer.decode(toks[-(max_val_tokens // 2) :])
    return f"{head.strip()}\n...\n{tail.strip()}"


def _utf8_truncate(text: str, max_bytes: int) -> str:
    b = text.encode("utf-8")
    if len(b) <= max_bytes:
        return text
    return b[:max_bytes].decode("utf-8", errors="ignore").strip()


_PROB_EXTRACT_RE = re.compile(r"###\s*PROBLEM:\s*\n(.*)\Z", re.DOTALL | re.IGNORECASE)


def _build_recall_query(prompt: str, max_bytes: int = 3600) -> str:
    """Put the actual PROBLEM first so long BACKGROUND sections never truncate the question,
    and enforce SJ's 4096-byte search query limit with safety margin."""
    m = _PROB_EXTRACT_RE.search(prompt or "")
    if m:
        prob = m.group(1).strip()
        bg = extract_background(prompt) or ""
        combined = f"{prob}\n{bg}".strip() if bg else prob
        return _utf8_truncate(combined, max_bytes)
    return _utf8_truncate((prompt or "").strip(), max_bytes)


class SpacejarStatefulMemorySystem:
    """MemoryArena-compatible stateful & symbol-indexed SJ v0.4.2 memory backend."""

    def __init__(
        self,
        sjctl_path: str,
        embed_url: str = "http://127.0.0.1:11434/api/embed",
        embed_model: str = "qwen3-embedding:0.6b",
        embed_dim: int = 1024,
        embed_api: str = "ollama",
        embed_timeout_ms: int = 20000,
        top_k: int = 6,
        max_context_tokens: int = 2800,
        user_id: Optional[str] = None,
        work_root: Optional[str] = None,
    ) -> None:
        self.sjctl_path = str(sjctl_path)
        self.top_k = top_k
        self.max_context_tokens = max_context_tokens
        self.user_id = user_id or str(uuid.uuid4())
        self.tokenizer = tiktoken.encoding_for_model("gpt-4o-mini")

        base = Path(work_root) if work_root else Path(tempfile.gettempdir())
        base.mkdir(parents=True, exist_ok=True)
        safe_uid = re.sub(r"[^a-zA-Z0-9_-]", "_", self.user_id)[:48]
        self._dir = Path(tempfile.mkdtemp(prefix=f"sj_ma2_{safe_uid}_", dir=str(base)))
        self._state = self._dir / "state"
        self._schema = self._dir / "schema.json"
        self._schema.write_text(json.dumps(SCHEMA_DEF), encoding="utf-8")

        self._env = os.environ.copy()
        self._env.update(
            {
                "SJ_EMBED_URL": embed_url,
                "SJ_EMBED_MODEL": embed_model,
                "SJ_EMBED_DIM": str(embed_dim),
                "SJ_EMBED_API": embed_api,
                "SJ_EMBED_TIMEOUT_MS": str(embed_timeout_ms),
            }
        )
        self._run_sjctl(["init", "--schema", str(self._schema)])

        self._step_seq = 0
        # Ordered step ledger mapping entity_id <-> step record for O(1) chronological sort + symbol index
        self._steps: List[Dict[str, Any]] = []
        self._ent_to_step: Dict[str, int] = {}
        self._sym_to_steps: Dict[str, List[int]] = {}
        self._seen_bg_hashes: Set[str] = set()
        self.stats: Dict[str, Any] = {
            "adds": 0,
            "background_adds": 0,
            "recalls": 0,
            "hybrid_recalls": 0,
            "lexical_fallback_recalls": 0,
            "remember_ms": [],
            "recall_ms": [],
            "symbol_hits": 0,
        }

    def _run_sjctl(self, args: List[str]) -> Dict[str, Any]:
        proc = subprocess.run(
            [self.sjctl_path, "--state", str(self._state)] + args,
            env=self._env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"sjctl failed rc={proc.returncode} args={args[:4]}: {proc.stderr[:300]} {proc.stdout[:300]}"
            )
        out = proc.stdout.strip()
        return json.loads(out) if out else {}

    def _store_record(self, text: str, kind: str = "step") -> Dict[str, Any]:
        self._step_seq += 1
        step_idx = self._step_seq
        subject = f"{kind}-{step_idx:04d}"
        max_val = 750 if kind == "bg" else 420
        distilled = _utf8_truncate(distill_step(text, self.tokenizer, max_val_tokens=max_val), 6000)
        syms = extract_symbols(text)
        # Keep verbatim quote <= 1600 tokens & <= 12000 UTF-8 bytes inside SJ's content-addressed evidence store
        q_toks = self.tokenizer.encode(text, disallowed_special=())
        verbatim = _utf8_truncate(text if len(q_toks) <= 1600 else self.tokenizer.decode(q_toks[:1600]), 12000)

        t0 = time.perf_counter()
        rep = self._run_sjctl(
            [
                "remember",
                "--subject", subject,
                "--subject-type", "StepRecord",
                "--predicate", "step_result",
                "--value", distilled,
                "--quote", verbatim,
                "--source-label", f"memoryarena/{subject}",
            ]
        )
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        ent_id = rep.get("subjectId") or rep.get("entityId") or subject

        rec = {
            "step_idx": step_idx,
            "kind": kind,
            "subject": subject,
            "entity_id": ent_id,
            "distilled": distilled,
            "verbatim": verbatim,
            "symbols": syms,
        }
        pos = len(self._steps)
        self._steps.append(rec)
        self._ent_to_step[ent_id] = pos
        for s in syms:
            self._sym_to_steps.setdefault(s, []).append(pos)

        self.stats["adds"] += 1
        if kind == "bg":
            self.stats["background_adds"] += 1
        self.stats["remember_ms"].append(dt_ms)
        return rep

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        text = (chunk or "").strip()
        if not text:
            return {"skipped": True}
        # Skip MemoryArena's placeholder "Initial result: Empty" so it never steals a top-k slot!
        if text.lower().startswith("initial result: empty"):
            return {"skipped_empty_init": True}
        return self._store_record(text, kind="step")

    def _retrieve_steps(self, prompt: str) -> List[Dict[str, Any]]:
        if not self._steps:
            return []

        # 1. SJ v0.4.2 hybrid BM25 + qwen3-embedding RRF recall (strict <= 3600 UTF-8 bytes, PROBLEM first!)
        q_str = _build_recall_query(prompt, max_bytes=3600)
        t0 = time.perf_counter()
        reply = self._run_sjctl(["recall", "--query", q_str, "--limit", str(min(12, max(self.top_k * 2, 8)))])
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.stats["recalls"] += 1
        self.stats["recall_ms"].append(dt_ms)
        if reply.get("retrievalMode") == "hybrid":
            self.stats["hybrid_recalls"] += 1
        elif reply.get("retrievalMode") == "lexical_fallback":
            self.stats["lexical_fallback_recalls"] += 1

        # Fuse 3 signals via RRF:
        #   (a) SJ hybrid rank
        #   (b) Exact symbol match (LaTeX \eqref/\ref/Lemma/Theorem/Assumption/Eq referenced in prompt!)
        #   (c) Sequential recency prior (immediate predecessor steps on chained reasoning)
        rrf_scores: Dict[int, float] = {}
        for rank, res in enumerate(reply.get("results") or [], start=1):
            ent_id = res.get("entityId", "")
            pos = self._ent_to_step.get(ent_id)
            if pos is not None:
                rrf_scores[pos] = rrf_scores.get(pos, 0.0) + 1.0 / (20.0 + rank)

        q_syms = extract_symbols(prompt)
        sym_matched: Set[int] = set()
        for sym in q_syms:
            for pos in self._sym_to_steps.get(sym, []):
                sym_matched.add(pos)
                rrf_scores[pos] = rrf_scores.get(pos, 0.0) + 0.07
        if sym_matched:
            self.stats["symbol_hits"] += len(sym_matched)

        # Always guarantee the immediate predecessor step(s) have a strong recency prior
        step_positions = [i for i, st in enumerate(self._steps) if st.get("kind") == "step"]
        if step_positions:
            rrf_scores[step_positions[-1]] = rrf_scores.get(step_positions[-1], 0.0) + 0.08
            if len(step_positions) >= 2:
                rrf_scores[step_positions[-2]] = rrf_scores.get(step_positions[-2], 0.0) + 0.03

        # Pick top_k records by fused score, then sort CHRONOLOGICALLY (oldest -> newest)
        chosen_pos = [p for p, _ in sorted(rrf_scores.items(), key=lambda kv: (-kv[1], kv[0]))[: self.top_k]]
        chosen_pos.sort()
        return [self._steps[p] for p in chosen_pos]

    def wrap_user_prompt(self, prompt: str) -> str:
        lines = ["<memory_context>"]
        steps = self._retrieve_steps(prompt)
        if not steps:
            lines.append("None")
        else:
            used_toks = 0
            # Give full verbatim text to the most recent 2 selected steps (and symbol-matched backgrounds)
            # if budget allows, and compact distilled results to earlier steps so ALL top_k fit cleanly!
            for i, st in enumerate(steps):
                is_recent = i >= len(steps) - 2
                label = "Prior Setup / Background" if st.get("kind") == "bg" else f"Prior Step {st['step_idx']}"
                body = st["verbatim"] if is_recent else st["distilled"]
                entry = f"[{label}]\n{body}"
                tlen = len(self.tokenizer.encode(entry, disallowed_special=()))
                if used_toks + tlen > self.max_context_tokens:
                    entry = f"[{label}]\n{st['distilled']}"
                    tlen = len(self.tokenizer.encode(entry, disallowed_special=()))
                if used_toks + tlen <= self.max_context_tokens or used_toks == 0:
                    lines.append(f"<memory>{entry}</memory>")
                    used_toks += tlen
        lines.append("</memory_context>")
        lines.append(f"User: {prompt}")

        # Statefully remember any NEW background/setup declarations introduced in this turn
        # (stored AFTER wrapping the current prompt so it is never echoed back on the same turn,
        #  and is available via hybrid + symbol search on all later turns!)
        bg = extract_background(prompt)
        if bg:
            h = hashlib.sha256(bg.encode("utf-8")).hexdigest()
            if h not in self._seen_bg_hashes:
                self._seen_bg_hashes.add(h)
                self._store_record(f"## Background Setup & Definitions:\n{bg}", kind="bg")

        return "\n".join(lines)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "adds": self.stats["adds"],
            "background_adds": self.stats["background_adds"],
            "recalls": self.stats["recalls"],
            "hybrid_recalls": self.stats["hybrid_recalls"],
            "lexical_fallback_recalls": self.stats["lexical_fallback_recalls"],
            "symbol_hits": self.stats["symbol_hits"],
            "mean_remember_ms": round(sum(self.stats["remember_ms"]) / len(self.stats["remember_ms"]), 2)
            if self.stats["remember_ms"] else 0.0,
            "mean_recall_ms": round(sum(self.stats["recall_ms"]) / len(self.stats["recall_ms"]), 2)
            if self.stats["recall_ms"] else 0.0,
        }

    def close(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

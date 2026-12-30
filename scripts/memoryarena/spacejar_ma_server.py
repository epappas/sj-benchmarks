#!/usr/bin/env python3
"""Unified MemoryArena HTTP Memory Server backed by shipped SpaceJar v0.4.3.

Speaks the exact upstream ZexueHe/MemoryArena FastAPI contract (`memory/client.py`):
  - POST /memory/initialize       {user_id, memory_system_name}
  - POST /memory/add              {user_id, chunk, memory_system_name}
  - POST /memory/wrap_user_prompt {user_id, question, memory_system_name}
  - GET  /memory/all_stats        (optional live telemetry read)
  - POST /memory/close            {user_id, memory_system_name} (cleanup + telemetry)

Supported paired arms (identical local Ollama qwen3-embedding:0.6b embedder):
  - `spacejar_v043`          : Shipped SpaceJar v0.4.3 (`sjctl` + warm `sjd`/`sjd-gpu`, Format-3
                               store per user_id) combining native hybrid BM25 + 1024d
                               vector search, SHA-256 verbatim Sources, compact structured
                               claim extraction (stripping verbose ReAct tool-dump bloat),
                               explicit entity-mention graph links, and anchor/predecessor
                               continuity under a clean chronological token budget.
  - `memoryarena_dense_rag`  : Verbatim upstream MemoryArena RAGMemorySystem (`max_tokens=2048`,
                               `top_k=3`, cosine similarity on identical `qwen3-embedding:0.6b`).
  - `memoryarena_bm25`       : Verbatim upstream MemoryArena RAGMemorySystem (`bm25`, `top_k=3`).
  - `memoryarena_long_context`: Verbatim upstream LongContextMemorySystem (unbounded history).
"""
from __future__ import annotations

import argparse
import atexit
import base64
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from rank_bm25 import BM25Okapi
import tiktoken
import uvicorn


SJ_NS = uuid.UUID("9c2e8a41-4b6d-4f10-8e33-1a5f72b09c11")
WORD_RE = re.compile(r"[a-z0-9]+")
PROPER_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,20}(?:[ ]+[A-Z][a-z]{2,20})?)\b")
ID_TOKEN_RE = re.compile(r"\b(?:B0[A-Z0-9]{8}|F\d{5,9}|[A-Z]{2,5}-\d{2,8})\b")
STOP_NAMES = frozenset({
    "The", "This", "That", "These", "Those", "Please", "Hello", "User", "Assistant",
    "Day", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December", "Flight", "Number", "Hotel", "Restaurant",
    "Breakfast", "Lunch", "Dinner", "Attraction", "Accommodation", "Transportation",
    "Morning", "Afternoon", "Evening", "Night", "City", "State", "Plan", "Trip",
    "Search", "Click", "Buy", "Product", "Price", "Item", "Step", "Task", "Query",
    "Background", "Problem", "Answer", "Summary", "Based", "However", "Also", "Note",
    "For", "From", "With", "After", "Before", "During", "Under", "About", "Into",
    "You", "Your", "Our", "Their", "What", "Which", "Where", "When", "Who", "Why", "How",
    "Yes", "No", "None", "True", "False", "Total", "Budget", "Final", "Current",
})

SJ_SCHEMA = {
    "entityTypes": {"names": ["Memory", "AnchorEntity"]},
    "relationTypes": [
        {"name": "NEXT_MEMORY", "source": "Memory", "target": "Memory"},
        {"name": "ABOUT_ENTITY", "source": "Memory", "target": "AnchorEntity"},
    ],
    "predicates": [
        {
            "predicate": {"id": "memory_text", "version": 1},
            "subjectTypes": ["Memory", "AnchorEntity"],
            "literals": {"types": ["LITERAL_TYPE_STRING"]},
            "cardinality": "CARDINALITY_MULTI",
        }
    ],
}

TOKENIZER = tiktoken.encoding_for_model("gpt-4o-mini")


def count_tokens(text: str) -> int:
    return len(TOKENIZER.encode(text or "", disallowed_special=()))


def l2_norm(vec: List[float]) -> List[float]:
    n = math.sqrt(sum(v * v for v in vec))
    return [float(v / n) for v in vec] if n > 1e-12 else vec


class OllamaEmbedder:
    """Thread-safe local Ollama embedder shared identically across SJ & Dense RAG."""

    def __init__(self, url: str = "http://127.0.0.1:11434/api/embed", model: str = "qwen3-embedding:0.6b"):
        self.url = url
        self.model = model
        self.dim = 1024 if "0.6b" in model else (2560 if "4b" in model else 768)
        self._lock = threading.Lock()

    def embed(self, text: str) -> List[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        chunk = [t[:8000] if t and t.strip() else "empty" for t in texts]
        payload = {"model": self.model, "input": chunk, "keep_alive": "60m"}
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with self._lock:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        embs = data["embeddings"]
        self.dim = len(embs[0])
        return [l2_norm([float(x) for x in v]) for v in embs]


def _extract_structured_memory(raw_chunk: str, turn_idx: int) -> Tuple[str, str, List[str], bool, bool]:
    """Deterministically distill a raw agent trace into a compact claim while preserving verbatim source.

    Returns (compact_claim, display_text, entity_keys, is_anchor, is_outcome).
    100% general across Travel, Shopping, Search, and Math JSON/text traces ($0.00 LLM).
    """
    text = (raw_chunk or "").strip()
    entities: List[str] = []
    seen_e: set[str] = set()

    def _add_entity(val: str) -> None:
        v = re.sub(r"[\x00-\x1f\x7f]+", " ", val).strip()
        v = re.sub(r"\s{2,}", " ", v)
        if len(v) >= 2 and v not in STOP_NAMES and v.lower() not in seen_e:
            seen_e.add(v.lower())
            entities.append(v)

    is_anchor = (turn_idx == 0)
    is_outcome = True
    parsed: Any = None
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
        except Exception:
            parsed = None

    if isinstance(parsed, dict):
        if parsed.get("is_base_person"):
            is_anchor = True
        if "done" in parsed and not parsed.get("done"):
            is_outcome = False
        parts: List[str] = []
        name = str(parsed.get("name") or "").strip()
        if name:
            _add_entity(name)
            parts.append(f"Entity/Person: {name}" + (" [BASE ANCHOR]" if parsed.get("is_base_person") else ""))

        # Preserve task/query + final decision/plan/answer cleanly, skipping huge raw scratchpad tool dumps!
        for key, label, cap in (
            ("query", "Request", 900),
            ("task", "Task", 900),
            ("question", "Question", 900),
            ("final_plan", "Final Plan", 2600),
            ("final_answer", "Final Answer", 2200),
            ("answer", "Answer", 2200),
            ("action", "Action/Outcome", 1600),
            ("result", "Result", 1600),
            ("summary", "Summary", 1600),
            ("judgement", "Feedback", 600),
        ):
            val = parsed.get(key)
            if val is not None and str(val).strip():
                val_s = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val).strip()
                parts.append(f"{label}: {val_s[:cap]}")

        # Capture any compact scalar metadata (price, asin, category, reward, status)
        scalars = []
        for k in ("asin", "target_asin", "product_id", "title", "price", "category", "reward", "status"):
            if k in parsed and parsed[k] is not None and str(parsed[k]).strip():
                v = str(parsed[k]).strip()
                scalars.append(f"{k}={v[:120]}")
                if k in ("asin", "target_asin", "product_id"):
                    _add_entity(v)
        if scalars:
            parts.append("Metadata: " + " | ".join(scalars))

        compact = "\n".join(parts).strip() if parts else text[:3200]
        display = compact
    else:
        # Plain-text memory chunk (e.g. Progressive Search, WebShop, Math):
        # Strip trailing raw tool-dump Trace payloads from the compact claim (verbatim raw text stays in SHA-256 Source!)
        trace_split = re.split(r"\n{1,2}Trace:\s*(?:\[|\{)", text, maxsplit=1)
        head = trace_split[0].strip() if len(trace_split) > 1 and len(trace_split[0].strip()) >= 24 else text

        # Detect intermediate non-terminal navigation steps vs terminal outcome steps
        if re.search(r"\bDone:\s*False\b", head):
            is_outcome = False
        elif re.search(r"\bDone:\s*True\b|Predicted Answer:|Final Answer:", head):
            is_outcome = True

        # For verbose intermediate web pages, cap observation bloat cleanly
        compact = head[:3200] if is_outcome else head[:1400]
        display = head[:3600] if is_outcome else head[:1600]

    # Extract explicit proper-noun entities & structured IDs from compact text
    for m in ID_TOKEN_RE.finditer(compact):
        _add_entity(m.group(0))
    for m in PROPER_NAME_RE.finditer(compact[:1500]):
        tok = m.group(1)
        if tok not in STOP_NAMES and tok.split()[0] not in STOP_NAMES:
            _add_entity(tok)

    return compact[:3800], display[:4000], entities[:16], is_anchor, is_outcome


class SpaceJarArenaMemory:
    """Shipped SpaceJar v0.4.3 Format-3 graph + hybrid BM25/vector memory for MemoryArena."""

    def __init__(
        self,
        user_id: str,
        sjctl_bin: str,
        sjd_bin: str,
        embedder: OllamaEmbedder,
        work_root: Path,
        top_k: int = 6,
        max_context_tokens: int = 4200,
    ):
        self.user_id = user_id
        self.sjctl_bin = sjctl_bin
        self.sjd_bin = sjd_bin
        self.embedder = embedder
        self.top_k = top_k
        self.max_context_tokens = max_context_tokens

        safe_uid = re.sub(r"[^A-Za-z0-9_.-]+", "_", user_id)[:80]
        self.work_dir = work_root / f"sj_{safe_uid}_{uuid.uuid4().hex[:8]}"
        self.store_dir = self.work_dir / "store"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._init_store()

        self._lock = threading.Lock()
        self._daemon_proc: Optional[subprocess.Popen[str]] = None
        self._daemon_addr: Optional[str] = None
        self._daemon_stderr: Optional[Path] = None

        self.memories: List[Dict[str, Any]] = []          # chronological list
        self.mem_by_id: Dict[str, Dict[str, Any]] = {}    # mem_uuid -> rec
        self.source_to_mem: Dict[str, str] = {}           # src_uuid -> mem_uuid
        self.entity_uuids: Dict[str, str] = {}            # lower(entity_name) -> entity_uuid
        self.uuid_to_ekey: Dict[str, str] = {}            # entity_uuid -> lower(entity_name)
        self.entity_to_mems: Dict[str, List[str]] = collections.defaultdict(list)
        self.anchor_uuids: List[str] = []

        self.stats: Dict[str, Any] = {
            "adds": 0,
            "recalls": 0,
            "sj_hybrid_recalls": 0,
            "entity_graph_hits": 0,
            "hop2_graph_hits": 0,
            "remember_ms_total": 0.0,
            "recall_ms_total": 0.0,
            "memory_tokens_list": [],
        }

    def _init_store(self) -> None:
        schema_path = self.work_dir / "schema.json"
        schema_path.write_text(json.dumps(SJ_SCHEMA), encoding="utf-8")
        res = subprocess.run(
            [self.sjctl_bin, "--state", str(self.store_dir), "init", "--schema", str(schema_path), "--if-absent", "true"],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"sjctl init failed: {res.stderr or res.stdout}")

    def _start_daemon(self) -> str:
        if self._daemon_proc is not None and self._daemon_proc.poll() is None and self._daemon_addr:
            return self._daemon_addr
        stderr_path = self.work_dir / f"sjd_{uuid.uuid4().hex[:6]}.stderr.log"
        fh = open(stderr_path, "wb")
        try:
            proc = subprocess.Popen(
                [
                    self.sjd_bin,
                    "--state", str(self.store_dir),
                    "--listen", "127.0.0.1:0",
                    "--read-cache-vector-mib", "64",
                    "--insecure-dev-local",
                ],
                stdout=subprocess.PIPE, stderr=fh, text=True,
            )
        finally:
            fh.close()
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        if not ready_line:
            err = stderr_path.read_text(errors="ignore") if stderr_path.exists() else ""
            proc.terminate()
            raise RuntimeError(f"SpaceJar daemon ({self.sjd_bin}) failed to start: {err}")
        ready = json.loads(ready_line)
        threading.Thread(target=lambda s: [None for _ in s], args=(proc.stdout,), daemon=True).start()
        self._daemon_proc = proc
        self._daemon_addr = str(ready["listening"])
        self._daemon_stderr = stderr_path
        return self._daemon_addr

    def _stop_daemon(self) -> None:
        proc = self._daemon_proc
        self._daemon_proc = None
        self._daemon_addr = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def close(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_daemon()
            shutil.rmtree(self.work_dir, ignore_errors=True)
            toks = self.stats["memory_tokens_list"]
            return {
                "adds": self.stats["adds"],
                "recalls": self.stats["recalls"],
                "sj_hybrid_recalls": self.stats["sj_hybrid_recalls"],
                "entity_graph_hits": self.stats["entity_graph_hits"],
                "hop2_graph_hits": self.stats["hop2_graph_hits"],
                "mean_remember_ms": round(self.stats["remember_ms_total"] / max(1, self.stats["adds"]), 2),
                "mean_recall_ms": round(self.stats["recall_ms_total"] / max(1, self.stats["recalls"]), 2),
                "avg_memory_tokens": round(sum(toks) / len(toks), 2) if toks else 0.0,
                "max_memory_tokens": max(toks) if toks else 0,
            }

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        with self._lock:
            self._stop_daemon()
            turn_idx = len(self.memories)
            compact, display, entities, is_anchor, is_outcome = _extract_structured_memory(chunk, turn_idx)
            vec = self.embedder.embed(compact)

            mem_uuid = str(uuid.uuid5(SJ_NS, f"{self.user_id}:mem:{turn_idx}"))
            raw_verbatim = (chunk or compact).strip()
            # Ensure compact claim is exact prefix of stored Source so SHA-256 Evidence span matches verbatim
            if not raw_verbatim.startswith(compact):
                full_source = (compact + "\n--- VERBATIM TRACE ---\n" + raw_verbatim)[:32000]
            else:
                full_source = raw_verbatim[:32000]

            full_bytes = full_source.encode("utf-8")
            claim_bytes = compact.encode("utf-8")
            if len(claim_bytes) > len(full_bytes):
                claim_bytes = full_bytes
                compact = claim_bytes.decode("utf-8", errors="ignore")
                claim_bytes = compact.encode("utf-8")

            src_id = str(uuid.uuid4())
            ev_id = str(uuid.uuid4())
            now_sec = int(time.time())

            items: List[Dict[str, Any]] = [
                {"createEntity": {"id": mem_uuid, "type": "Memory"}},
                {"source": {"id": src_id, "tenant": "default", "sha256": base64.b64encode(hashlib.sha256(full_bytes).digest()).decode("ascii")}},
                {"content": {"sourceId": src_id, "content": base64.b64encode(full_bytes).decode("ascii")}},
                {"evidence": {"id": ev_id, "tenant": "default", "sourceId": src_id, "span": {"start": "0", "end": str(len(claim_bytes))}, "sha256": base64.b64encode(hashlib.sha256(claim_bytes).digest()).decode("ascii")}},
                {"claim": {"id": str(uuid.uuid4()), "tenant": "default", "subjectId": mem_uuid, "predicate": {"id": "memory_text", "version": 1}, "object": {"literal": {"string": compact}}, "evidenceIds": [ev_id], "validTime": {"unknown": {}}, "observedAt": {"unixSeconds": str(now_sec)}}},
                {"label": {"entityId": mem_uuid, "tenant": "default", "kind": "LABEL_KIND_CANONICAL", "label": f"turn:{turn_idx}"}},
                {"vector": {"entityId": mem_uuid, "tenant": "default", "space": {"model": self.embedder.model, "modelVersion": "1", "dimension": self.embedder.dim, "dtype": "VECTOR_DTYPE_F32", "normalization": "VECTOR_NORMALIZATION_L2", "metric": "VECTOR_METRIC_COSINE"}, "values": vec, "replace": True}},
            ]
            if turn_idx > 0:
                prev_uuid = self.memories[-1]["uuid"]
                items.append({"link": {"id": str(uuid.uuid4()), "type": "NEXT_MEMORY", "sourceId": prev_uuid, "targetId": mem_uuid}})

            for ent in entities:
                ekey = ent.lower()
                if ekey not in self.entity_uuids:
                    euuid = str(uuid.uuid5(SJ_NS, f"{self.user_id}:ent:{ekey}"))
                    self.entity_uuids[ekey] = euuid
                    self.uuid_to_ekey[euuid] = ekey
                    items.append({"createEntity": {"id": euuid, "type": "AnchorEntity"}})
                    items.append({"label": {"entityId": euuid, "tenant": "default", "kind": "LABEL_KIND_CANONICAL", "label": ent[:160]}})
                euuid = self.entity_uuids[ekey]
                items.append({"link": {"id": str(uuid.uuid4()), "type": "ABOUT_ENTITY", "sourceId": mem_uuid, "targetId": euuid}})
                if mem_uuid not in self.entity_to_mems[ekey]:
                    self.entity_to_mems[ekey].append(mem_uuid)

            write_req = {
                "contractVersion": 3,
                "namespace": {"tenant": "default", "space": "default"},
                "idempotencyToken": str(uuid.uuid4()),
                "items": items,
            }
            wpath = self.work_dir / f"write_{turn_idx}.json"
            wpath.write_text(json.dumps(write_req), encoding="utf-8")
            try:
                res = subprocess.run(
                    [self.sjctl_bin, "--state", str(self.store_dir), "write", "--file", str(wpath)],
                    capture_output=True, text=True,
                )
                if res.returncode != 0:
                    raise RuntimeError(f"sjctl write failed: {res.stderr or res.stdout}")
            finally:
                if wpath.exists():
                    wpath.unlink()

            rec = {
                "uuid": mem_uuid,
                "turn_idx": turn_idx,
                "display": display,
                "tokens": count_tokens(display),
                "entities": entities,
                "is_anchor": is_anchor,
                "is_outcome": is_outcome,
            }
            self.memories.append(rec)
            self.mem_by_id[mem_uuid] = rec
            self.source_to_mem[src_id] = mem_uuid
            if is_anchor and mem_uuid not in self.anchor_uuids:
                self.anchor_uuids.append(mem_uuid)

            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.stats["adds"] += 1
            self.stats["remember_ms_total"] += dt_ms
            return {"turn_idx": turn_idx, "entities": entities, "ms": round(dt_ms, 2)}

    def _sj_similar(self, addr: str, vec: List[float], max_cands: int) -> List[Tuple[str, float]]:
        vec_str = "vector:" + ",".join(f"{v:.6f}" for v in vec)
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "similar",
                "--model", self.embedder.model,
                "--model-version", "1",
                "--entity-types", "Memory",
                "--max-candidates", str(max_cands),
                "--query", vec_str,
            ],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        out = []
        for it in data.get("items", []):
            vc = (it.get("candidate") or {}).get("vector")
            if vc and vc.get("entityId") in self.mem_by_id:
                out.append((str(vc["entityId"]), float(vc.get("score", 0.0))))
        return out

    def _sj_search(self, addr: str, query: str, max_hits: int) -> List[Tuple[str, float]]:
        q_clean = query.strip().encode("utf-8")[:3500].decode("utf-8", errors="ignore").strip()
        if not q_clean:
            return []
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "search",
                "--text", q_clean,
                "--max-hits", str(max_hits),
                "--max-read-bytes", "33554432",
            ],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        hits_meta = (data.get("search") or {}).get("hits") or []
        best: Dict[str, float] = {}
        for idx, it in enumerate(data.get("items") or []):
            score = float(hits_meta[idx].get("score", 0.0)) if idx < len(hits_meta) else 0.0
            mid: Optional[str] = None
            if "claim" in it and it["claim"].get("subjectId") in self.mem_by_id:
                mid = str(it["claim"]["subjectId"])
            elif "candidate" in it and "passage" in it["candidate"]:
                sid = str((it["candidate"]["passage"].get("source") or {}).get("id") or "")
                mid = self.source_to_mem.get(sid)
            if mid and score > best.get(mid, -1.0):
                best[mid] = score
        return sorted(best.items(), key=lambda kv: -kv[1])

    def _sj_entity_neighbors(self, addr: str, entity_uuid: str) -> List[str]:
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "neighbors",
                "--from", entity_uuid,
                "--relation", "ABOUT_ENTITY",
                "--direction", "incoming",
                "--max-results", "8",
            ],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        out = []
        for it in data.get("items", []):
            link = it.get("link") or (it.get("candidate") or {}).get("link")
            if isinstance(link, dict) and link.get("sourceId") in self.mem_by_id:
                out.append(str(link["sourceId"]))
        return out

    def _sj_memory_entities(self, addr: str, mem_uuid: str) -> List[str]:
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "neighbors",
                "--from", mem_uuid,
                "--relation", "ABOUT_ENTITY",
                "--direction", "outgoing",
                "--max-results", "16",
            ],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        out = []
        for it in data.get("items", []):
            link = it.get("link") or (it.get("candidate") or {}).get("link")
            if isinstance(link, dict) and link.get("targetId") in self.uuid_to_ekey:
                out.append(str(link["targetId"]))
        return out

    def wrap_user_prompt(self, prompt: str) -> str:
        t0 = time.perf_counter()
        with self._lock:
            if not self.memories:
                return f"<memory_context>\nNone\n</memory_context>\nUser: {prompt}"

            addr = self._start_daemon()
            q_vec = self.embedder.embed(prompt[:4000])
            vec_hits = self._sj_similar(addr, q_vec, max_cands=max(12, self.top_k * 2))
            bm_hits = self._sj_search(addr, prompt, max_hits=24)

            # SpaceJar native 2-hop entity-graph resolution:
            # Hop 1: entities explicitly mentioned in the query -> memories mentioning them
            q_low = prompt.lower()
            hop1_entities: set[str] = set()
            hop1_mems: List[str] = []
            for ekey, euuid in self.entity_uuids.items():
                if len(ekey) >= 3 and re.search(r"\b" + re.escape(ekey) + r"\b", q_low):
                    hop1_entities.add(euuid)
                    for mid in self._sj_entity_neighbors(addr, euuid):
                        if mid not in hop1_mems:
                            hop1_mems.append(mid)

            # Hop 2: follow selective (low-degree <= 3) outgoing ABOUT_ENTITY edges from Hop 1 memories
            # to recover transitive references (e.g., Sarah -> Eric -> Jennifer) without city/hub fanout
            hop2_mems: List[str] = []
            hop2_entities_seen: set[str] = set(hop1_entities)
            for mid in hop1_mems[:4]:
                for euuid2 in self._sj_memory_entities(addr, mid):
                    if euuid2 in hop2_entities_seen:
                        continue
                    hop2_entities_seen.add(euuid2)
                    ekey2 = self.uuid_to_ekey.get(euuid2, "")
                    deg = len(self.entity_to_mems.get(ekey2, ()))
                    if deg < 2 or deg > 3:
                        continue
                    for mid2 in self._sj_entity_neighbors(addr, euuid2):
                        if mid2 not in hop1_mems and mid2 not in hop2_mems:
                            hop2_mems.append(mid2)

            if hop1_mems:
                self.stats["entity_graph_hits"] += len(hop1_mems)
            if hop2_mems:
                self.stats["hop2_graph_hits"] += len(hop2_mems)

            # Fuse SpaceJar vector + BM25 + 1-hop/2-hop graph entities + anchor + outcome continuity
            rrf_k = 20.0
            scores: Dict[str, float] = collections.defaultdict(float)
            for rnk, (mid, sim) in enumerate(vec_hits, start=1):
                scores[mid] += 1.25 / (rrf_k + rnk) + max(0.0, sim) * 0.02
            for rnk, (mid, _) in enumerate(bm_hits, start=1):
                scores[mid] += 1.15 / (rrf_k + rnk)
            for mid in hop1_mems:
                scores[mid] += 0.12  # strong deterministic priority for explicitly referenced entities
            for mid in hop2_mems:
                scores[mid] += 0.07  # transitive 2-hop graph continuity
            for mid in self.anchor_uuids:
                scores[mid] += 0.06  # base anchor continuity
            for mid, rec in self.mem_by_id.items():
                if rec.get("is_outcome"):
                    scores[mid] += 0.03  # prefer completed outcomes over intermediate navigation chatter
            # Immediate predecessor (prefer most recent completed outcome if available)
            prev_uuid = self.memories[-1]["uuid"]
            for rec in reversed(self.memories):
                if rec.get("is_outcome"):
                    prev_uuid = rec["uuid"]
                    break
            scores[prev_uuid] += 0.04

            ranked = sorted(scores.keys(), key=lambda m: -scores[m])

            # Select under token budget: always prioritize anchor, 1-hop graph hits, 2-hop graph hits, predecessor, then RRF
            priority_ids: List[str] = []
            for mid in self.anchor_uuids + hop1_mems + hop2_mems[:3] + [prev_uuid] + ranked:
                if mid in self.mem_by_id and mid not in priority_ids:
                    priority_ids.append(mid)

            must_keep = set(self.anchor_uuids) | set(hop1_mems) | set(hop2_mems[:2])
            selected: List[Dict[str, Any]] = []
            used_toks = 0
            for mid in priority_ids:
                rec = self.mem_by_id[mid]
                if len(selected) >= self.top_k and mid not in must_keep:
                    continue
                if selected and used_toks + rec["tokens"] > self.max_context_tokens:
                    continue
                selected.append(rec)
                used_toks += rec["tokens"]

            # Order chronologically so multi-person / multi-step chains read cleanly in sequence
            selected.sort(key=lambda r: r["turn_idx"])

            lines = ["<memory_context>"]
            for rec in selected:
                lines.append(f"<memory>\n[Memory Turn {rec['turn_idx']}]\n{rec['display']}\n</memory>")
            lines.append("</memory_context>")
            mem_ctx = "\n".join(lines)

            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.stats["recalls"] += 1
            self.stats["sj_hybrid_recalls"] += 1
            self.stats["recall_ms_total"] += dt_ms
            self.stats["memory_tokens_list"].append(count_tokens(mem_ctx))
            return f"{mem_ctx}\nUser: {prompt}"


class VerbatimRAGMemory:
    """Verbatim upstream ZexueHe/MemoryArena RAGMemorySystem (`bm25` or cosine `dense_rag`, top_k=3)."""

    def __init__(self, retrieval_method: str, embedder: OllamaEmbedder, max_tokens: int = 2048, top_k: int = 3):
        self.method = retrieval_method
        self.embedder = embedder
        self.max_tokens = max_tokens
        self.top_k = top_k
        self._chunks: List[str] = []
        self._bm25_corpus: List[List[str]] = []
        self._bm25: Optional[BM25Okapi] = None
        self._embs: List[np.ndarray] = []
        self.memory_tokens_list: List[int] = []
        self._lock = threading.Lock()

    def _split(self, chunk: str) -> List[str]:
        toks = TOKENIZER.encode(chunk or "", disallowed_special=())
        if len(toks) <= self.max_tokens:
            return [chunk]
        return [TOKENIZER.decode(toks[i : i + self.max_tokens]) for i in range(0, len(toks), self.max_tokens)]

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        with self._lock:
            pieces = [p for p in self._split(chunk) if p.strip()]
            for p in pieces:
                self._chunks.append(p)
                if self.method == "bm25":
                    self._bm25_corpus.append(WORD_RE.findall(p.lower()))
                else:
                    self._embs.append(np.asarray(self.embedder.embed(p), dtype=np.float32))
            if self.method == "bm25" and self._bm25_corpus:
                self._bm25 = BM25Okapi(self._bm25_corpus)
            return {"pieces": len(pieces)}

    def wrap_user_prompt(self, prompt: str) -> str:
        with self._lock:
            lines = ["<memory_context>"]
            if not self._chunks:
                lines.append("None")
            else:
                if self.method == "bm25":
                    assert self._bm25 is not None
                    scores = self._bm25.get_scores(WORD_RE.findall(prompt.lower()))
                    top_idx = sorted(range(len(scores)), key=lambda i: -scores[i])[: self.top_k]
                    hits = [self._chunks[i] for i in top_idx if scores[i] > 0]
                else:
                    qv = np.asarray(self.embedder.embed(prompt), dtype=np.float32)
                    mat = np.stack(self._embs, axis=0)
                    sims = mat @ qv
                    top_idx = sorted(range(len(sims)), key=lambda i: -float(sims[i]))[: self.top_k]
                    hits = [self._chunks[i] for i in top_idx]
                if hits:
                    for h in hits:
                        lines.append(f"<memory>{h}</memory>")
                else:
                    lines.append("None")
            lines.append("</memory_context>")
            mem_ctx = "\n".join(lines)
            self.memory_tokens_list.append(count_tokens(mem_ctx))
            return f"{mem_ctx}\nUser: {prompt}"

    def close(self) -> Dict[str, Any]:
        toks = self.memory_tokens_list
        return {
            "chunks": len(self._chunks),
            "avg_memory_tokens": round(sum(toks) / len(toks), 2) if toks else 0.0,
            "max_memory_tokens": max(toks) if toks else 0,
        }


class LongContextMemory:
    """Verbatim upstream LongContextMemorySystem."""

    def __init__(self) -> None:
        self._chunks: List[str] = []
        self.memory_tokens_list: List[int] = []
        self._lock = threading.Lock()

    def add_chunk(self, chunk: str) -> Dict[str, Any]:
        with self._lock:
            if chunk and chunk.strip():
                self._chunks.append(chunk)
            return {"chunks": len(self._chunks)}

    def wrap_user_prompt(self, prompt: str) -> str:
        with self._lock:
            lines = ["<memory_context>"]
            if not self._chunks:
                lines.append("None")
            else:
                for c in self._chunks:
                    lines.append(f"<memory>{c}</memory>")
            lines.append("</memory_context>")
            mem_ctx = "\n".join(lines)
            self.memory_tokens_list.append(count_tokens(mem_ctx))
            return f"{mem_ctx}\nUser: {prompt}"

    def close(self) -> Dict[str, Any]:
        with self._lock:
            toks = self.memory_tokens_list
            return {
                "chunks": len(self._chunks),
                "avg_memory_tokens": round(sum(toks) / len(toks), 2) if toks else 0.0,
                "max_memory_tokens": max(toks) if toks else 0,
            }


# ---------- FastAPI Application ----------
app = FastAPI(title="SpaceJar v0.4.3 MemoryArena Server")
STATE: Dict[str, Any] = {"embedder": None, "sjctl": None, "sjd": None, "work_root": None}
SESSIONS: Dict[str, Tuple[str, Any]] = {}
SESSIONS_LOCK = threading.Lock()


class InitReq(BaseModel):
    user_id: str
    memory_system_name: str


class AddReq(BaseModel):
    user_id: str
    chunk: str
    memory_system_name: str


class QueryReq(BaseModel):
    user_id: str
    question: str
    memory_system_name: str


class CloseReq(BaseModel):
    user_id: str
    memory_system_name: str = ""


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "active_sessions": len(SESSIONS)}


@app.post("/memory/initialize")
def initialize(req: InitReq) -> Dict[str, Any]:
    name = req.memory_system_name
    with SESSIONS_LOCK:
        old = SESSIONS.pop(req.user_id, None)
        if old is not None:
            try:
                old[1].close()
            except Exception:
                pass
        if name in {"spacejar", "spacejar_v043"}:
            mem: Any = SpaceJarArenaMemory(
                user_id=req.user_id,
                sjctl_bin=STATE["sjctl"],
                sjd_bin=STATE["sjd"],
                embedder=STATE["embedder"],
                work_root=STATE["work_root"],
            )
        elif name in {"memoryarena_dense_rag", "text-embedding-3-small", "dense_rag"}:
            mem = VerbatimRAGMemory("embedding", STATE["embedder"], max_tokens=2048, top_k=3)
        elif name in {"memoryarena_bm25", "bm25"}:
            mem = VerbatimRAGMemory("bm25", STATE["embedder"], max_tokens=2048, top_k=3)
        elif name in {"memoryarena_long_context", "long_context"}:
            mem = LongContextMemory()
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported memory_system_name: {name}")
        SESSIONS[req.user_id] = (name, mem)
    return {"status": "ok", "user_id": req.user_id, "memory_system_name": name}


@app.post("/memory/add")
def add(req: AddReq) -> Dict[str, Any]:
    with SESSIONS_LOCK:
        entry = SESSIONS.get(req.user_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"User not initialized: {req.user_id}")
    resp = entry[1].add_chunk(req.chunk)
    return {"status": "ok", "user_id": req.user_id, "response": resp}


@app.post("/memory/wrap_user_prompt")
def wrap_user_prompt(req: QueryReq) -> Dict[str, Any]:
    with SESSIONS_LOCK:
        entry = SESSIONS.get(req.user_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"User not initialized: {req.user_id}")
    prompt = entry[1].wrap_user_prompt(req.question)
    return {"status": "ok", "user_id": req.user_id, "prompt": prompt}


@app.post("/memory/close")
def close_session(req: CloseReq) -> Dict[str, Any]:
    with SESSIONS_LOCK:
        entry = SESSIONS.pop(req.user_id, None)
    if entry is None:
        return {"status": "ok", "user_id": req.user_id, "stats": {}}
    return {"status": "ok", "user_id": req.user_id, "stats": entry[1].close()}


@app.get("/memory/all_stats")
def all_stats() -> Dict[str, Any]:
    with SESSIONS_LOCK:
        out = {}
        for uid, (name, mem) in SESSIONS.items():
            if isinstance(mem, SpaceJarArenaMemory):
                toks = mem.stats["memory_tokens_list"]
                out[uid] = {
                    "arm": name,
                    "adds": mem.stats["adds"],
                    "recalls": mem.stats["recalls"],
                    "sj_hybrid_recalls": mem.stats["sj_hybrid_recalls"],
                    "entity_graph_hits": mem.stats["entity_graph_hits"],
                    "hop2_graph_hits": mem.stats["hop2_graph_hits"],
                    "mean_recall_ms": round(mem.stats["recall_ms_total"] / max(1, mem.stats["recalls"]), 2),
                    "avg_memory_tokens": round(sum(toks) / len(toks), 2) if toks else 0.0,
                    "max_memory_tokens": max(toks) if toks else 0,
                }
            else:
                toks = getattr(mem, "memory_tokens_list", [])
                out[uid] = {
                    "arm": name,
                    "avg_memory_tokens": round(sum(toks) / len(toks), 2) if toks else 0.0,
                    "max_memory_tokens": max(toks) if toks else 0,
                }
        return out


def _cleanup_all() -> None:
    with SESSIONS_LOCK:
        for _, (_, mem) in list(SESSIONS.items()):
            try:
                mem.close()
            except Exception:
                pass
        SESSIONS.clear()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sjctl", default="sjctl")
    ap.add_argument("--sjd", default="sjd")
    ap.add_argument("--embed-url", default="http://127.0.0.1:11434/api/embed")
    ap.add_argument("--embed-model", default="qwen3-embedding:0.6b")
    ap.add_argument("--work-root", default="./tmp_sj_stores")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18422)
    args = ap.parse_args()

    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    STATE["sjctl"] = args.sjctl
    STATE["sjd"] = args.sjd
    STATE["embedder"] = OllamaEmbedder(url=args.embed_url, model=args.embed_model)
    STATE["work_root"] = work_root
    atexit.register(_cleanup_all)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

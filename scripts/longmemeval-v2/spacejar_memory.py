#!/usr/bin/env python3
"""SpaceJar Memory Backend for LongMemEval-V2 (`memory_type = "spacejar"`).

Backed by shipped SpaceJar (`v0.4.3` `sjd-gpu` + `sjctl`, Format-3 native store):
  - Stores every trajectory in chunked atomic SpaceJar Format-3 transactions containing:
      * Trajectory, Page (normalized URL), State, and distilled Note entities
      * Structural graph links: IN_TRAJECTORY, NEXT_STATE, AT_URL, ABOUT_TRAJECTORY
      * Content-addressed SHA-256 verbatim Sources + Evidence + BM25 search_text claims
      * L2-normalized dense EntityVectors (`qwen3-embedding:4b`, 2560-dim)
  - Retrieval executes natively on a warm `sjd-gpu` daemon:
      * Parallel SpaceJar `query similar` (State, Note, Trajectory) + `query search` (BM25)
      * Parallel SpaceJar `query neighbors` graph expansion (`NEXT_STATE` +/-1 & `AT_URL`)
      * Visual-query OCR/caption enrichment when `query_image` is supplied
      * Lossless structural AXTree compaction + state-transition UI diff highlighting
      * Granular, priority-ordered interleaved text + screenshot `MemoryContextItem` chunks
  - Supports multiple latency operating points over ONE shared persisted SpaceJar store:
      * `mode = "fast"`     (< 1.0s, zero text-query LLM): pure SpaceJar hybrid + graph
      * `mode = "verified"` (~3-10s): same SpaceJar retrieval pool plus one grounded
        presupposition-audit & evidence-synthesis pass verified against SpaceJar evidence.

Privacy guarantee:
  - Uses ONLY `query`, optional `query_image`, and opaque `query_invocation_id`.
  - Never reads question IDs, question types, or gold answers; zero per-type branching.
"""
from __future__ import annotations

import ast
import atexit
import base64
import collections
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from .memory import Memory, MemoryConfig, MemoryContextItem, register_memory, require


SJ_NAMESPACE_UUID = uuid.UUID("7f3b5c1e-8e2a-4c31-9a14-2b7e91d04f55")
ACTION_BID_RE = re.compile(
    r"\b(?:click|fill|select_option|hover|focus|dblclick|press|clear)\(\s*['\"]([^'\"]+)['\"]"
)
AX_BID_RE = re.compile(r"^(\s*)\[([^\]]+)\]\s*(.*)$")
ROOT_TITLE_RE = re.compile(r"RootWebArea\s+['\"]([^'\"]+)['\"]")
QUOTED_PHRASE_RE = re.compile(r"['\"`]([^'\"`]{2,80})['\"`]")
TITLE_PHRASE_RE = re.compile(r"\b([A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+){1,3})\b")
VS_SPLIT_RE = re.compile(r"\b(?:vs\.?|versus|compared\s+(?:to|with))\b", re.IGNORECASE)
MULTI_SURFACE_RE = re.compile(
    r"\b(?:across|among|between|comparing|compare)\s+(?:the\s+)?([^?.:]{4,140}?)(?:\s+(?:pages?|forms?|tabs?|tables?|views?|screens?|sections?|lists?|items?|menus?))?(?:[,?.:]|\b(?:which|what|how|are|is|do|does|have|has)\b)",
    re.IGNORECASE,
)
BOILERPLATE_RE = re.compile(
    r"(?:Mark your final answer.*?\\boxed\{\}\.?|"
    r"Your final answer should be.*?\\boxed\{\}\.?|"
    r"Put your final answer.*?\\boxed\{\}\.?|"
    r"Wrap your final answer.*?\\boxed\{\}\.?)",
    re.IGNORECASE | re.DOTALL,
)
PUA_GLYPH_RE = re.compile(r"[\ue000-\uf8ff]+")
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-./$%]*")
STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "what", "which",
    "when", "where", "there", "their", "about", "would", "could", "should", "into",
    "your", "our", "are", "was", "were", "been", "being", "does", "did", "can",
    "will", "not", "but", "only", "also", "then", "than", "more", "most", "some",
    "any", "all", "one", "two", "using", "working", "based", "portal", "website",
    "custom", "customized", "page", "mark", "final", "answer", "boxed", "true",
    "false", "following", "given", "question", "please", "want", "need", "like",
    "appear", "appears", "shown", "shows", "displayed", "display", "listed", "exact",
    "exactly", "explain", "describe", "tell", "find", "check", "look", "see", "get",
    "how", "why", "who", "you", "they", "them", "its", "has", "had", "may", "might",
    "under", "over", "after", "before", "during", "within", "between", "through",
    "options", "option", "items", "item", "button", "click", "clicking", "select",
})
GENERIC_TITLE_PHRASES = frozenset({
    "ServiceNow", "Service Now", "Magento", "One Stop Shop", "Final Answer",
    "Multiple Choice", "Select One", "Choose One", "True False",
})
EMPTY_ROLES = frozenset({
    "generic", "Section", "LayoutTable", "LayoutTableRow", "LayoutTableCell",
    "listitem", "list", "row", "rowgroup", "cell", "gridcell", "group",
    "presentation", "none", "paragraph", "InlineTextBox", "LineBreak",
})
IMPORTANT_ATTRS = (
    "expanded=", "checked=", "selected=", "disabled", "readonly", "required",
    "value=", "pressed=", "invalid=", "haspopup=", "multiselectable",
)
INTERACTIVE_PREFIXES = (
    "heading ", "button ", "link ", "tab ", "combobox ", "listbox ", "option ",
    "checkbox ", "radio ", "textbox ", "menuitem ", "alert", "dialog", "status",
    "columnheader ", "rowheader ", "banner", "navigation",
)

SPACEJAR_SCHEMA = {
    "entityTypes": {"names": ["Trajectory", "State", "Page", "Note"]},
    "relationTypes": [
        {"name": "IN_TRAJECTORY", "source": "State", "target": "Trajectory"},
        {"name": "NEXT_STATE", "source": "State", "target": "State"},
        {"name": "AT_URL", "source": "State", "target": "Page"},
        {"name": "ABOUT_TRAJECTORY", "source": "Note", "target": "Trajectory"},
    ],
    "predicates": [
        {
            "predicate": {"id": "search_text", "version": 1},
            "subjectTypes": ["Trajectory", "State", "Page", "Note"],
            "literals": {"types": ["LITERAL_TYPE_STRING"]},
            "cardinality": "CARDINALITY_MULTI",
        }
    ],
}

DISTILL_SYSTEM_PROMPT = """You extract concise, strictly grounded environment memory notes from one past web/enterprise agent trajectory.

Return ONLY one valid JSON object with exactly these 3 keys:
{
  "procedure": "Exact workflow steps, module/navigation paths, URLs, and concrete UI controls used in this trajectory (include outcome: success or failure).",
  "gotcha": "Any failure modes, error messages, blockers, unexpected UI quirks, missing controls, permission limits, or environment-specific traps observed (or empty string if none).",
  "surfaces": "Concise inventory of pages/forms/dialogs visited and their exact literal labels, dropdown options, form fields, buttons, tabs, counts, prices, or values observed."
}

Rules:
- Ground EVERY word strictly in the provided trajectory trace. Never invent unseen UI labels, buttons, fields, or options.
- Preserve exact literal UI names, module names, filter labels, field names, numbers, and error strings.
- Keep each value under 1400 characters. Return raw JSON only (no markdown fences).
"""

IMAGE_QUERY_PROMPT = """Extract concise, literal search keywords from this UI screenshot to retrieve matching past trajectories.
List ONLY what is visibly shown:
1. Page/window title, breadcrumb, or visible URL/domain
2. Prominent headings, form/table names, active tab, or dialog title
3. Any highlighted/annotated button, field, dropdown, menu item, or error banner
Keep it under 70 words, plain literal UI strings only. No speculation."""

PLANNER_SYSTEM_PROMPT = """You plan targeted search queries for a UI trajectory memory store (SpaceJar).

Given a user question (and optional screenshot description), return ONLY one valid JSON object:
{
  "surfaces": ["exact page, form, tab, table, dialog, or item names to retrieve (up to 6)"],
  "keywords": ["salient UI labels, field names, error terms, or action terms (up to 10)"],
  "need_notes": true
}

Rules:
- If the question compares multiple forms/pages/items (e.g., "A vs B vs C", "A/B/C/D/E", "across X, Y, and Z"), list EVERY SINGLE surface separately in "surfaces" (up to 6).
- If the question asks about a form/record, include "form" or "create" in the surface query (e.g., "problem form").
- Keep each surface concise (2-6 literal words suitable for BM25 + semantic search).
- Ground strictly in the question text; never invent unrelated entities.
- Return raw JSON only (no markdown fences).
"""

VERIFIER_SYSTEM_PROMPT = """You are a strict, evidence-grounded memory analyst for an interactive web/enterprise agent environment.

You are given:
- A user question (and optional screenshot).
- Retrieved verbatim evidence from SpaceJar (compacted AXTree state slices, state-transition UI diffs, trajectory action sequences, and distilled procedure/gotcha notes).

Produce a concise, strictly grounded `## Verified Evidence Synthesis` note for the downstream QA model:
1. **Surface-by-Surface Evidence Audit:** For EVERY page, form, dialog, tab, table, or item asked about in the question:
   - Identify the exact retrieved slice `[traj <id>, state <idx>]` and whether its AXTree / Controls inventory is marked `COMPLETE`.
   - Extract the exact verbatim labels, counts, fields, checkboxes, dropdown options, buttons, prices, ordered module/step names, or error/gotcha details directly observed on that surface.
   - If the question compares multiple surfaces (e.g. 2 to 5 forms/pages), present a compact bullet or table row per surface so NOTHING is missed or double-counted.
2. **Strict Presupposition & Premise Check:**
   - Check whether EVERY specifically named button, checkbox, field, dropdown option, banner, item, or workflow step presupposed by the question literally appears in the retrieved evidence.
   - Do NOT substitute a different-but-similar entity if the asked-for element is genuinely absent on a shown `COMPLETE` page/form/dialog.
   - If all target page(s)/form(s) ARE shown with `COMPLETE` (or `Controls inventory: COMPLETE`) coverage and the presupposed element/option/behavior does NOT exist on any of them, explicitly state the EXACT premise flaw (e.g., `"Premise flaw: None of the retrieved forms contains ..."` and cite what actually appears instead).
   - Never collapse to `"UNKNOWN"` when the evidence actually shows the target page(s) and reveals a false premise.
3. **Strict Honesty:** Only state `"Insufficient retrieved evidence for <surface>"` if that surface truly does not appear anywhere in the retrieved slices or notes.
4. Keep the synthesis crisp (< 450 words), factual, and literal. Never invent standard domain defaults (only report what is literally in the retrieved SpaceJar evidence). Do not wrap anything in \\boxed{}.
"""


def _det_uuid(kind: str, key: str) -> str:
    return str(uuid.uuid5(SJ_NAMESPACE_UUID, f"{kind}:{key}"))


def _normalize_url(url: str | None) -> str:
    if not url:
        return "unknown"
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        path = re.sub(r"/\d+(?=/|$)", "/{id}", parsed.path or "/")
        path = re.sub(r"[0-9a-f]{32}", "{sysid}", path, flags=re.IGNORECASE)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        keep_keys = [k for k in ("id", "table", "sysparm_view", "uri", "q") if k in qs]
        qpart = ""
        if keep_keys:
            parts = []
            for k in sorted(keep_keys):
                v = qs[k][0][:60]
                if k == "uri":
                    v = re.sub(r"[0-9a-f]{32}", "{sysid}", v, flags=re.IGNORECASE)
                parts.append(f"{k}={v}")
            qpart = "?" + "&".join(parts)
        host = parsed.netloc.lower()
        return f"{host}{path}{qpart}"[:220]
    except Exception:
        return url[:220]


def _root_title(axtree: str) -> str:
    if not axtree:
        return ""
    first_line = axtree.splitlines()[0] if axtree else ""
    m = ROOT_TITLE_RE.search(first_line)
    return m.group(1).strip()[:180] if m else first_line[:180].strip()


def _extract_bid_map(axtree: str) -> dict[str, str]:
    bid_map: dict[str, str] = {}
    if not axtree:
        return bid_map
    for line in axtree.splitlines():
        m = AX_BID_RE.match(line)
        if not m:
            continue
        bid, rest = m.group(2), PUA_GLYPH_RE.sub("", m.group(3)).strip()
        if bid not in bid_map and rest:
            bid_map[bid] = rest[:110]
    return bid_map


def _annotate_action(action: str | None, prev_bid_map: dict[str, str]) -> str:
    if not action or not action.strip():
        return "<none>"
    act = action.strip()
    m = ACTION_BID_RE.search(act)
    if m:
        bid = m.group(1)
        target = prev_bid_map.get(bid)
        if target:
            return f"{act} -> {target}"
    return act


def _compact_axtree(axtree: str) -> str:
    """Lossless structural AXTree compaction preserving all UI labels, states, and counts."""
    if not axtree:
        return ""
    out: list[str] = []
    prev_parent_text = ""
    prev_indent = -1

    for raw_line in axtree.splitlines():
        cleaned = PUA_GLYPH_RE.sub("", raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip("\t "))
        stripped = cleaned.strip()

        if stripped.startswith("StaticText "):
            st_val = stripped[len("StaticText "):].strip().strip("'\"")
            if not st_val:
                continue
            if indent > prev_indent and st_val in prev_parent_text:
                continue
            norm_line = f"{' ' * min(indent, 16)}{st_val}"
        else:
            m = AX_BID_RE.match(cleaned)
            body = m.group(3).strip() if m else stripped
            role = body.split(" ", 1)[0]
            has_attr = any(attr in body for attr in IMPORTANT_ATTRS)
            empty_label = body == role or body.startswith(f"{role} ''") or body.startswith(f'{role} ""')
            if role in EMPTY_ROLES and empty_label and not has_attr:
                continue
            body = body.replace(", clickable, visible", ", clickable").replace(", visible", "")
            body = re.sub(r"\s{2,}", " ", body).strip()
            if not body:
                continue
            prev_parent_text = body
            prev_indent = indent
            norm_line = f"{' ' * min(indent, 16)}{body}"

        out.append(norm_line)

    collapsed: list[str] = []
    i = 0
    n = len(out)
    while i < n:
        j = i + 1
        while j < n and out[j] == out[i]:
            j += 1
        cnt = j - i
        if cnt > 1:
            collapsed.append(f"{out[i]} [x{cnt}]")
        else:
            collapsed.append(out[i])
        i = j
    return "\n".join(collapsed)


def _compute_added_ui_lines(prev_compacted: str, cur_compacted: str, max_lines: int = 35) -> list[str]:
    """Compute exact newly-appeared UI lines after a transition (lossless dynamic diff)."""
    if not cur_compacted or not prev_compacted:
        return []
    prev_set = {ln.strip() for ln in prev_compacted.splitlines() if ln.strip()}
    added: list[str] = []
    seen: set[str] = set()
    for ln in cur_compacted.splitlines():
        s = ln.strip()
        if not s or s in prev_set or s in seen:
            continue
        seen.add(s)
        added.append(s[:160])
        if len(added) >= max_lines:
            break
    return added


def _extract_interactive_landmarks(compacted: str, max_lines: int = 20) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for ln in compacted.splitlines():
        s = ln.strip()
        if not s or s in seen:
            continue
        low = s.lower()
        if low.startswith(INTERACTIVE_PREFIXES) or "error" in low or "invalid" in low or "warning" in low:
            seen.add(s)
            out.append(s[:140])
            if len(out) >= max_lines:
                break
    return out


def _window_axtree_for_query(
    compacted: str,
    keywords: list[str],
    phrases: list[str],
    max_chars: int,
) -> tuple[str, bool]:
    """Return (rendered_axtree, is_complete). Never truncates when compacted <= max_chars."""
    if len(compacted) <= max_chars:
        return compacted, True
    lines = compacted.splitlines()
    n = len(lines)
    keep = [False] * n
    for i in range(min(24, n)):
        keep[i] = True
    low_phrases = [p.lower() for p in phrases if len(p) >= 2]
    low_kws = [k.lower() for k in keywords if len(k) >= 3]
    hit_indices: list[int] = []
    for i, ln in enumerate(lines):
        low = ln.lower()
        if any(p in low for p in low_phrases) or any(k in low for k in low_kws):
            hit_indices.append(i)
    radius = 6 if len(hit_indices) <= 30 else 3
    for idx in hit_indices[:65]:
        for j in range(max(0, idx - radius), min(n, idx + radius + 1)):
            keep[j] = True
    for i, ln in enumerate(lines):
        if not keep[i]:
            low = ln.strip().lower()
            if low.startswith(INTERACTIVE_PREFIXES) or "checked=" in low or "selected=" in low or "required" in low:
                keep[i] = True

    rendered: list[str] = []
    used = 0
    in_gap = False
    truncated = False
    for i, ln in enumerate(lines):
        if keep[i]:
            if in_gap:
                gap_marker = "  ... [omitted non-matching lines] ..."
                rendered.append(gap_marker)
                used += len(gap_marker) + 1
                in_gap = False
            if used + len(ln) + 1 > max_chars:
                rendered.append("  ... [truncated at budget] ...")
                truncated = True
                break
            rendered.append(ln)
            used += len(ln) + 1
        else:
            in_gap = True
    return "\n".join(rendered), (not truncated and all(keep))


def _extract_complete_control_inventory(compacted: str, max_chars: int = 4500) -> tuple[str, bool]:
    """Extract every interactive UI control (checkbox, textbox, button, option, tab, header) verbatim."""
    controls: list[str] = []
    seen: set[str] = set()
    for ln in compacted.splitlines():
        s = ln.strip()
        if not s or s in seen:
            continue
        low = s.lower()
        if (
            low.startswith(INTERACTIVE_PREFIXES)
            or "checked=" in low
            or "selected=" in low
            or "placeholder=" in low
            or "required" in low
        ):
            seen.add(s)
            controls.append(s[:140])
    if not controls:
        return "", True
    out: list[str] = []
    used = 0
    for c in controls:
        if used + len(c) + 3 > max_chars:
            return "\n".join(out), False
        out.append(f"  - {c}")
        used += len(c) + 5
    return "\n".join(out), True


def _clean_query(query: str) -> str:
    cleaned = BOILERPLATE_RE.sub("", query or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or (query or "").strip()


def _extract_query_facets(cleaned_query: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """Extract (quoted_phrases, title_phrases, salient_keywords, comparison_subqueries)."""
    phrases: list[str] = []
    seen_p: set[str] = set()
    for m in QUOTED_PHRASE_RE.finditer(cleaned_query):
        p = m.group(1).strip()
        if p and p.lower() not in seen_p and p.lower() not in {"unknown", "none"}:
            seen_p.add(p.lower())
            phrases.append(p)

    title_phrases: list[str] = []
    seen_t: set[str] = set()
    for m in TITLE_PHRASE_RE.finditer(cleaned_query):
        tp = m.group(1).strip()
        if tp in GENERIC_TITLE_PHRASES or tp.lower() in seen_p or tp.lower() in seen_t:
            continue
        # Skip leading sentence starters like "When You" or "What Are"
        words = tp.split()
        if words[0].lower() in STOPWORDS:
            continue
        seen_t.add(tp.lower())
        title_phrases.append(tp)

    keywords: list[str] = []
    seen_k: set[str] = set()
    for m in WORD_RE.finditer(cleaned_query):
        w = m.group(0)
        wl = w.lower()
        if len(wl) >= 3 and wl not in STOPWORDS and wl not in seen_k:
            seen_k.add(wl)
            keywords.append(w)

    subqueries: list[str] = []
    seen_sq: set[str] = set()

    def _add_sq(s: str) -> None:
        s_clean = re.sub(r"\s+", " ", s).strip(" ,.;:()")
        if len(s_clean) >= 3 and s_clean.lower() not in seen_sq:
            seen_sq.add(s_clean.lower())
            subqueries.append(s_clean)

    # 1. Explicit "A vs B [vs C]" multi-surface comparisons
    if VS_SPLIT_RE.search(cleaned_query):
        parts = [p.strip() for p in VS_SPLIT_RE.split(cleaned_query) if p.strip()]
        for pi, part in enumerate(parts[:4]):
            words = [w for w in WORD_RE.findall(part) if w.lower() not in STOPWORDS]
            if pi == 0:
                words = words[-6:]
            elif pi == len(parts) - 1:
                words = words[:6]
            else:
                words = words[:6]
            if words:
                _add_sq(" ".join(words))

    # 2. "across/among/between A, B, and C" multi-surface enumerations
    for m in MULTI_SURFACE_RE.finditer(cleaned_query):
        span = m.group(1)
        chunks = [c.strip() for c in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", span) if c.strip()]
        if len(chunks) >= 2:
            for ch in chunks[:4]:
                c_words = [w for w in WORD_RE.findall(ch) if w.lower() not in STOPWORDS][:5]
                if c_words:
                    _add_sq(" ".join(c_words))

    # 3. Quoted / Title-Case UI surface literals
    salient_phrases = phrases[:5] + title_phrases[:4]
    if salient_phrases:
        _add_sq(" ".join(salient_phrases[:6]))
    return phrases, title_phrases[:6], keywords[:26], subqueries[:4]


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [float(v / norm) for v in vec]


def _to_data_url(image_path: str) -> str:
    p = Path(image_path)
    mime, _ = mimetypes.guess_type(str(p))
    encoded = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime or 'image/png'};base64,{encoded}"


@register_memory
class SpaceJarMemory(Memory):
    """Unified SpaceJar v0.4.3 Format-3 trajectory graph + hybrid BM25/vector memory."""

    memory_type = "spacejar"

    @classmethod
    def _ingest_signature(cls, config: MemoryConfig) -> dict[str, Any]:
        params = dict(config.get("memory_params", {}))
        return {
            "embed_model": params.get("embed_model", "qwen3-embedding:4b"),
            "embed_dim": int(params.get("embed_dim", 2560)),
            "distill_model": params.get("distill_model", "qwen3.5:9b"),
            "enable_distill": bool(params.get("enable_distill", True)),
            "max_source_chars": int(params.get("max_source_chars", 28000)),
        }

    @classmethod
    def reconcile_loaded_memory_config(
        cls,
        saved_config: MemoryConfig,
        requested_config: MemoryConfig | None,
    ) -> MemoryConfig:
        require(
            saved_config["memory_type"] == cls.memory_type,
            f"Saved memory type mismatch: {saved_config['memory_type']} vs {cls.memory_type}",
        )
        if requested_config is None:
            return deepcopy(saved_config)
        require(
            requested_config["memory_type"] == cls.memory_type,
            f"Requested memory type mismatch: {requested_config['memory_type']} vs {cls.memory_type}",
        )
        require(
            cls._ingest_signature(saved_config) == cls._ingest_signature(requested_config),
            "Ingest-affecting SpaceJar parameters must match saved store",
        )
        merged = deepcopy(saved_config)
        merged["memory_params"].update(requested_config.get("memory_params", {}))
        return merged

    def __init__(self, memory_params: dict[str, object]) -> None:
        super().__init__(memory_params)
        p = dict(memory_params)
        self.sjctl_bin = str(p.get("sjctl_bin") or shutil.which("sjctl") or "sjctl")
        self.sjd_bin = str(p.get("sjd_bin") or shutil.which("sjd-gpu") or shutil.which("sjd") or "sjd-gpu")
        self.embed_url = str(p.get("embed_url", "http://127.0.0.1:11434/api/embed"))
        self.embed_model = str(p.get("embed_model", "qwen3-embedding:4b"))
        self.embed_dim = int(p.get("embed_dim", 2560))
        self.embed_instruction = str(
            p.get(
                "embed_instruction",
                "Instruct: Given a question about past agent trajectories, retrieve relevant memory entries that help answer it.\nQuery: ",
            )
        )
        self.ollama_chat_url = str(p.get("ollama_chat_url", "http://127.0.0.1:11434/api/chat"))
        self.distill_model = str(p.get("distill_model", "qwen3.5:9b"))
        self.enable_distill = bool(p.get("enable_distill", True))
        self.max_source_chars = int(p.get("max_source_chars", 28000))
        self.max_states_per_tx = int(p.get("max_states_per_tx", 20))
        self.data_root = str(p.get("data_root", ""))
        self.read_cache_vector_mib = int(p.get("read_cache_vector_mib", 1024))

        # Query-time operating point parameters (safe to override on --load-memory-dir)
        self.mode = str(p.get("mode", "fast"))
        self.top_k_states = int(p.get("top_k_states", 7 if self.mode == "fast" else 9))
        self.top_k_notes = int(p.get("top_k_notes", 5 if self.mode == "fast" else 7))
        self.top_k_trajs = int(p.get("top_k_trajs", 3 if self.mode == "fast" else 4))
        self.max_per_traj = int(p.get("max_per_traj", 3))
        self.max_per_page = int(p.get("max_per_page", 2))
        self.max_screenshots = int(p.get("max_screenshots", 2))
        self.max_context_chars = int(p.get("max_context_chars", 72000))
        self.max_state_render_chars = int(p.get("max_state_render_chars", 9000))
        self.enable_query_image_caption = bool(p.get("enable_query_image_caption", True))
        self.use_graph_neighbors = bool(p.get("use_graph_neighbors", True))
        self.verifier_model = str(p.get("verifier_model", "qwen/qwen3.5-flash-02-23"))
        self.verifier_base_url = str(p.get("verifier_base_url", "https://openrouter.ai/api/v1"))
        self.verifier_api_key_env = str(p.get("verifier_api_key_env", "OPENROUTER_API_KEY"))
        self.verifier_max_tokens = int(p.get("verifier_max_tokens", 1400))
        self.verifier_reasoning_effort = p.get("verifier_reasoning_effort", "none")
        self.enable_planner = bool(p.get("enable_planner", self.mode == "verified"))
        self.planner_model = str(p.get("planner_model", self.verifier_model))

        # Workspace & store directory (lazily created so load_memory leaves zero temp leaks)
        ws = p.get("workspace_dir")
        self._owned_tmp: Path | None = None
        if ws:
            self.work_dir = Path(str(ws))
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self.store_dir = self.work_dir / "sj_store"
        else:
            self.work_dir = Path()
            self.store_dir = Path()
        self._store_initialized = False

        # In-memory lookup maps persisted alongside sj_store for low-latency slice rendering
        self.trajectories: dict[str, dict[str, Any]] = {}
        self.states: dict[str, dict[str, Any]] = {}
        self.notes: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, list[str]] = collections.defaultdict(list)
        self.source_to_entity: dict[str, str] = {}
        self.entity_kind: dict[str, str] = {}
        self.created_pages: set[str] = set()

        # Warm sjd-gpu daemon & Ollama embed serialization
        self._daemon_lock = threading.Lock()
        self._embed_lock = threading.Lock()
        self._daemon_proc: subprocess.Popen[str] | None = None
        self._daemon_addr: str | None = None
        atexit.register(self._cleanup)

    def _ensure_work_dir(self) -> None:
        if not str(self.work_dir) or str(self.work_dir) == ".":
            self._owned_tmp = Path(tempfile.mkdtemp(prefix="sj_lmev2_"))
            self.work_dir = self._owned_tmp
            self.store_dir = self.work_dir / "sj_store"

    def _cleanup(self) -> None:
        self._stop_daemon()
        if self._owned_tmp is not None and self._owned_tmp.exists():
            shutil.rmtree(self._owned_tmp, ignore_errors=True)
            self._owned_tmp = None

    def _ensure_store_initialized(self) -> None:
        if self._store_initialized or (str(self.store_dir) not in ("", ".") and (self.store_dir / "REGISTRY").exists()):
            self._store_initialized = True
            return
        self._ensure_work_dir()
        schema_path = self.work_dir / "sj_schema.json"
        schema_path.write_text(json.dumps(SPACEJAR_SCHEMA, indent=2), encoding="utf-8")
        res = subprocess.run(
            [self.sjctl_bin, "--state", str(self.store_dir), "init", "--schema", str(schema_path), "--if-absent", "true"],
            capture_output=True,
            text=True,
        )
        require(res.returncode == 0, f"sjctl init failed: {res.stderr or res.stdout}")
        self._store_initialized = True

    def _start_daemon(self) -> str:
        with self._daemon_lock:
            if self._daemon_proc is not None and self._daemon_proc.poll() is None and self._daemon_addr:
                return self._daemon_addr
            self._ensure_store_initialized()
            cmd = [
                self.sjd_bin,
                "--state", str(self.store_dir),
                "--listen", "127.0.0.1:0",
                "--read-cache-vector-mib", str(self.read_cache_vector_mib),
                "--insecure-dev-local",
            ]
            stderr_path = (self.work_dir if str(self.work_dir) not in ("", ".") else Path(tempfile.gettempdir())) / f"sjd_{os.getpid()}_{uuid.uuid4().hex[:6]}.stderr.log"
            stderr_fh = open(stderr_path, "wb")
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr_fh, text=True)
            finally:
                stderr_fh.close()
            assert proc.stdout is not None
            ready_line = proc.stdout.readline()
            if not ready_line:
                err = stderr_path.read_text(encoding="utf-8", errors="ignore") if stderr_path.exists() else ""
                proc.terminate()
                raise RuntimeError(f"sjd-gpu failed to start: {err}")
            ready = json.loads(ready_line)
            # Drain stdout in a tiny daemon thread so sjd-gpu can NEVER block on a full pipe buffer
            def _drain(stream: Any) -> None:
                try:
                    for _ in stream:
                        pass
                except Exception:
                    pass
            threading.Thread(target=_drain, args=(proc.stdout,), daemon=True).start()
            self._daemon_stderr_path = stderr_path
            self._daemon_proc = proc
            self._daemon_addr = str(ready["listening"])
            return self._daemon_addr

    def _stop_daemon(self) -> None:
        with self._daemon_lock:
            proc = self._daemon_proc
            stderr_path = getattr(self, "_daemon_stderr_path", None)
            self._daemon_proc = None
            self._daemon_addr = None
            self._daemon_stderr_path = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if isinstance(stderr_path, Path) and stderr_path.exists():
            try:
                stderr_path.unlink()
            except Exception:
                pass

    def _embed_batch(self, texts: list[str], keep_alive: str | int = "30m") -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        batch_size = 16
        with self._embed_lock:
            for i in range(0, len(texts), batch_size):
                chunk = [t[:12000] if t.strip() else "empty" for t in texts[i : i + batch_size]]
                payload = {"model": self.embed_model, "input": chunk, "keep_alive": keep_alive}
                req = urllib.request.Request(
                    self.embed_url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                embs = data.get("embeddings")
                require(isinstance(embs, list) and len(embs) == len(chunk), f"Bad embedding response from {self.embed_url}")
                for vec in embs:
                    out.append(_l2_normalize([float(x) for x in vec]))
        return out

    def _caption_query_image(self, image_path: str) -> str:
        """Extract literal UI labels/titles from an input query screenshot via local Ollama."""
        if not self.enable_query_image_caption or not image_path or not Path(image_path).is_file():
            return ""
        try:
            import io
            from PIL import Image

            with Image.open(image_path) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((768, 768))
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=82)
                img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            payload = {
                "model": self.distill_model,
                "messages": [
                    {"role": "user", "content": IMAGE_QUERY_PROMPT, "images": [img_b64]},
                ],
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"temperature": 0.0, "num_ctx": 4096, "num_predict": 100},
            }
            req = urllib.request.Request(
                self.ollama_chat_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                txt = json.loads(resp.read().decode("utf-8"))["message"]["content"].strip()
            return re.sub(r"\s+", " ", txt)[:400]
        except Exception:
            return ""

    def _distill_trajectory_notes(
        self,
        tid: str,
        goal: str,
        outcome: str,
        action_lines: list[str],
        state_summaries: list[str],
    ) -> dict[str, str]:
        if not self.enable_distill:
            return {
                "procedure": f"Trajectory {tid} (outcome={outcome}). Goal: {goal[:400]}. Steps: " + " ; ".join(action_lines[:20]),
                "gotcha": f"Trajectory {tid} failed. Final steps: " + " ; ".join(action_lines[-8:]) if outcome != "success" else "",
                "surfaces": "\n".join(state_summaries[:12])[:1400],
            }
        user_content = (
            f"Trajectory ID: {tid}\n"
            f"Outcome: {outcome}\n"
            f"Goal: {goal[:1200]}\n\n"
            f"Annotated Action Sequence ({len(action_lines)} steps):\n"
            + "\n".join(action_lines[:60])
            + "\n\nKey State Observations (URL, Title, Thoughts, Landmarks, Added UI):\n"
            + "\n---\n".join(state_summaries[:32])
        )[:24000]
        payload = {
            "model": self.distill_model,
            "messages": [
                {"role": "system", "content": DISTILL_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "stream": False,
            "think": False,
            "format": "json",
            "keep_alive": "60m",
            "options": {"temperature": 0.0, "num_ctx": 16384, "num_predict": 1200},
        }
        try:
            req = urllib.request.Request(
                self.ollama_chat_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = json.loads(resp.read().decode("utf-8"))["message"]["content"].strip()
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            parsed = json.loads(m.group(0) if m else raw)
            return {
                "procedure": str(parsed.get("procedure") or "").strip()[:1600],
                "gotcha": str(parsed.get("gotcha") or "").strip()[:1600],
                "surfaces": str(parsed.get("surfaces") or "").strip()[:1600],
            }
        except Exception:
            return {
                "procedure": f"Trajectory {tid} (outcome={outcome}). Goal: {goal[:400]}. Steps: " + " ; ".join(action_lines[:20]),
                "gotcha": f"Trajectory {tid} failed. Final steps: " + " ; ".join(action_lines[-8:]) if outcome != "success" else "",
                "surfaces": "\n".join(state_summaries[:10])[:1400],
            }

    def _add_grounded_record_items(
        self,
        items: list[dict[str, Any]],
        *,
        entity_id: str,
        label: str,
        claim_text: str,
        full_source_text: str,
        vector: list[float] | None,
        observed_unix: int,
    ) -> str:
        """Append SpaceJar source + SHA-256 evidence + search_text claim + label + vector."""
        claim_clean = (claim_text or label).strip()[:4000]
        full_clean = (full_source_text or claim_clean).strip()[: self.max_source_chars]
        if not full_clean.startswith(claim_clean):
            full_clean = (claim_clean + "\n" + full_clean)[: self.max_source_chars]
        full_bytes = full_clean.encode("utf-8")
        claim_bytes = claim_clean.encode("utf-8")
        if len(claim_bytes) > len(full_bytes):
            claim_bytes = full_bytes
            claim_clean = claim_bytes.decode("utf-8", errors="ignore")
            claim_bytes = claim_clean.encode("utf-8")

        src_id = str(uuid.uuid4())
        ev_id = str(uuid.uuid4())
        full_sha = base64.b64encode(hashlib.sha256(full_bytes).digest()).decode("ascii")
        claim_sha = base64.b64encode(hashlib.sha256(claim_bytes).digest()).decode("ascii")

        items.append({"source": {"id": src_id, "tenant": "default", "sha256": full_sha}})
        items.append({"content": {"sourceId": src_id, "content": base64.b64encode(full_bytes).decode("ascii")}})
        items.append({
            "evidence": {
                "id": ev_id,
                "tenant": "default",
                "sourceId": src_id,
                "span": {"start": "0", "end": str(len(claim_bytes))},
                "sha256": claim_sha,
            }
        })
        items.append({
            "claim": {
                "id": str(uuid.uuid4()),
                "tenant": "default",
                "subjectId": entity_id,
                "predicate": {"id": "search_text", "version": 1},
                "object": {"literal": {"string": claim_clean}},
                "evidenceIds": [ev_id],
                "validTime": {"unknown": {}},
                "observedAt": {"unixSeconds": str(observed_unix)},
            }
        })
        items.append({
            "label": {
                "entityId": entity_id,
                "tenant": "default",
                "kind": "LABEL_KIND_CANONICAL",
                "label": label[:200],
            }
        })
        if vector is not None:
            items.append({
                "vector": {
                    "entityId": entity_id,
                    "tenant": "default",
                    "space": {
                        "model": self.embed_model,
                        "modelVersion": "1",
                        "dimension": self.embed_dim,
                        "dtype": "VECTOR_DTYPE_F32",
                        "normalization": "VECTOR_NORMALIZATION_L2",
                        "metric": "VECTOR_METRIC_COSINE",
                    },
                    "values": vector,
                    "replace": True,
                }
            })
        self.source_to_entity[src_id] = entity_id
        return src_id

    def _commit_sj_tx(self, tid: str, batch_idx: int, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        self._ensure_work_dir()
        write_req = {
            "contractVersion": 3,
            "namespace": {"tenant": "default", "space": "default"},
            "idempotencyToken": str(uuid.uuid4()),
            "items": items,
        }
        write_path = self.work_dir / f"write_{tid}_{batch_idx}.json"
        write_path.write_text(json.dumps(write_req), encoding="utf-8")
        try:
            res = subprocess.run(
                [self.sjctl_bin, "--state", str(self.store_dir), "write", "--file", str(write_path)],
                capture_output=True,
                text=True,
            )
            require(res.returncode == 0, f"sjctl write failed for traj {tid} batch {batch_idx}: {res.stderr or res.stdout}")
        finally:
            if write_path.exists():
                write_path.unlink()

    def insert(self, trajectory: dict[str, object]) -> None:
        self._stop_daemon()
        self._ensure_store_initialized()

        tid = str(trajectory["id"])
        if tid in self.trajectories:
            return
        goal = str(trajectory.get("goal") or "").strip()
        outcome = str(trajectory.get("outcome") or "unknown").strip()
        env = str(trajectory.get("environment") or "").strip()
        raw_states = list(trajectory.get("states") or [])  # type: ignore[arg-type]

        # Pass 1: Annotate actions with pre-state bid labels, compact AXTrees & compute UI diffs
        annotated_states: list[dict[str, Any]] = []
        prev_bid_map: dict[str, str] = {}
        prev_compacted = ""
        action_lines: list[str] = []
        state_summaries: list[str] = []

        for idx, st in enumerate(raw_states):
            if not isinstance(st, dict):
                continue
            ax_raw = str(st.get("accessibility_tree") or st.get("text") or "")
            s_idx = int(st.get("state_index", idx))
            step = st.get("step", s_idx)
            url = str(st.get("url") or "")
            base_url = _normalize_url(url)
            title = _root_title(ax_raw)
            incoming_action = _annotate_action(st.get("action"), prev_bid_map)
            thought = str(st.get("thought") or "").strip()
            screenshot = str(st.get("screenshot") or "")
            compacted = _compact_axtree(ax_raw)
            cur_bid_map = _extract_bid_map(ax_raw)
            added_ui = _compute_added_ui_lines(prev_compacted, compacted, max_lines=30)

            if incoming_action != "<none>":
                action_lines.append(f"state {s_idx} (step {step}): {incoming_action}")
            elif s_idx == 0:
                action_lines.append(f"state 0 (start): URL={url[:120]}")

            landmarks = _extract_interactive_landmarks(compacted, max_lines=14)
            summary_parts = [
                f"[State {s_idx}] URL={base_url} | Title={title}",
                f"  Action->here: {incoming_action}",
            ]
            if thought:
                summary_parts.append(f"  Thought: {thought[:420]}")
            if added_ui:
                summary_parts.append("  Added UI: " + " | ".join(added_ui[:10])[:420])
            if landmarks:
                summary_parts.append("  Landmarks: " + " | ".join(landmarks[:10])[:420])
            state_summaries.append("\n".join(summary_parts))

            annotated_states.append({
                "state_index": s_idx,
                "step": step,
                "url": url,
                "base_url": base_url,
                "title": title,
                "incoming_action": incoming_action,
                "thought": thought,
                "screenshot": screenshot,
                "compacted_axtree": compacted,
                "added_ui": added_ui,
            })
            prev_bid_map = cur_bid_map
            prev_compacted = compacted

        for i, st in enumerate(annotated_states):
            st["outgoing_action"] = (
                annotated_states[i + 1]["incoming_action"] if i + 1 < len(annotated_states) else "<end>"
            )

        # Pass 2: Zero-cost local Ollama note distillation
        distilled = self._distill_trajectory_notes(tid, goal, outcome, action_lines, state_summaries)

        # Pass 3: Prepare texts for ONE batched Ollama qwen3-embedding:4b call
        traj_uuid = _det_uuid("traj", tid)
        traj_claim = (
            f"Trajectory {tid} | outcome={outcome} | env={env}\n"
            f"Goal: {goal[:1000]}\n"
            f"Actions:\n" + "\n".join(action_lines[:35])
        )[:3800]
        traj_full = (
            traj_claim
            + "\n\nProcedure:\n" + distilled["procedure"]
            + "\n\nGotchas:\n" + distilled["gotcha"]
            + "\n\nSurfaces:\n" + distilled["surfaces"]
        )

        embed_inputs: list[str] = [traj_full[:8000]]
        state_uuids: list[str] = []
        state_claims: list[str] = []
        state_sources: list[str] = []

        for st in annotated_states:
            suuid = _det_uuid("state", f"{tid}:{st['state_index']}")
            state_uuids.append(suuid)
            added_str = ("\nAdded UI after action:\n" + "\n".join(st["added_ui"][:18])) if st["added_ui"] else ""
            header = (
                f"Trajectory {tid} ({outcome}) State {st['state_index']} (step {st['step']})\n"
                f"URL: {st['url']}\n"
                f"Page: {st['title']}\n"
                f"Goal: {goal[:300]}\n"
                f"Action leading here: {st['incoming_action']}\n"
                f"Next action: {st['outgoing_action']}\n"
                + (f"Thought: {st['thought'][:600]}\n" if st["thought"] else "")
                + added_str
                + "\n"
            )
            claim_body = (header + "UI:\n" + st["compacted_axtree"][:2500])[:3900]
            full_source = (header + "UI:\n" + st["compacted_axtree"])[: self.max_source_chars]
            state_claims.append(claim_body)
            state_sources.append(full_source)
            embed_inputs.append((header + st["compacted_axtree"][:5500])[:8000])

        note_specs: list[tuple[str, str, str]] = []
        for kind in ("procedure", "gotcha", "surfaces"):
            txt = distilled.get(kind, "").strip()
            if txt:
                nuuid = _det_uuid("note", f"{tid}:{kind}")
                full_note = f"[{kind.upper()} NOTE | traj={tid} | outcome={outcome}]\nGoal: {goal[:300]}\n{txt}"
                note_specs.append((kind, nuuid, full_note))
                embed_inputs.append(full_note[:6000])

        vectors = self._embed_batch(embed_inputs)
        traj_vec = vectors[0]
        state_vecs = vectors[1 : 1 + len(annotated_states)]
        note_vecs = vectors[1 + len(annotated_states) :]

        # Pass 4: Commit chunked atomic SpaceJar WriteRequest transactions
        now_sec = int(time.time())
        base_items: list[dict[str, Any]] = []
        base_items.append({"createEntity": {"id": traj_uuid, "type": "Trajectory"}})
        self.entity_kind[traj_uuid] = "Trajectory"

        for st in annotated_states:
            page_uuid = _det_uuid("page", st["base_url"])
            st["page_uuid"] = page_uuid
            if page_uuid not in self.created_pages:
                self.created_pages.add(page_uuid)
                base_items.append({"createEntity": {"id": page_uuid, "type": "Page"}})
                self.entity_kind[page_uuid] = "Page"
                page_txt = f"Page URL: {st['base_url']} | Title: {st['title']}"
                self._add_grounded_record_items(
                    base_items,
                    entity_id=page_uuid,
                    label=f"page:{st['base_url'][:160]}",
                    claim_text=page_txt,
                    full_source_text=page_txt,
                    vector=None,
                    observed_unix=now_sec,
                )

        self._add_grounded_record_items(
            base_items,
            entity_id=traj_uuid,
            label=f"traj:{tid}",
            claim_text=traj_claim,
            full_source_text=traj_full,
            vector=traj_vec,
            observed_unix=now_sec,
        )

        for (kind, nuuid, ntxt), nv in zip(note_specs, note_vecs):
            base_items.append({"createEntity": {"id": nuuid, "type": "Note"}})
            self.entity_kind[nuuid] = "Note"
            base_items.append({"link": {"id": str(uuid.uuid4()), "type": "ABOUT_TRAJECTORY", "sourceId": nuuid, "targetId": traj_uuid}})
            self._add_grounded_record_items(
                base_items,
                entity_id=nuuid,
                label=f"note:{tid}:{kind}",
                claim_text=ntxt[:3900],
                full_source_text=ntxt,
                vector=nv,
                observed_unix=now_sec,
            )
            self.notes[nuuid] = {
                "uuid": nuuid,
                "trajectory_id": tid,
                "outcome": outcome,
                "kind": kind,
                "goal": goal[:300],
                "text": ntxt,
            }

        # Commit Trajectory + Pages + Notes first (batch 0), then States in chunks of max_states_per_tx
        self._commit_sj_tx(tid, 0, base_items)

        chunk_sz = max(1, self.max_states_per_tx)
        for chunk_idx, start in enumerate(range(0, len(annotated_states), chunk_sz), start=1):
            st_items: list[dict[str, Any]] = []
            end = min(len(annotated_states), start + chunk_sz)
            for i in range(start, end):
                st = annotated_states[i]
                suuid = state_uuids[i]
                st_items.append({"createEntity": {"id": suuid, "type": "State"}})
                self.entity_kind[suuid] = "State"
                st_items.append({"link": {"id": str(uuid.uuid4()), "type": "IN_TRAJECTORY", "sourceId": suuid, "targetId": traj_uuid}})
                st_items.append({"link": {"id": str(uuid.uuid4()), "type": "AT_URL", "sourceId": suuid, "targetId": st["page_uuid"]}})
                if i > 0:
                    st_items.append({"link": {"id": str(uuid.uuid4()), "type": "NEXT_STATE", "sourceId": state_uuids[i - 1], "targetId": suuid}})
                self._add_grounded_record_items(
                    st_items,
                    entity_id=suuid,
                    label=f"state:{tid}:{st['state_index']}",
                    claim_text=state_claims[i],
                    full_source_text=state_sources[i],
                    vector=state_vecs[i],
                    observed_unix=now_sec,
                )
                st_rec = {
                    "uuid": suuid,
                    "trajectory_id": tid,
                    "state_index": st["state_index"],
                    "step": st["step"],
                    "url": st["url"],
                    "base_url": st["base_url"],
                    "page_uuid": st["page_uuid"],
                    "title": st["title"],
                    "incoming_action": st["incoming_action"],
                    "outgoing_action": st["outgoing_action"],
                    "thought": st["thought"][:800],
                    "screenshot": st["screenshot"],
                    "compacted_axtree": st["compacted_axtree"],
                    "added_ui": st["added_ui"],
                    "ax_len": len(st["compacted_axtree"]),
                }
                self.states[suuid] = st_rec
                self.pages[st["page_uuid"]].append(suuid)
            self._commit_sj_tx(tid, chunk_idx, st_items)

        self.trajectories[tid] = {
            "uuid": traj_uuid,
            "id": tid,
            "goal": goal,
            "outcome": outcome,
            "env": env,
            "action_sequence": "\n".join(action_lines),
            "state_uuids": state_uuids,
            "distilled": distilled,
        }

    def _sj_query_similar(self, addr: str, entity_type: str, vec_str: str, max_candidates: int) -> list[tuple[str, float]]:
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "similar",
                "--model", self.embed_model,
                "--model-version", "1",
                "--entity-types", entity_type,
                "--max-candidates", str(max_candidates),
                "--query", vec_str,
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        out: list[tuple[str, float]] = []
        for it in data.get("items", []):
            vec_cand = (it.get("candidate") or {}).get("vector")
            if vec_cand and vec_cand.get("entityId"):
                out.append((str(vec_cand["entityId"]), float(vec_cand.get("score", 0.0))))
        return out

    def _sj_query_search(self, addr: str, text: str, max_hits: int) -> list[tuple[str, float]]:
        q_bytes = text.strip().encode("utf-8")[:3500]
        q_clean = q_bytes.decode("utf-8", errors="ignore").strip()
        if not q_clean:
            return []
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "search",
                "--text", q_clean,
                "--max-hits", str(max_hits),
                "--max-read-bytes", "67108864",
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        hits_meta = (data.get("search") or {}).get("hits") or []
        items = data.get("items") or []
        best_score: dict[str, float] = {}
        for idx, it in enumerate(items):
            score = float(hits_meta[idx].get("score", 0.0)) if idx < len(hits_meta) else 0.0
            eid: str | None = None
            if "claim" in it and it["claim"].get("subjectId"):
                eid = str(it["claim"]["subjectId"])
            elif "candidate" in it:
                cand = it["candidate"]
                if "label" in cand and cand["label"].get("entityId"):
                    eid = str(cand["label"]["entityId"])
                elif "passage" in cand:
                    src_id = str((cand["passage"].get("source") or {}).get("id") or "")
                    eid = self.source_to_entity.get(src_id)
            if eid and score > best_score.get(eid, -1.0):
                best_score[eid] = score
        return sorted(best_score.items(), key=lambda kv: -kv[1])

    def _sj_query_neighbors(self, addr: str, from_id: str, relation: str, direction: str, max_results: int = 8) -> list[str]:
        res = subprocess.run(
            [
                self.sjctl_bin, "--server", addr,
                "query", "neighbors",
                "--from", from_id,
                "--relation", relation,
                "--direction", direction,
                "--max-results", str(max_results),
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        out: list[str] = []
        for it in data.get("items", []):
            link = it.get("link") or (it.get("candidate") or {}).get("link")
            if isinstance(link, dict):
                target = link.get("targetId") if direction == "outgoing" else link.get("sourceId")
                if target:
                    out.append(str(target))
            elif "entity" in it and it["entity"].get("id"):
                out.append(str(it["entity"]["id"]))
        return out

    def _resolve_screenshot_path(self, rel_path: str) -> str | None:
        if not rel_path:
            return None
        p = Path(rel_path)
        if p.is_absolute() and p.is_file():
            return str(p)
        if self.data_root:
            cand = Path(self.data_root) / rel_path
            if cand.is_file():
                return str(cand)
        return None

    def _plan_verified_surfaces(self, cleaned_query: str, image_terms: str) -> tuple[list[str], list[str]]:
        """Decompose multi-surface questions into targeted SpaceJar surface queries (verified mode)."""
        if not self.enable_planner:
            return [], []
        api_key = os.getenv(self.verifier_api_key_env, "").strip()
        if not api_key and "127.0.0.1" not in self.verifier_base_url and "localhost" not in self.verifier_base_url:
            return [], []
        user_txt = cleaned_query
        if image_terms:
            user_txt += f"\nVisible screenshot context: {image_terms}"
        payload: dict[str, Any] = {
            "model": self.planner_model,
            "messages": [
                {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
                {"role": "user", "content": user_txt},
            ],
            "max_tokens": 220,
            "temperature": 0.0,
        }
        if "openrouter.ai" in self.verifier_base_url:
            payload["reasoning"] = {"effort": "none"}
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = self.verifier_base_url.rstrip("/") + "/chat/completions"
        body = json.dumps(payload).encode("utf-8")
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=body, headers=headers)
                with urllib.request.urlopen(req, timeout=35) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw = (data["choices"][0]["message"].get("content") or "").strip()
                m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
                parsed = json.loads(m.group(0) if m else raw)
                surfaces = [str(s).strip() for s in (parsed.get("surfaces") or []) if str(s).strip()][:6]
                kws = [str(k).strip() for k in (parsed.get("keywords") or []) if str(k).strip()][:10]
                return surfaces, kws
            except Exception:
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
        return [], []

    def _retrieve_spacejar_evidence(self, query: str, query_image: str | None = None) -> dict[str, Any]:
        addr = self._start_daemon()
        cleaned_q = _clean_query(query)
        image_terms = self._caption_query_image(query_image) if query_image else ""
        enriched_q = f"{cleaned_q}\nVisible screenshot context: {image_terms}" if image_terms else cleaned_q
        phrases, title_phrases, keywords, subqueries = _extract_query_facets(enriched_q)

        # In verified mode, run a fast structured planner to catch multi-surface comparisons (e.g. 3-5 forms)
        planned_surfaces: list[str] = []
        if self.mode == "verified" and self.enable_planner:
            planned_surfaces, planned_kws = self._plan_verified_surfaces(cleaned_q, image_terms)
            for kw in planned_kws:
                if kw.lower() not in {k.lower() for k in keywords}:
                    keywords.append(kw)

        # Merge deterministic subqueries + planner surfaces cleanly (up to 6 in verified mode, 4 in fast)
        max_subs = 6 if self.mode == "verified" else 4
        merged_subs: list[str] = []
        seen_sub: set[str] = set()
        for sq in planned_surfaces + subqueries:
            sq_clean = sq.strip()
            if len(sq_clean) >= 2 and sq_clean.lower() not in seen_sub:
                seen_sub.add(sq_clean.lower())
                merged_subs.append(sq_clean)
            if len(merged_subs) >= max_subs:
                break

        # Focused stopword-filtered BM25 query avoids SpaceJar BM25 OR-union stopword dilution
        bm25_main_q = " ".join(phrases[:6] + keywords[:22]) or cleaned_q

        # 1. Embed enriched query (+ planned surface queries in ONE batched call in verified mode!)
        embed_targets = [f"{self.embed_instruction}{enriched_q}"]
        for surf in planned_surfaces[:6]:
            embed_targets.append(f"{self.embed_instruction}{surf}")
        all_vecs = self._embed_batch(embed_targets)
        q_vec = all_vecs[0]
        surf_vecs = all_vecs[1:]
        vec_str = "vector:" + ",".join(f"{v:.6f}" for v in q_vec)

        # 2. Parallel SpaceJar sjd-gpu hybrid search (vector State/Note/Trajectory + BM25 + per-surface vector)
        with ThreadPoolExecutor(max_workers=10) as pool:
            f_st = pool.submit(self._sj_query_similar, addr, "State", vec_str, 65)
            f_nt = pool.submit(self._sj_query_similar, addr, "Note", vec_str, 24)
            f_tr = pool.submit(self._sj_query_similar, addr, "Trajectory", vec_str, 16)
            f_bm = pool.submit(self._sj_query_search, addr, bm25_main_q, 80)
            f_subs = [pool.submit(self._sj_query_search, addr, sq, 45) for sq in merged_subs]
            f_svecs = [
                pool.submit(
                    self._sj_query_similar,
                    addr,
                    "State",
                    "vector:" + ",".join(f"{v:.6f}" for v in sv),
                    20,
                )
                for sv in surf_vecs
            ]

            vec_states = f_st.result()
            vec_notes = f_nt.result()
            vec_trajs = f_tr.result()
            bm_main = f_bm.result()
            bm_subs = [f.result() for f in f_subs]
            vec_surfs = [f.result() for f in f_svecs]

        # 3. Reciprocal Rank Fusion (RRF) across SpaceJar hybrid signals
        rrf_k = 40.0
        state_scores: dict[str, float] = collections.defaultdict(float)
        note_scores: dict[str, float] = collections.defaultdict(float)
        traj_scores: dict[str, float] = collections.defaultdict(float)

        for rank, (eid, sim) in enumerate(vec_states, start=1):
            state_scores[eid] += 1.35 / (rrf_k + rank) + max(0.0, sim) * 0.015
        for rank, (eid, sim) in enumerate(vec_notes, start=1):
            note_scores[eid] += 1.25 / (rrf_k + rank) + max(0.0, sim) * 0.015
        for rank, (eid, sim) in enumerate(vec_trajs, start=1):
            traj_scores[eid] += 1.20 / (rrf_k + rank) + max(0.0, sim) * 0.015
        for vs in vec_surfs:
            for rank, (eid, sim) in enumerate(vs, start=1):
                state_scores[eid] += 0.75 / (rrf_k + rank) + max(0.0, sim) * 0.010

        for weight, bm_list in [(1.30, bm_main)] + [(0.90, bl) for bl in bm_subs]:
            st_r = nt_r = tr_r = 0
            for eid, _ in bm_list:
                kind = self.entity_kind.get(eid)
                if kind == "State":
                    st_r += 1
                    state_scores[eid] += weight / (rrf_k + st_r)
                elif kind == "Note":
                    nt_r += 1
                    note_scores[eid] += weight / (rrf_k + nt_r)
                elif kind == "Trajectory":
                    tr_r += 1
                    traj_scores[eid] += weight / (rrf_k + tr_r)

        # Graph coherence boost (parent trajectory or linked notes ranked high) + exact UI phrase boost
        top_traj_uuids = {e for e, _ in sorted(traj_scores.items(), key=lambda kv: -kv[1])[:5]}
        top_traj_ids = {t["id"] for t in self.trajectories.values() if t["uuid"] in top_traj_uuids}
        top_note_tids = {
            self.notes[e]["trajectory_id"]
            for e, _ in sorted(note_scores.items(), key=lambda kv: -kv[1])[:5]
            if e in self.notes
        }
        low_phrases = [p.lower() for p in phrases if len(p) >= 2]
        low_titles = [p.lower() for p in (title_phrases + planned_surfaces) if len(p) >= 3]

        for suuid in list(state_scores.keys()):
            st = self.states.get(suuid)
            if not st:
                continue
            if st["trajectory_id"] in top_traj_ids:
                state_scores[suuid] += 0.008
            if st["trajectory_id"] in top_note_tids:
                state_scores[suuid] += 0.006
            if low_phrases or low_titles:
                title_url = (st["title"] + " " + st["url"]).lower()
                hay = (title_url + "\n" + st["incoming_action"] + "\n" + st["compacted_axtree"]).lower()
                title_hits_q = sum(1 for p in low_phrases if p in title_url)
                title_hits_t = sum(1 for p in low_titles if p in title_url)
                matched_q = sum(1 for p in low_phrases if p in hay)
                matched_t = sum(1 for p in low_titles if p in hay)
                if title_hits_q:
                    state_scores[suuid] += 0.025 * min(title_hits_q, 3)
                if title_hits_t:
                    state_scores[suuid] += 0.014 * min(title_hits_t, 3)
                if matched_q:
                    state_scores[suuid] += 0.015 * min(matched_q, 3)
                if matched_t:
                    state_scores[suuid] += 0.008 * min(matched_t, 3)

        # 4. Select diverse top States (enforce BOTH trajectory cap AND normalized Page diversity)
        ranked_states = sorted(
            (e for e in state_scores if e in self.states),
            key=lambda e: -state_scores[e],
        )
        selected_states: list[dict[str, Any]] = []
        per_traj: dict[str, int] = collections.Counter()
        per_page: dict[str, int] = collections.Counter()
        seen_ranges: list[tuple[str, int]] = []

        def _try_add_state(suuid: str, *, allow_same_page: bool = True) -> bool:
            st = self.states.get(suuid)
            if not st:
                return False
            tid = st["trajectory_id"]
            sidx = st["state_index"]
            puuid = st["page_uuid"]
            if per_traj[tid] >= self.max_per_traj:
                return False
            page_cap = self.max_per_page if allow_same_page else 1
            if per_page[puuid] >= page_cap:
                return False
            if any(t == tid and abs(idx - sidx) <= 1 for t, idx in seen_ranges):
                return False
            selected_states.append(st)
            per_traj[tid] += 1
            per_page[puuid] += 1
            seen_ranges.append((tid, sidx))
            return True

        # For planner-identified surfaces (verified mode), fuse each surface's own BM25 + vector hits
        # and reserve the strongest distinct Page state (preferring rich non-empty form/page AXTrees!)
        for si, surf in enumerate(planned_surfaces[:6]):
            surf_scores: dict[str, float] = collections.defaultdict(float)
            surf_low = surf.lower()
            surf_toks = [w for w in WORD_RE.findall(surf_low) if len(w) >= 3 and w not in STOPWORDS]
            if si < len(vec_surfs):
                for rnk, (eid, sim) in enumerate(vec_surfs[si], start=1):
                    if eid in self.states:
                        surf_scores[eid] += 1.4 / (25.0 + rnk) + max(0.0, sim) * 0.02
            if si < len(bm_subs):
                r_st = 0
                for eid, _ in bm_subs[si]:
                    if eid in self.states:
                        r_st += 1
                        surf_scores[eid] += 1.2 / (25.0 + r_st)
            for eid in list(surf_scores.keys()):
                st = self.states[eid]
                turl = (st["title"] + " " + st["url"]).lower()
                if surf_low in turl:
                    surf_scores[eid] += 0.04
                elif surf_toks:
                    hit_frac = sum(1 for tk in surf_toks if tk in turl) / len(surf_toks)
                    surf_scores[eid] += 0.025 * hit_frac
                if "form" in surf_low and ("_list.do" in turl or " list |" in turl):
                    surf_scores[eid] -= 0.015
                # Slight preference for rich page snapshots (actual form/page rather than blank loading state)
                if st["ax_len"] >= 1500:
                    surf_scores[eid] += 0.008
            surf_ranked = sorted(surf_scores.keys(), key=lambda e: -surf_scores[e])
            added_surf = False
            for eid in surf_ranked[:12]:
                if _try_add_state(eid, allow_same_page=False):
                    added_surf = True
                    break
            if not added_surf:
                for eid in surf_ranked[:12]:
                    if _try_add_state(eid, allow_same_page=True):
                        break

        # Ensure deterministic multi-surface / comparison coverage across remaining subqueries
        det_start = len(planned_surfaces[:6])
        for bl in bm_subs[det_start : det_start + 4]:
            top_sub_states = [eid for eid, _ in bl[:10] if eid in self.states]
            top_sub_states.sort(key=lambda e: -(state_scores.get(e, 0.0)))
            added_sub = False
            for eid in top_sub_states:
                if _try_add_state(eid, allow_same_page=False):
                    added_sub = True
                    break
            if not added_sub:
                for eid in top_sub_states:
                    if _try_add_state(eid, allow_same_page=True):
                        break

        for suuid in ranked_states:
            if len(selected_states) >= self.top_k_states:
                break
            _try_add_state(suuid)

        # 5. Native SpaceJar Graph Expansion (`NEXT_STATE` +/-1 & `AT_URL` page peers)
        neighbor_map: dict[str, tuple[str | None, str | None]] = {}
        if self.use_graph_neighbors and selected_states:
            with ThreadPoolExecutor(max_workers=8) as pool:
                pre_futs = {
                    st["uuid"]: pool.submit(self._sj_query_neighbors, addr, st["uuid"], "NEXT_STATE", "incoming", 2)
                    for st in selected_states
                }
                post_futs = {
                    st["uuid"]: pool.submit(self._sj_query_neighbors, addr, st["uuid"], "NEXT_STATE", "outgoing", 2)
                    for st in selected_states
                }
                peer_futs: dict[str, Any] = {}
                for st in selected_states[:3]:
                    if st["ax_len"] < 500:
                        peer_futs[st["uuid"]] = pool.submit(
                            self._sj_query_neighbors, addr, st["page_uuid"], "AT_URL", "incoming", 16
                        )

                for st in selected_states:
                    su = st["uuid"]
                    pre_ids = [x for x in pre_futs[su].result() if x in self.states]
                    post_ids = [x for x in post_futs[su].result() if x in self.states]
                    neighbor_map[su] = (pre_ids[0] if pre_ids else None, post_ids[0] if post_ids else None)

                for su, fut in peer_futs.items():
                    if len(selected_states) >= self.top_k_states + 1:
                        break
                    peer_ids = [x for x in fut.result() if x in self.states]
                    st_cur = self.states[su]
                    best_peer = max((self.states[p] for p in peer_ids), key=lambda x: x["ax_len"], default=None)
                    if best_peer and best_peer["ax_len"] > st_cur["ax_len"] * 2:
                        if _try_add_state(best_peer["uuid"]):
                            neighbor_map[best_peer["uuid"]] = (None, None)
                            break

        selected_notes = [
            self.notes[nuuid]
            for nuuid in sorted((e for e in note_scores if e in self.notes), key=lambda e: -note_scores[e])[: self.top_k_notes]
        ]
        uuid_to_traj = {t["uuid"]: t for t in self.trajectories.values()}
        selected_trajs = [
            uuid_to_traj[tuuid]
            for tuuid in sorted((e for e in traj_scores if e in uuid_to_traj), key=lambda e: -traj_scores[e])[: self.top_k_trajs]
        ]

        return {
            "cleaned_query": cleaned_q,
            "phrases": phrases + title_phrases,
            "keywords": keywords,
            "states": selected_states,
            "neighbors": neighbor_map,
            "notes": selected_notes,
            "trajectories": selected_trajs,
        }

    def _render_evidence_items(self, retrieved: dict[str, Any]) -> tuple[list[MemoryContextItem], str]:
        """Build granular, priority-ordered interleaved MemoryContextItems + plain text for verifier."""
        keywords = retrieved["keywords"]
        phrases = retrieved["phrases"]
        neighbor_map: dict[str, tuple[str | None, str | None]] = retrieved["neighbors"]

        items: list[MemoryContextItem] = []
        plain_sections: list[str] = []

        # 0. Truthful SpaceJar store provenance & completeness contract header (uniform for all queries)
        prov_header = (
            "## SpaceJar Grounded Memory Packet\n"
            "- Source: persisted SpaceJar Format-3 trajectory graph (states, NEXT_STATE transition diffs, "
            "normalized Page peers, and distilled procedure/gotcha notes).\n"
            "- Coverage guarantee: Any state marked `AXTree coverage: COMPLETE` or `Controls inventory: COMPLETE` "
            "contains 100% of the UI elements/controls present on that page verbatim with zero omissions. "
            "If the relevant target page/form/dialog is shown with COMPLETE coverage and a presupposed UI element, "
            "textbox, checkbox, button, or option does not appear anywhere on it, that premise is flawed — "
            "explain specifically what is actually on that page instead of outputting UNKNOWN.\n"
        )
        items.append({"type": "text", "value": prov_header})
        plain_sections.append(prov_header)

        # 1. Distilled Grounded Notes (Procedure, Gotcha, Surfaces)
        notes = retrieved["notes"]
        if notes:
            n_lines = ["## SpaceJar Grounded Trajectory Notes (Procedure, Gotchas & Surfaces)\n"]
            for i, nt in enumerate(notes, start=1):
                nt_txt = nt["text"]
                # Cleanly format any list-stringified note payload into readable bullets
                parts = nt_txt.split("\n", 2)
                if len(parts) == 3 and parts[2].strip().startswith("[") and parts[2].strip().endswith("]"):
                    try:
                        parsed_list = ast.literal_eval(parts[2].strip())
                        if isinstance(parsed_list, list):
                            parts[2] = "\n".join(f"- {item}" for item in parsed_list)
                            nt_txt = "\n".join(parts)
                    except Exception:
                        pass
                n_lines.append(
                    f"### Note {i} ({nt['kind']} | traj {nt['trajectory_id']} | outcome={nt['outcome']})\n{nt_txt}\n"
                )
            note_block = "\n".join(n_lines)
            items.append({"type": "text", "value": note_block})
            plain_sections.append(note_block)

        # 2. Top Matching Full Trajectory Workflows
        trajs = retrieved["trajectories"]
        if trajs:
            t_lines = ["## Top Matching Trajectory Workflows\n"]
            for tr in trajs:
                t_lines.append(
                    f"### Trajectory {tr['id']} (outcome={tr['outcome']})\n"
                    f"- Goal: {tr['goal'][:420]}\n"
                    f"- Action sequence:\n{tr['action_sequence'][:1600]}\n"
                )
            traj_block = "\n".join(t_lines)
            items.append({"type": "text", "value": traj_block})
            plain_sections.append(traj_block)

        # 3. Verbatim Compacted State Slices (+/-1 transition via SpaceJar NEXT_STATE graph) + center screenshots
        states = retrieved["states"]
        if states:
            items.append({"type": "text", "value": "## Retrieved Verbatim State Slices (+/-1 Transition Context)\n"})
            used_so_far = sum(len(s) for s in plain_sections)
            rem_budget = max(24000, self.max_context_chars - used_so_far - 3000)
            base_per_slice = max(4000, rem_budget // max(1, len(states)))

            seen_shots: set[str] = set()
            shots_added = 0

            for rank, st in enumerate(states, start=1):
                tr = self.trajectories[st["trajectory_id"]]
                st_uuids = tr["state_uuids"]
                pre_uuid, post_uuid = neighbor_map.get(st["uuid"], (None, None))
                if pre_uuid is None and post_uuid is None and not self.use_graph_neighbors:
                    pos = st_uuids.index(st["uuid"]) if st["uuid"] in st_uuids else -1
                    if pos > 0:
                        pre_uuid = st_uuids[pos - 1]
                    if 0 <= pos < len(st_uuids) - 1:
                        post_uuid = st_uuids[pos + 1]

                # In verified mode, give top-6 center states untruncated budgets (so ALL 5-way comparison forms fit COMPLETE!);
                # in fast mode, give top-3 center states untruncated budgets
                full_center_cutoff = 6 if self.mode == "verified" else 2
                if rank <= full_center_cutoff:
                    center_budget = max(self.max_state_render_chars, 17000 if self.mode == "verified" else 15000)
                elif rank == full_center_cutoff + 1:
                    center_budget = max(self.max_state_render_chars, 11000 if self.mode == "verified" else 10500)
                else:
                    center_budget = min(self.max_state_render_chars, max(4500, int(base_per_slice * 0.65)))
                neighbor_budget = 2400

                slice_parts: list[str] = [
                    f"### Slice {rank} | Trajectory {tr['id']} (outcome={tr['outcome']}) | Center State {st['state_index']} (step {st['step']})",
                    f"- Goal: {tr['goal'][:320]}",
                    f"- Center URL: {st['url']}",
                ]
                for target_uuid, bgt, tag in [
                    (pre_uuid, neighbor_budget, "PRE-STATE"),
                    (st["uuid"], center_budget, "CENTER-STATE"),
                    (post_uuid, neighbor_budget, "POST-STATE"),
                ]:
                    if not target_uuid or target_uuid not in self.states:
                        continue
                    cur = self.states[target_uuid]
                    ax_win, is_complete = _window_axtree_for_query(
                        cur["compacted_axtree"], keywords, phrases, max_chars=bgt
                    )
                    if is_complete:
                        cov_line = (
                            "- AXTree coverage: COMPLETE (100% of UI elements, fields, checkboxes, "
                            "textboxes, buttons, and options on this state are shown verbatim below; nothing omitted).\n"
                        )
                        ctrl_block = ""
                    else:
                        cov_line = f"- AXTree coverage: WINDOWED ({len(ax_win)}/{len(cur['compacted_axtree'])} chars shown).\n"
                        ctrl_block = ""
                        if tag == "CENTER-STATE" and rank <= 3:
                            ctrl_txt, ctrl_complete = _extract_complete_control_inventory(
                                cur["compacted_axtree"], max_chars=5500
                            )
                            if ctrl_txt:
                                status = (
                                    "COMPLETE (100% of interactive controls on this state listed verbatim; nothing omitted)"
                                    if ctrl_complete
                                    else "PARTIAL"
                                )
                                ctrl_block = f"- Controls inventory: {status}\n{ctrl_txt}\n"
                    added_block = ""
                    if cur.get("added_ui"):
                        added_block = "- Newly appeared UI after action: " + " | ".join(cur["added_ui"][:12])[:600] + "\n"
                    slice_parts.append(
                        f"#### [{tag}] State {cur['state_index']} (step {cur['step']})\n"
                        f"- URL: {cur['url']}\n"
                        f"- Action producing this state: {cur['incoming_action']}\n"
                        + (f"- Agent thought: {cur['thought'][:350]}\n" if cur["thought"] else "")
                        + cov_line
                        + added_block
                        + ctrl_block
                        + f"- Compacted AXTree:\n{ax_win}"
                    )
                slice_text = "\n".join(slice_parts) + "\n"
                items.append({"type": "text", "value": slice_text})
                plain_sections.append(slice_text)

                if shots_added < self.max_screenshots:
                    shot = self._resolve_screenshot_path(st.get("screenshot", ""))
                    if shot and shot not in seen_shots:
                        seen_shots.add(shot)
                        shots_added += 1
                        items.append({"type": "image", "value": shot})

        plain_text = "\n\n".join(plain_sections)[: self.max_context_chars]
        return items, plain_text

    def _run_grounded_verifier(
        self,
        query: str,
        query_image: str | None,
        evidence_text: str,
    ) -> str | None:
        api_key = os.getenv(self.verifier_api_key_env, "").strip()
        if not api_key and "127.0.0.1" not in self.verifier_base_url and "localhost" not in self.verifier_base_url:
            return None
        content_parts: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"### Question\n{query}\n\n"
                    f"### Retrieved SpaceJar Verbatim Evidence\n{evidence_text[:95000]}"
                ),
            }
        ]
        if query_image and Path(query_image).is_file():
            content_parts.append({"type": "image_url", "image_url": {"url": _to_data_url(query_image)}})

        payload: dict[str, Any] = {
            "model": self.verifier_model,
            "messages": [
                {"role": "system", "content": VERIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": content_parts},
            ],
            "max_tokens": self.verifier_max_tokens,
            "temperature": 0.1,
        }
        if self.verifier_reasoning_effort and str(self.verifier_reasoning_effort).lower() != "none":
            payload["reasoning_effort"] = str(self.verifier_reasoning_effort)
        elif "openrouter.ai" in self.verifier_base_url:
            payload["reasoning"] = {"effort": "none"}
        headers = {
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/epappas/sj-benchmarks",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = self.verifier_base_url.rstrip("/") + "/chat/completions"
        body = json.dumps(payload).encode("utf-8")
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=body, headers=headers)
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = (data["choices"][0]["message"].get("content") or "").strip()
                if txt:
                    return txt
            except Exception:
                if attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
        return None

    def query(
        self,
        query: str,
        query_image: str | None = None,
    ) -> list[MemoryContextItem]:
        require(isinstance(query, str) and query.strip(), "spacejar query must be non-empty")
        retrieved = self._retrieve_spacejar_evidence(query, query_image=query_image)
        evidence_items, evidence_text = self._render_evidence_items(retrieved)

        items: list[MemoryContextItem] = []
        if self.mode == "verified":
            synthesis = self._run_grounded_verifier(query, query_image, evidence_text)
            if synthesis:
                items.append({
                    "type": "text",
                    "value": "## SpaceJar Grounded Evidence Verification\n\n" + synthesis + "\n\n---\n\n",
                })
        items.extend(evidence_items)
        return items

    def _save_backend(self, output_dir: Path) -> None:
        self._stop_daemon()
        dst_store = output_dir / "sj_store"
        if dst_store.exists():
            shutil.rmtree(dst_store)
        shutil.copytree(self.store_dir, dst_store)
        index_payload = {
            "trajectories": self.trajectories,
            "states": self.states,
            "notes": self.notes,
            "pages": dict(self.pages),
            "source_to_entity": self.source_to_entity,
            "entity_kind": self.entity_kind,
            "created_pages": sorted(self.created_pages),
        }
        (output_dir / "sj_index.json").write_text(
            json.dumps(index_payload, ensure_ascii=False),
            encoding="utf-8",
        )

    def _load_backend(self, input_dir: Path) -> None:
        self._stop_daemon()
        src_store = input_dir / "sj_store"
        require(src_store.is_dir(), f"Missing persisted sj_store in {input_dir}")
        self.store_dir = src_store
        self._store_initialized = True
        idx = json.loads((input_dir / "sj_index.json").read_text(encoding="utf-8"))
        self.trajectories = idx["trajectories"]
        self.states = idx["states"]
        self.notes = idx["notes"]
        self.pages = collections.defaultdict(list, idx["pages"])
        self.source_to_entity = idx["source_to_entity"]
        self.entity_kind = idx["entity_kind"]
        self.created_pages = set(idx["created_pages"])
        # Warm up SpaceJar sjd-gpu daemon during backend load (outside query timer)
        self._start_daemon()

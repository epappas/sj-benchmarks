#!/usr/bin/env python3
"""Offline SpaceJar figures. Run from repository root with Python 3.10+."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
from html import escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/charts"
R = ROOT / "results"
parser = argparse.ArgumentParser()
parser.add_argument("--check", action="store_true", help="Fail if a committed figure differs")
args = parser.parse_args()
if not __debug__:
    sys.exit("Enable Python assertions to verify results.")
subprocess.run([sys.executable, "-B", str(ROOT / "scripts/verify_results.py")], check=True, cwd=ROOT)
if not args.check:
    OUT.mkdir(parents=True, exist_ok=True)

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

pub = read(ROOT / "docs/data/published.json")
v2 = R / "longmemeval-v2-small"
ov = read(v2 / "submission_overview.json")
s = R / "longmemeval-s"
prefix = "lme500_qwen3_full15_gpt5mini_high"
summary = read(s / (prefix + "_summary.json"))
reader = rows(s / (prefix + "_reader.jsonl"))
judge = {r["question_id"]: r["correct"] for r in rows(s / (prefix + "_judge.jsonl"))}
report = (ROOT / "docs/benchmarks.md").read_text(encoding="utf-8")
# Historical report measurements have a different evidence level from the 33 manifest files.
matrix = []
for line in report.splitlines():
    if re.match(r"\| \*\*C[1-8]\*\* \|", line):
        matrix.append([v.strip().replace("**", "").split()[0] for v in line.strip("|").split("|")[2:]])
assert len(matrix) == 8 and all(len(row) == 9 for row in matrix)
assert all(row[0] == "PASS" for row in matrix[:7]) and matrix[7] == ["CAVEAT"] * 9
assert sum(1 for row in matrix[:7] if row[2] == "PASS") == 2
for token in ("11.08", "18/18", "22/22", "84.76%", "38.40%", "63.48%", "48.25%", "97.01%", "94.69%", "1.76", "2.91", "4.21", "3.26", "1.25", "3.90"):
    assert token in report, f"Missing expected benchmark figure in docs/benchmarks.md: {token}"
assert "3,011" in (ROOT / "README.md").read_text(encoding="utf-8")

class Chart:
    def __init__(self, h, tag, title, desc):
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{h}" viewBox="0 0 960 {h}" role="img"><title>{escape(title)}</title><desc>{escape(desc)}</desc>']
        self.rect(1, 1, 958, h - 2, "bg", 14, "grid")
        self.t(32, 38, tag, 15, "brand", 700)
        self.t(32, 78, title, 28, "ink", 700)

    def rect(self, x, y, w, h, color, r=0, stroke=None):
        self.parts.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" fill="{p[color]}" stroke="{p.get(stroke, "none")}"/>')

    def line(self, x, y, u, v, c="grid", w=1, dash="none"):
        self.parts.append(f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{u:.2f}" y2="{v:.2f}" stroke="{p[c]}" stroke-width="{w}" stroke-dasharray="{dash}"/>')

    def polygon(self, pts, fill="none", fill_opacity=1.0, stroke="grid", w=1, dash="none"):
        coord = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        fill_col = "none" if fill == "none" else p[fill]
        self.parts.append(f'<polygon points="{coord}" fill="{fill_col}" fill-opacity="{fill_opacity:.2f}" stroke="{p[stroke]}" stroke-width="{w}" stroke-dasharray="{dash}"/>')

    def dot(self, x, y, c="brand", r=6, open_circle=False):
        self.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" stroke="{p[c]}" stroke-width="2.5" fill="{p["bg" if open_circle else c]}"/>')

    def t(self, x, y, string, size=17, c="ink", weight=400, anchor="start"):
        self.parts.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="{p[c]}" font-family="Arial, Helvetica, sans-serif" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(string))}</text>')

    def save(self, name):
        svg = "\n".join(self.parts + ["</svg>", ""])
        ET.fromstring(svg)
        target = OUT / f"{name}-{theme}.svg"
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != svg:
                sys.exit(f"Stale figure: {target}")
        else:
            target.write_text(svg, encoding="utf-8")

def make_radar():
    sj_c = 100.0 * sum(1 for row in matrix[:7] if row[0] == "PASS") / 7.0
    qd_c = 100.0 * sum(1 for row in matrix[:7] if row[2] == "PASS") / 7.0
    axes = [
        ("Contracts (C1–C7)", ["Contracts", "(C1–C7)"], sj_c, qd_c, "100%", "29%", "7/7 vs 2/7 self-hosted checks"),
        ("Multi-Hop Recall", ["Multi-Hop", "2Wiki All@10"], 84.76, 38.40, "84.8%", "38.4%", "All-evidence@10 · 12,576 Qs"),
        ("Multi-Hop QA F1", ["Multi-Hop QA", "2Wiki 14B F1"], 63.48, 48.25, "63.5%", "48.3%", "Token F1 · local 14B · n=500"),
        ("Chat Recall", ["Chat Recall", "(LME-S R@10)"], 97.01, 94.69, "97.0%", "94.7%", "Recall@10 · 500 Qs · chunked"),
        ("Filtered 50k E2E", ["Filtered", "50k E2E"], 100.0, 100.0 * 1.76 / 2.91, "100%", "60%", "1.76 ms vs 2.91 ms (10% filter)"),
        ("Unfiltered 50k E2E", ["Unfiltered", "50k E2E"], 100.0 * 3.26 / 4.21, 100.0, "77%", "100%", "4.21 ms (1.00 R@10) vs 3.26 ms"),
    ]
    g = Chart(592, "00    /    SYSTEM COMPETENCIES      •      HEAD-TO-HEAD MEASURED AXES",
              "Where SpaceJar leads — and where ANN stays faster",
              "Six head-to-head competencies measured on the same host and datasets: SpaceJar vs Qdrant v1.13.6 HNSW.")
    g.rect(32, 102, 22, 12, "brand", 2)
    g.t(62, 114, "SpaceJar", 16, "brand", 700)
    g.line(174, 108, 204, 108, "muted", 2.5, "6 4")
    g.t(214, 114, "Qdrant v1.13.6 HNSW (head-to-head baseline)", 16, "muted")

    cx, cy, R = 272.0, 326.0, 134.0
    angles = [math.radians(-90 + 60 * i) for i in range(6)]
    def pt(i, pct):
        rad = R * pct / 100.0
        return (cx + rad * math.cos(angles[i]), cy + rad * math.sin(angles[i]))

    for ring in (20, 40, 60, 80, 100):
        g.polygon([pt(i, ring) for i in range(6)], "none", 0.0, "grid", 1.2 if ring == 100 else 1.0)
    for i in range(6):
        ex, ey = pt(i, 100)
        g.line(cx, cy, ex, ey, "grid", 1.0)

    qd_pts = [pt(i, ax[3]) for i, ax in enumerate(axes)]
    sj_pts = [pt(i, ax[2]) for i, ax in enumerate(axes)]
    g.polygon(qd_pts, "panel", 0.35, "muted", 2.2, "6 4")
    g.polygon(sj_pts, "brand", 0.22, "brand", 3.0)
    for x, y in qd_pts:
        g.dot(x, y, "muted", 4.5, True)
    for x, y in sj_pts:
        g.dot(x, y, "brand", 5.0)

    # Ring scale labels cleanly placed along -60 deg bisector using true hexagon apothem R * cos(30°)
    tick_ang = math.radians(-60)
    apothem = R * math.cos(math.radians(30))
    for ring in (40, 80, 100):
        rad = apothem * ring / 100.0
        dx = 3.0 if ring == 100 else 2.0
        dy = -3.0 if ring == 100 else 4.0
        g.t(cx + rad * math.cos(tick_ang) + dx, cy + rad * math.sin(tick_ang) + dy, f"{ring}%", 11, "muted")

    # Outer radar vertex labels (manually verified zero-overlap positions)
    label_pos = [
        (cx, cy - R - 28, "middle"),      # 0: top
        (cx + R * 0.866 + 14, cy - R * 0.5 - 4, "start"),   # 1: top-right
        (cx + R * 0.866 + 14, cy + R * 0.5 - 4, "start"),   # 2: bottom-right
        (cx, cy + R + 24, "middle"),      # 3: bottom
        (cx - R * 0.866 - 14, cy + R * 0.5 - 4, "end"),     # 4: bottom-left
        (cx - R * 0.866 - 14, cy - R * 0.5 - 4, "end"),     # 5: top-left
    ]
    for i, ax in enumerate(axes):
        lx, ly, anc = label_pos[i]
        l1, l2 = ax[1]
        if i in (0, 3):
            g.t(lx, ly, f"{l1} {l2}", 14, "ink", 700, anc)
        else:
            g.t(lx, ly, l1, 14, "ink", 700, anc)
            g.t(lx, ly + 17, l2, 13, "muted", 400, anc)

    # Right-hand measured axis breakdown
    g.line(526, 136, 526, 514, "grid", 1)
    g.t(548, 156, "Measured axis", 15, "muted", 700)
    g.t(832, 156, "SpaceJar", 15, "brand", 700, "end")
    g.t(926, 156, "Qdrant", 15, "muted", 700, "end")
    g.line(548, 168, 926, 168, "grid", 1)

    for i, (name, _, _, _, sj_str, qd_str, sub) in enumerate(axes):
        yy = 196 + i * 47
        g.t(548, yy, name, 15, "ink", 700)
        g.t(832, yy, sj_str, 15, "brand" if i < 5 else "ink", 700, "end")
        g.t(926, yy, qd_str, 15, "ink" if i == 5 else "muted", 700 if i == 5 else 400, "end")
        g.t(548, yy + 17, sub, 13, "muted")

    g.rect(548, 474, 378, 34, "tint", 6)
    g.t(737, 496, "SJ also: 18/18 KVM · 22/22 LazyFS · 3 KB MCP", 12.5, "brand", 700, "middle")

    g.line(32, 528, 928, 528, "grid", 1)
    g.t(32, 553, "Speed axes use min_ms / sys_ms (E2E p50). Server-only 50k unfiltered: 1.25 ms Qdrant vs 3.90 ms SJ exact.", 14, "muted")
    g.t(32, 575, "All 6 axes come from head-to-head runs on the same host and datasets (docs/benchmarks.md).", 14, "muted")
    g.save("competency-radar")

def make_frontier():
    lafs = ov["lafs"]
    ref = [(d["latency_seconds"], d["accuracy"]) for d in lafs["reference_frontier"]]
    fast, verified = [(d["lafs_latency_seconds"], d["lafs_accuracy_percentage_points"]) for d in ov["operating_points"]]
    rag, rr, cc = ref
    combined = [rag, fast, verified, cc]
    assert combined == [(d["latency_seconds"], d["accuracy"]) for d in lafs["submission_frontier"]]
    gain = lafs["lafs_gain"]
    g = Chart(652, "01    /    LONGMEMEVAL-V2 SMALL      •      v0.4.3      /      451 QUESTIONS",
              "Two query modes lift the frontier by %.2f LAFS points" % gain,
              "The shaded area is the improvement over the reference from 1 to 200 seconds. Both modes reuse one index per domain.")
    g.t(32, 110, "Answer accuracy", 16, "muted")
    g.line(446, 104, 475, 104, "muted", 2, "6 4")
    g.t(484, 110, "Reference", 16, "muted")
    g.line(600, 104, 629, 104, "brand", 4)
    g.t(638, 110, "Reference + SpaceJar", 16, "brand", 700)
    def x(t): return 86 + 815 * math.log(t / .1) / math.log(2000)
    def y(a): return 366 - 7.5 * (a - 48)
    for a in range(50, 81, 5):
        g.t(71, y(a) + 6, f"{a}%", 16, "muted", 400, "end")
        g.line(86, y(a), 901, y(a))
    for t in [.1, .3, 1, 3, 10, 30, 100, 200]:
        g.line(x(t), 126, x(t), 366, "muted" if t == 1 else "grid", 1, "4 4")
        g.t(x(t), 388, f"{t:g}", 16, "muted", 400, "middle")
    g.t(x(1) - 9, 149, "Scoring starts at 1 s →", 15, "muted", 400, "end")
    area = 0
    for start, end, upper, lower in [(1, verified[0], fast[1], rag[1]), (verified[0], rr[0], verified[1], rag[1]), (rr[0], cc[0], verified[1], rr[1])]:
        g.rect(x(start), y(upper), x(end) - x(start), y(lower) - y(upper), "tint")
        area += (upper - lower) * math.log(end / start) / math.log(200)
    assert abs(area - gain) < 1e-8
    for pts, col, w, dash in [(combined, "brand", 4, "none"), (ref, "muted", 2.5, "7 5")]:
        for (t, a), (end, b) in zip(pts, pts[1:] + [(200, pts[-1][1])]):
            g.line(x(t), y(a), x(end), y(a), col, w, dash)
            g.line(x(end), y(a), x(end), y(b), col, w, dash)
    for t, a in ref:
        g.dot(x(t), y(a), "muted", 5, True)
    for t, a in [fast, verified]:
        g.dot(x(t), y(a))
    g.t(x(fast[0]), y(fast[1]) - 17, f"fast   {fast[1]:.2f}%  /  {fast[0]:.3f} s", 18, "brand", 700)
    g.t(x(verified[0]) - 12, y(verified[1]) + 6, f"verified   {verified[1]:.2f}%  /  {verified[0]:.3f} s", 18, "brand", 700, "end")
    g.t(99, 312, "RAG + notes", 16, "muted", 700)
    g.t(99, 330, "51.0%  /  0.2 s", 15, "muted")
    g.t(x(rr[0]) + 10, y(rr[1]) + 23, "AgentRunbook-R", 16, "muted", 700)
    g.t(x(rr[0]) + 10, y(rr[1]) + 42, "58.6%  /  26.9 s", 15, "muted")
    g.t(x(cc[0]) - 12, y(cc[1]) - 9, "AgentRunbook-C    74.9%  /  108.3 s", 16, "muted", 700, "end")
    g.t(493, 416, "Mean memory-query latency in seconds   /   log scale", 17, "muted", 400, "middle")
    g.line(32, 437, 928, 437)
    g.t(32, 468, "LAFS gain", 19, "ink", 700)
    g.t(928, 468, "Author result and published Small entries   /   " + pub["checked"], 15, "muted", 400, "end")
    for i, (name, val) in enumerate([("SpaceJar   ·   author run", gain)] + pub["leaderboard"]):
        yy = 495 + i * 31
        color = "brand" if not i else "muted"
        g.t(32, yy + 6, name, 17, color, 700 if not i else 400)
        g.rect(308, yy - 7, 540 * val / 9, 14, color, 3)
        g.t(322 + 540 * val / 9, yy + 6, f"+{val:.4f}" if not i else f"+{val:.3f}", 17, color, 700)
    g.t(32, 628, "Each gain uses the same fixed reference. SpaceJar has no rank in this snapshot.", 16, "muted")
    g.save("v2-frontier")

def make_categories():
    g = Chart(554, "02    /    LONGMEMEVAL-S      •      v0.4.2      /      500 QUESTIONS",
              "Where did the reader answer correctly?",
              "Answer accuracy by category with separate all-gold retrieval markers. Abstention is scored separately.")
    o = summary["overall"]
    allgold = sum(bool(r["all_gold"]) for r in reader)
    answers = sum(not r["is_abstention"] for r in reader)
    g.t(32, 118, f'{o["accuracy_pct"]:.2f}%   answers correct   ·   {o["correct"]}/{o["total"]}', 19, "brand", 700)
    g.t(476, 118, f'{100 * allgold / answers:.2f}%   all gold sessions @15   ·   {allgold}/{answers}', 18, "muted", 700)
    def x(v): return 222 + 5.23 * v
    for v in range(0, 101, 20):
        g.line(x(v), 166, x(v), 453)
        g.t(x(v), 156, f"{v}%", 15, "muted", 400, "middle")
    for i, (k, label) in enumerate([
        ("single-session-assistant", "Assistant"),
        ("single-session-user", "User"),
        ("knowledge-update", "Knowledge update"),
        ("temporal-reasoning", "Temporal reasoning"),
        ("abstention", "Abstention"),
        ("multi-session", "Multi-session"),
        ("single-session-preference", "Preference"),
    ]):
        group = [r for r in reader if ("abstention" if r["is_abstention"] else r["question_type"]) == k]
        ok = sum(judge[r["question_id"]] for r in group)
        n = len(group)
        a = 100 * ok / n
        y = 184 + 42 * i
        g.t(32, y + 6, label, 17)
        g.rect(222, y - 9, x(a) - 222, 18, "brand", 3)
        if k != "abstention":
            gold = 100 * sum(r["all_gold"] for r in group) / n
            assert round(gold, 2) == summary["by_category_answerable"][k]["all_gold_pct"]
            g.dot(x(gold), y, "ink", 6, True)
        g.t(831, y + 6, f"{a:.2f}%", 17, "brand", 700, "end")
        g.t(927, y + 6, f"{ok}/{n}", 16, "muted", 400, "end")
    g.rect(32, 475, 25, 11, "brand", 2)
    g.t(66, 487, "Correct answers", 16, "brand", 700)
    g.dot(277, 481, "ink", 6, True)
    g.t(295, 487, "All gold sessions retrieved in the top 15   ·   answerable questions only", 16, "muted")
    miss = summary["xray_misses"]
    g.t(32, 530, f'Of {miss["total_misses"]} errors, {miss["synthesis_or_packing_misses"]} occurred with all gold sessions retrieved, {miss["retrieval_misses"]} with incomplete retrieval and {miss["abstention_misses"]} on abstention.', 15)
    g.save("s-categories")

def make_strip():
    g = Chart(456, "03    /    LONGMEMEVAL-S      •      DIFFERENT EVALUATION PROTOCOLS",
              "What happened at ingest?",
              "Published context. Accuracy aggregation, readers and sample sizes differ. No comparative dollar estimates.")
    for x, label in [(32, "System"), (337, "Score"), (468, "Aggregation or sample"), (730, "Ingest")]:
        g.t(x, 121, label, 16, "muted", 700)
    for i, model in enumerate(["gpt-5-mini", "gpt-4o"]):
        y = [138, 254][i]
        g.rect(24, y, 912, 28, "tint", 4)
        g.t(32, y + 20, model + "   /   reader", 16, "brand", 700)
        own = summary if i == 0 else read(s / "canonical_gpt4o_full10_chrono_n100_summary.json")
        for j, (name, score, sample, ingest) in enumerate([["SpaceJar", own["overall"]["accuracy_pct"], "Per question · n=" + str(own["n_total"]), "$0 · no LLM"]] + pub[model]):
            yy = y + 55 + j * 31
            for xx, val in zip([32, 337, 468, 730], [name, f"{score:.2f}%", sample, ingest]):
                g.t(xx, yy, val, 17, "ink" if j else "brand", 400 if j else 700)
    g.t(32, 438, f'Local embeddings at ingest. Reader and judge cost ${summary["efficiency"]["total_cost_usd"]:.2f} on 500 questions. No matched cost data.', 16, "muted")
    g.save("s-ingest")

def make_arena():
    g = Chart(652, "04    /    ZEXUEHE / MEMORYARENA      •      170 PAIRED SESSIONS",
              "Peak memory tokens fell in all five cohorts",
              "Task outcomes were mixed. Math and WebShop used more average memory tokens as measured.")
    g.t(32, 119, "A    Task outcomes", 19, "ink", 700)
    g.t(533, 119, "B    Memory tokens vs dense RAG", 19, "ink", 700)
    g.t(32, 147, "SpaceJar first   /   dense RAG second", 16, "muted")
    g.line(508, 99, 508, 522)
    g.rect(534, 137, 19, 10, "brand", 2)
    g.t(561, 147, "Peak", 16, "muted")
    g.dot(642, 142, "ink", 5, True)
    g.t(654, 147, "Average", 16, "muted")
    def x(v): return 788 + v * 3.1
    for v in [-80, -40, 0, 20]:
        g.line(x(v), 184, x(v), 524, "muted" if not v else "grid")
        g.t(x(v), 175, f"{v}%", 14, "muted", 400, "middle")
    for i, (tag, label, metric, delta, test) in enumerate([
        ("group", "Travel", "slots passed", "slot_micro_pct", "slot_mcnemar_p"),
        ("formal_reasoning_math", "Math", "subtask accuracy", "micro_subtask_accuracy_pct", "subtask_mcnemar_p"),
        ("formal_reasoning_phys", "Physics", "paper pass", "overall_average_passrate_pct", "paper_mcnemar_p"),
        ("progressive", "Search", "final accuracy", "accuracy_pct", "mcnemar_p"),
        ("bundled", "WebShop", "mean reward", "avg_reward_llm", "reward_llm_sign_test_p"),
    ]):
        f = next((R / "memoryarena").glob(tag + "*_summary.json"))
        obj = read(f)
        sj = next(k for k in obj["arms"] if k.startswith(("sj_", "spacejar")))
        dense = "memoryarena_dense_rag"
        a, b = [obj["arms"][key] for key in (sj, dense)]
        pv = obj["paired_vs_" + sj][dense][test]
        prob = f"{pv:.3g}".replace("e-07", " × 10⁻⁷") if pv < 1e-5 else f"{pv:.4f}".rstrip("0").rstrip(".")
        prob = ("sign" if i == 4 else "McNemar") + " p=" + prob
        y = 207 + i * 70
        g.line(32, y - 27, 488, y - 27)
        g.t(32, y, label, 18, "ink", 700)
        g.t(144, y, metric, 16, "muted")
        g.t(488, y, prob, 15, "muted", 400, "end")
        if i == 4:
            score = f"{a[delta]:.4f}  /  {b[delta]:.4f}"
            diff = f"{a[delta] - b[delta]:+.3f}"
        else:
            score = f"{a[delta]:.2f}%  /  {b[delta]:.2f}%"
            d = [
                100 * (a["slot_micro_passed"] - b["slot_micro_passed"]) / a["slot_micro_total"] if not i else 0,
                100 * (a["subtask_correct"] - b["subtask_correct"]) / a["total_subtasks"] if i == 1 else 0,
                0,
                0,
            ][i]
            diff = f"{d:+.2f} pp" if d else ("1/30 each" if i == 3 else "15/20 each")
        g.t(32, y + 26, score, 18)
        g.t(488, y + 26, diff, 17, "warn" if i == 4 else "brand" if i < 2 else "ink", 700, "end")
        raw = rows(f.with_name(f.name.replace("_summary.json", "_results_public.jsonl")))
        def pair(arm):
            stats = [r if tag.startswith("formal") else r["memory_stats"] for r in raw if r["arm"] == arm]
            return max(r["max_memory_tokens"] for r in stats), round(statistics.mean(r["avg_memory_tokens"] for r in stats), 2)
        u, v = pair(sj), pair(dense)
        for k, vals in [(a, u), (b, v)]:
            assert vals == (k.get("max_memory_tokens", k.get("max_memory_length_tokens")), k.get("avg_memory_tokens", k.get("average_memory_length_tokens")))
        peak, avg = [100 * (s1 / s2 - 1) for s1, s2 in zip(u, v)]
        assert peak < 0
        g.rect(x(peak), y - 11, x(0) - x(peak), 12, "brand", 2)
        g.t(929, y + 1, f"{peak:+.1f}%", 16, "brand", 700, "end")
        g.dot(x(avg), y + 18, "ink", 5, True)
        g.t(929, y + 24, f"{avg:+.1f}%" + ("*" if i >= 3 else ""), 16, "ink", 400, "end")
    g.line(32, 537, 928, 537)
    for i, line in enumerate([
        "Math and Physics used v0.4.2 on full splits. Travel, Search and WebShop used v0.4.3 on subsets.",
        "* Empty first turns count only for dense RAG in Search and WebShop averages.",
        "Tests use the row’s paired units. Steps within a session may be correlated. No pooled score.",
    ]):
        g.t(32, 565 + i * 29, line, 16, "muted")
    g.save("arena-pairs")

def make_matrix():
    g = Chart(676, "05    /    SYSTEM TESTS      •      HISTORICAL REPORT      /      MULTIPLE REVISIONS",
              "Seven passes and one caveat in the adapter tests",
              "Nine self-hosted systems tested under SpaceJar’s capability protocol at revision 6dd0c8b2. The bottom row is a separate set of measurements.")
    g.t(32, 110, "SpaceJar 0.2.0 · 6dd0c8b2   |   P pass   C caveat   F failed test   – unsupported by adapter", 15, "muted")
    for i, lab in enumerate(["Lineage", "As-of", "Citations", "Retract", "Read back", "Replay", "Isolation", "Crash"]):
        g.t(244 + i * 89, 152, lab, 15, "muted", 700, "middle")
    for j, name in enumerate(["SpaceJar", "OpenSearch", "Qdrant", "SQLite FTS5", "Mem0", "Graphiti", "Cognee", "Letta", "MemoryCore"]):
        y = 183 + j * 34
        g.t(32, y + 6, name, 17, "brand" if j == 0 else "ink", 700 if j == 0 else 400)
        for i, col in enumerate(matrix):
            cell = col[j]
            x = 244 + i * 89
            g.rect(x - 40, y - 14, 80, 28, {"PASS": "tint", "CAVEAT": "amber"}.get(cell, "panel"), 4)
            g.t(x, y + 6, {"PASS": "P", "FAIL": "F", "UNSUP": "–", "CAVEAT": "C"}[cell], 16,
                {"PASS": "brand", "CAVEAT": "warn", "FAIL": "ink"}.get(cell, "muted"), 700, "middle")
    g.t(32, 501, "C8 covered flushed writes after process termination. The fault tests below were separate.", 16, "muted")
    g.line(32, 524, 928, 524)
    for i, (value, title, subtitle, rev) in enumerate([
        ("11.08 ms", "Warm server p50", "100k × 1,536 exact scan", "a666759d   ·   20 queries"),
        ("18/18  +  22/22", "KVM cuts + LazyFS cases", "Single node, simulated faults", "96e9db4e"),
        ("3,011 B", "Two MCP tools", "Agent schema, as reported", "v0.4.2 and v0.4.3"),
    ]):
        x = 32 + 305 * i
        g.t(x, 568, value, 26, "brand", 700)
        g.t(x, 596, title, 17, "ink", 700)
        g.t(x, 621, subtitle, 16, "muted")
        g.t(x, 646, rev, 15, "muted")
    g.save("system-tests")

for theme, colors in {
    "light": ["#ffffff", "#172335", "#47586e", "#00695f", "#d5f3ed", "#dde4ec", "#f1f5f9", "#934500", "#ffedd4"],
    "dark": ["#101822", "#f1f6fc", "#b0bfd0", "#53dfc7", "#163c3b", "#324152", "#1c2938", "#ffb571", "#442d1c"],
}.items():
    p = dict(zip("bg ink muted brand tint grid panel warn amber".split(), colors))
    for draw in [make_radar, make_frontier, make_categories, make_strip, make_arena, make_matrix]:
        draw()
print("Checked 12 SVGs." if args.check else "Generated 12 SVGs.")

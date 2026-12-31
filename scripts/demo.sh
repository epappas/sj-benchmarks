#!/usr/bin/env bash
# 60-second interactive SpaceJar v0.4.3 demo (zero daemon, zero API keys).
# Demonstrates: local store init -> SHA-256 cited remember -> atomic retraction
# -> latest recall with full lineage -> as-of snapshot time travel.
#
# Usage:
#   ./scripts/demo.sh [--sjctl PATH] [--keep DIR] [--verify-mcp] [--raw]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCHEMA="$REPO_ROOT/examples/quickstart/schema.json"
RELEASE_TAG="v0.4.3"
ASSET_NAME="sj-0.4.3-x86_64-unknown-linux-gnu"
BASE_URL="https://github.com/epappas/sj-benchmarks/releases/download/$RELEASE_TAG"

SJCTL_BIN=""
KEEP_DIR=""
VERIFY_MCP=0
SHOW_RAW=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --sjctl) SJCTL_BIN="$2"; shift 2 ;;
    --keep) KEEP_DIR="$2"; shift 2 ;;
    --verify-mcp) VERIFY_MCP=1; shift ;;
    --raw) SHOW_RAW=1; shift ;;
    -h|--help)
      sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

if [[ -t 1 ]]; then
  B=$'\033[1m'; C=$'\033[36m'; G=$'\033[32m'; D=$'\033[2m'; Y=$'\033[33m'; R=$'\033[0m'
else
  B=""; C=""; G=""; D=""; Y=""; R=""
fi

step() { printf "\n${B}${C}▸ %s${R}\n" "$1"; }

# 1. Locate or download+verify shipped v0.4.3 sjctl binary (cached across runs)
if [[ -z "$SJCTL_BIN" ]]; then
  CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/spacejar/$RELEASE_TAG"
  if [[ -x "$CACHE_DIR/$ASSET_NAME/sjctl" ]]; then
    SJCTL_BIN="$CACHE_DIR/$ASSET_NAME/sjctl"
  elif command -v sjctl >/dev/null 2>&1; then
    SJCTL_BIN="$(command -v sjctl)"
  else
    arch="$(uname -m)"
    if [[ "$(uname -s)" != "Linux" || "$arch" != "x86_64" ]]; then
      echo "Auto-download ships Linux x86_64 CPU binaries. Pass --sjctl /path/to/sjctl on $(uname -s)/$arch." >&2
      exit 1
    fi
    step "Downloading & verifying SpaceJar $RELEASE_TAG ($ASSET_NAME)"
    mkdir -p "$CACHE_DIR"
    (
      cd "$CACHE_DIR"
      curl -fsSLO "$BASE_URL/$ASSET_NAME.tar.gz"
      curl -fsSLO "$BASE_URL/SHA256SUMS"
      sha256sum -c SHA256SUMS
      tar -xzf "$ASSET_NAME.tar.gz"
    )
    SJCTL_BIN="$CACHE_DIR/$ASSET_NAME/sjctl"
  fi
fi

if [[ -n "$KEEP_DIR" ]]; then
  mkdir -p "$KEEP_DIR"
  WORK_DIR="$(cd "$KEEP_DIR" && pwd)"
else
  WORK_DIR="$(mktemp -d)"
  trap 'rm -rf "$WORK_DIR"' EXIT
fi

export SJ_STATE="$WORK_DIR/store"
if [[ -e "$SJ_STATE" ]]; then
  echo "Store already exists at $SJ_STATE — choose an empty --keep directory." >&2
  exit 1
fi

step "1. Initialize a local Format-3 store (one directory, zero daemon)"
"$SJCTL_BIN" init --schema "$SCHEMA" >/dev/null
printf "  ${G}✓${R} Ready at ${D}%s${R}\n" "$SJ_STATE"

step "2. Remember a fact with its exact verbatim source quote"
"$SJCTL_BIN" remember \
  --subject "Acme Corp" --subject-type Customer \
  --predicate delivery_address \
  --value "100 Harbor Way, Boston" \
  --quote "Customer confirmed delivery address: 100 Harbor Way, Boston." \
  --source-label "ticket-1042.txt" > "$WORK_DIR/v1.json"

CLAIM_V1="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["claimId"])' "$WORK_DIR/v1.json")"
SNAP_V1="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["snapshot"])' "$WORK_DIR/v1.json")"
printf "  ${G}✓${R} Stored: ${B}Acme Corp${R} · delivery_address = \"100 Harbor Way, Boston\"\n"
printf "  ${D}  claim=%s  snapshot=%s…${R}\n" "$CLAIM_V1" "${SNAP_V1:0:18}"

step "3. Correct the fact (atomically retracts v1 with reason + new source quote)"
"$SJCTL_BIN" remember \
  --subject "Acme Corp" \
  --predicate delivery_address \
  --value "42 Canal St, Austin" \
  --quote "Moving HQ: ship all future orders to 42 Canal St, Austin." \
  --source-label "email-2026-06.txt" \
  --replaces "$CLAIM_V1" \
  --reason "Customer relocated headquarters" > "$WORK_DIR/v2.json"

SNAP_V2="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["snapshot"])' "$WORK_DIR/v2.json")"
printf "  ${G}✓${R} Updated: ${B}Acme Corp${R} · delivery_address = \"42 Canal St, Austin\"\n"
printf "  ${D}  retracted=%s  snapshot=%s…${R}\n" "$CLAIM_V1" "${SNAP_V2:0:18}"

render_recall() {
  python3 - "$1" "$2" "$3" "$B" "$G" "$Y" "$D" "$R" <<'PY'
import json, sys

doc = json.load(open(sys.argv[1]))
expected_standing, expected_retracted = sys.argv[2], sys.argv[3]
B, G, Y, D, R = sys.argv[4:9]

res = doc["results"][0]
ev_map = doc["evidence"]
assert res["claims"][0]["object"] == expected_standing
if expected_retracted:
    assert res["retracted"][0]["object"] == expected_retracted
else:
    assert res["retracted"] == []

print(f"  {D}(mode={doc['retrievalMode']}, snapshot={doc['snapshot'][:18]}…){R}")
for cl in res["claims"]:
    ev = ev_map[cl["evidenceIds"][0]]
    print(f"  {G}● standing {R} {cl['predicate']} = \"{cl['object']}\"")
    print(f"    {D}quote: \"{ev['quote']}\" [{ev['byteStart']}:{ev['byteEnd']}] sha256:{ev['sourceSha256'][:12]}…{R}")
if res["retracted"]:
    for rc in res["retracted"]:
        ev = ev_map[rc["evidenceIds"][0]]
        print(f"  {Y}○ retracted{R} {rc['predicate']} = \"{rc['object']}\"  ({rc['reason']})")
        print(f"    {D}quote: \"{ev['quote']}\" [{ev['byteStart']}:{ev['byteEnd']}] sha256:{ev['sourceSha256'][:12]}…{R}")
else:
    print(f"  {D}○ retracted: none{R}")
PY
}

step "4. Recall latest truth + full retraction lineage + SHA-256 citations"
"$SJCTL_BIN" recall --query "Acme Corp" > "$WORK_DIR/latest.json"
render_recall "$WORK_DIR/latest.json" "42 Canal St, Austin" "100 Harbor Way, Boston"

step "5. Time-travel as-of snapshot v1 (before the relocation)"
"$SJCTL_BIN" recall --query "Acme Corp" --snapshot "$SNAP_V1" > "$WORK_DIR/hist.json"
render_recall "$WORK_DIR/hist.json" "100 Harbor Way, Boston" ""

if [[ "$SHOW_RAW" -eq 1 ]]; then
  printf "\n${D}--- Raw latest recall JSON ---${R}\n"
  python3 -m json.tool "$WORK_DIR/latest.json"
fi

if [[ "$VERIFY_MCP" -eq 1 ]]; then
  step "6. Verify 2-tool MCP schema (--toolset agent)"
  printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"demo","version":"1"}}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
    | "$SJCTL_BIN" mcp --toolset agent \
    | python3 -c '
import json, sys
tools = json.loads(list(sys.stdin)[-1])["result"]["tools"]
raw = json.dumps(tools, separators=(",", ":"))
names = [t["name"] for t in tools]
assert names == ["recall", "remember"] and len(raw) == 3011, (names, len(raw))
print(f"  ✓ MCP --toolset agent verified: {names} ({len(raw):,} compact bytes)")
'
fi

printf "\n${G}${B}Done.${R} "
if [[ -n "$KEEP_DIR" ]]; then
  printf "Store kept at %s (try: SJ_STATE=%s %s status)\n" "$SJ_STATE" "$SJ_STATE" "$SJCTL_BIN"
else
  printf "Temporary store cleaned up (pass --keep ./my-demo to explore it interactively).\n"
fi

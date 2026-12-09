#!/usr/bin/env bash
# Build the T2MPFix test FM: generate from spec.py, run DromEd unattended per mission, assemble the FM folder.
#   tools/testmap/build.sh [zone,zone,...]        (default: all zones; the hub is always built)
# Env: T2_TEST_DIR (lanes; DromEd runs in the "dromed" lane), T2_WORKSPACE (default two levels above the repo),
#      TWICE=1 builds twice and compares the hashes (reproducibility check).
# Output (workspace, never the public repo): local/testmap/build/ (sources, DromEd output, wr_dump text) and the FM
# folder local/testmap/t2mpfix_test/ (miss1.mis, miss2.mis, strings/, intrface/, SHA256SUMS).
# The dromed lane: `EDITOR=1 tools/make_lane.sh dromed`, then local/testmap/setup_dromed_lane.sh in the workspace
# (editor key bindings, unstripped DARK.GAM, `edit_script probe.cmd` in DromEd.cfg).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
ws=$(cd "${T2_WORKSPACE:-$root/../..}" && pwd)
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
D=$test/dromed
out=$ws/local/testmap/build
fm=$ws/local/testmap/t2mpfix_test
zones=${1:-}
[ -x "$D/DromEd.exe" ] || { echo "no DromEd lane at $D (see the header of this script)" >&2; exit 1; }
grep -q '^edit_script probe.cmd' "$D/DromEd.cfg" || { echo "$D/DromEd.cfg lacks 'edit_script probe.cmd'" >&2; exit 1; }
cp "$root/tools/win/wins.ps1" "$test/wins.ps1"

dromed_running() { [ -n "$(powershell.exe -NoProfile -Command '(Get-Process DromEd -ErrorAction SilentlyContinue).Id' | tr -d '\r')" ]; }

run_dromed() {   # <cmd file> <timeout s>: DromEd runs probe.cmd from its folder on start (edit_script)
  dromed_running && { echo "DromEd is already running; close it first" >&2; return 1; }
  cp "$1" "$D/probe.cmd"
  (cd "$D" && setsid ./DromEd.exe >/dev/null 2>&1 &)
  local t=0
  sleep 3
  while dromed_running; do
    t=$((t + 2))
    if [ "$t" -ge "$2" ]; then
      echo "DromEd still running after ${2}s (a modal dialog?); its windows:" >&2
      powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w "$test")\\wins.ps1" >&2
      powershell.exe -NoProfile -Command "Stop-Process -Name DromEd" || true
      return 1
    fi
    sleep 2
  done
}

template() {     # a DromEd-made empty mission with the texture families the spec uses
  [ -s "$out/tmpl_tex.mis" ] && return 0
  printf '%s\n' 'new_world' 'set_gamesys dark.gam' 'add_family core_1' 'add_family core_2' 'add_family water' \
    'add_family mine' 'save_mission tm_tmpl.mis' 'quit_game' > "$out/tm_tmpl.cmd"
  rm -f "$D/tm_tmpl.mis"
  run_dromed "$out/tm_tmpl.cmd" 60
  [ -s "$D/tm_tmpl.mis" ] || { echo "template: DromEd wrote no tm_tmpl.mis" >&2; exit 1; }
  cp "$D/tm_tmpl.mis" "$out/tmpl_tex.mis"
}

build_once() {
  python3 -I "$here/gen.py" --template "$out/tmpl_tex.mis" --out "$out" ${zones:+--zones "$zones"} \
    --doc "$root/docs/TESTMAP.md"
  local new=$fm.new             # the last good FM stays until this build succeeds
  rm -rf "$new"; mkdir -p "$new"
  for n in 1 2; do
    for f in "tm${n}_br.mis" "tm${n}_obj.dml" "tm${n}_link.dml"; do cp "$out/$f" "$D/$f"; done
    rm -f "$D/tm${n}.mis" "$D/tm${n}_wr.txt"
    echo "mission $n: DromEd build"
    : > "$D/DromEd.log" 2>/dev/null || true
    if ! run_dromed "$out/tm${n}_build.cmd" "${DROMED_TIMEOUT:-240}"; then
      grep -a -i -E "assert|error" "$D/DromEd.log" | tr -d '\r' >&2 || true; exit 1
    fi
    grep -a -i -E "assert" "$D/DromEd.log" | tr -d '\r' >&2 || true
    [ -s "$D/tm${n}.mis" ] || { echo "mission $n: DromEd wrote no tm${n}.mis" >&2; exit 1; }
    cp "$D/tm${n}.mis" "$out/tm${n}.mis"; cp "$D/tm${n}.mis" "$new/miss${n}.mis"
    [ -e "$D/tm${n}_wr.txt" ] && cp "$D/tm${n}_wr.txt" "$out/"
    # DromEd drops bad DML silently: every spec object and link must be in the saved mission
    python3 -I "$here/gen.py" --check "$out/tm${n}.mis" --mission "$n" ${zones:+--zones "$zones"} >&2 || exit 1
  done
  cp -r "$out/fm/." "$new/"
  (cd "$new" && find . -type f ! -name SHA256SUMS | sort | xargs sha256sum > SHA256SUMS)
  rm -rf "$fm"; mv "$new" "$fm"
}

mkdir -p "$out"
template
build_once
cat "$fm/SHA256SUMS"
if [ "${TWICE:-0}" = 1 ]; then
  cp "$fm/SHA256SUMS" "$out/SHA256SUMS.first"
  build_once >/dev/null
  if cmp -s "$out/SHA256SUMS.first" "$fm/SHA256SUMS"; then echo "reproducible: both builds match"
  else echo "NOT reproducible:"; diff "$out/SHA256SUMS.first" "$fm/SHA256SUMS" || true; fi
fi
echo "FM: $fm"

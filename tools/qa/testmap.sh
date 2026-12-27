#!/usr/bin/env bash
# Test-FM check (the t2mpfix_test FM from tools/testmap/build.sh), host lane only, ~10 min:
#   1. offline: tools/testmap/test_testmap.py, make -C mod test, test_analyze.py, test_lanes.py, test_scripts.py;
#   2. build check: the FM in the workspace matches its SHA256SUMS, both saved missions match the spec (gen.py
#      --check: objects, links, script modules, brushes, positions, checked properties), and zones.json matches the
#      current spec (else: rebuild with build.sh); TESTMAP_MUTANT must be unset;
#   3. game run 1: every mission-1 target of testmap.py (E2 and the teleport work once per game run, so they run
#      once), the exit -> debrief -> mission 2, then mission 2's exit -> the campaign end;
#   4. game runs 2 and 3: the lava targets with damage_fix=0, then with damage_fix=1 (it kills the player).
#   testmap.sh [testmap.py options for run 1, e.g. --shots]
# Env: MODE (lanes.py setup mode, default stock), SKIP_OFFLINE=1, SKIP_LAVA=1, T2_WORKSPACE (default two levels above
# the repo). The game runs ignore the caller's FM, FM_DIR, DAMAGE, MAXP, STEER, LINK, NETSIM, NET_REORDER: they install the FM checked
# above and verify its hash in the lane. Prints one line per target and at the end ALL PASS, FAIL, or, when what ran passed but
# SKIP_… or an option (any but --shots) left something out, PARTIAL with what was left out (exit 0). Each game run ends with a normal
# quit (lanes.py quit_games). Exits 1 if anything fails, including a quit that isn't normal, a crash dump
# from any game run of this script (also one found only when the next setup keeps it) or a failed restore. The host lane
# is always restored at the end (no FM, stock, idle, with none of the caller's FM/DAMAGE/MAXP/STEER/NETSIM…), as after
# any manual run, and checked (no FMs/, no active fm line). Each game run's evidence (T2MPFix.log, telemetry, crash.dmp)
# is kept by lanes.py setup in results/lanes/<time>_host/.
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
root=$(cd ../.. && pwd)
ws=$(cd "${T2_WORKSPACE:-$root/../..}" && pwd)
fm=$ws/local/testmap/t2mpfix_test
zones=$ws/local/testmap/build/zones.json
mode=${MODE:-stock}
fail=0
left_out=()    # what this call leaves out of the whole check
[ "${SKIP_OFFLINE:-0}" != 1 ] || left_out+=("the offline tests")
[ "${SKIP_LAVA:-0}" != 1 ] || left_out+=("the lava runs")
for a in "$@"; do [ "$a" = --shots ] || { left_out+=("what mission 1 has besides: $*"); break; }; done
step() { echo "== $*"; }
result() { if [ "$1" = 0 ]; then echo "PASS $2"; else echo "FAIL $2"; fail=1; fi; }

if [ "${SKIP_OFFLINE:-0}" != 1 ]; then
  step offline tests
  TESTMAP_TEMPLATE=$ws/local/testmap/build/tmpl_tex.mis python3 -I "$root/tools/testmap/test_testmap.py" 2>&1 | tail -1
  result "${PIPESTATUS[0]}" "test_testmap.py"
  make -s -C "$root/mod" test >/dev/null 2>&1; result $? "make -C mod test"
  python3 -I test_analyze.py >/dev/null 2>&1; result $? "test_analyze.py"
  python3 -I test_lanes.py >/dev/null 2>&1; result $? "test_lanes.py"
  python3 -I test_scripts.py >/dev/null 2>&1; result $? "test_scripts.py"
fi

step build check
[ -z "${TESTMAP_MUTANT:-}" ] ||
  { echo "FAIL TESTMAP_MUTANT=$TESTMAP_MUTANT is set: mutation twins are run by hand"; exit 1; }
[ -f "$fm/miss1.mis" ] && [ -f "$zones" ] || { echo "FAIL no built FM in $fm (run tools/testmap/build.sh)"; exit 1; }
(cd "$fm" && sha256sum --quiet -c SHA256SUMS); result $? "FM files match SHA256SUMS"
for n in 1 2; do
  python3 -I "$root/tools/testmap/gen.py" --check "$fm/miss$n.mis" --mission $n >/dev/null; result $? "miss$n.mis holds the spec"
done
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
python3 -I "$root/tools/testmap/gen.py" --template "$ws/local/testmap/build/tmpl_tex.mis" --out "$tmp" >/dev/null &&
  cmp -s "$tmp/zones.json" "$zones"
result $? "zones.json matches spec.py (else rebuild: tools/testmap/build.sh)"
[ "$fail" = 0 ] || { echo "FAIL before the game runs"; exit 1; }

python3 -I lanes.py check_unlocked || exit 1
clean_env() { env -u FM -u FM_DIR -u DAMAGE -u MAXP -u STEER -u LINK -u NETSIM -u NET_REORDER "$@"; }
restore() {   # the host lane as before any run: stock, idle, no FM; returns 1 if that did not work (review T10)
  python3 -I lanes.py kill >/dev/null || { echo "FAIL restore: lanes.py kill"; return 1; }
  clean_env python3 -I lanes.py setup stock host:idle >/dev/null || { echo "FAIL restore: lanes.py setup"; return 1; }
  [ ! -e "$test/host/FMs" ] || { echo "FAIL restore: $test/host/FMs still there"; return 1; }
  ! grep -Eq '^fm [^ ;]+' "$test/host/cam_mod.ini" ||
    { echo "FAIL restore: an active fm line in cam_mod.ini"; return 1; }
}
restored=0
marker=
trap '[ "$restored" = 1 ] || restore; rm -rf "$tmp"; [ -z "$marker" ] || rm -f "$marker"' EXIT
crash_check() {   # <what>: a crash dump of this game run fails it (the next setup keeps it in results/lanes/)
  if [ -f "$test/host/crash.dmp" ]; then result 1 "$1: no crash.dmp (found one)"; fi
}
quit_run() {   # <what>: end this game run with a normal quit
  local q; q=$(python3 -I lanes.py quit_games host); result $? "$1: normal quit ($(tr '\n' ' ' <<< "$q"))"
}
mkdir -p results; marker=$(mktemp -p results .testmap_start.XXXXXX)   # kept crash dumps newer than this are ours
game_run() {   # <DAMAGE>: a fresh game run in the host lane with the FM checked above, in mission 1
  python3 -I lanes.py kill >/dev/null || { echo "FAIL lanes.py kill"; return 1; }
  clean_env DAMAGE=$1 FM=t2mpfix_test FM_DIR="$(dirname "$fm")" \
    python3 -I lanes.py setup "$mode" host:idle >/dev/null || return 1
  python3 -I - "$fm" <<'EOF' || { echo "FAIL the FM in the host lane is not the one checked above"; return 1; }
import sys; sys.path.insert(0, '.')
import lanes
info = lanes.lane_info('host')
sys.exit(0 if info['fm'] == 't2mpfix_test' and info['fm_sha256'] == lanes.fm_sha256(sys.argv[1])[0] else 1)
EOF
  local launched
  launched=$(python3 -I lanes.py launch host) || { echo "FAIL lanes.py launch: $(tr '\n' ' ' <<< "$launched")"; return 1; }
  clean_env DAMAGE=$1 python3 -I lanes.py check_ran "$mode" host:idle || { echo "FAIL the host lane did not run what was asked"; return 1; }
  python3 -I lanes.py host_lobby host >/dev/null
  python3 -I lanes.py start host >/dev/null
  python3 -I lanes.py wait_ingame host 90
}

step "game run 1: mission 1 (all targets but lava), then mission 2"
if game_run 1; then
  python3 -I testmap.py "$zones" "$@"; result $? "mission 1 targets, exit to mission 2"
  python3 -I testmap.py "$zones" --mission 2; result $? "mission 2, campaign end"
  quit_run "game run 1"
else
  result 1 "game run 1: not in the mission"
fi
crash_check "game run 1"

if [ "${SKIP_LAVA:-0}" != 1 ]; then
  for d in 0 1; do
    step "game run $((d + 2)): lava with damage_fix=$d"
    if game_run $d; then
      python3 -I testmap.py "$zones" --lava; result $? "lava, damage_fix=$d"
      quit_run "game run $((d + 2))"
    else
      result 1 "game run $((d + 2)): not in the mission"
    fi
    crash_check "game run $((d + 2))"
  done
fi
step restore the host lane
restore; result $? "host lane restored (stock, idle, no FM)"
restored=1
crashes=$(find results/lanes -name crash.dmp -newer "$marker" 2>/dev/null); rm -f "$marker"
[ -z "$crashes" ]; result $? "no crash dump kept from this script's game runs${crashes:+: $crashes}"
if [ "$fail" != 0 ]; then echo "testmap.sh: FAIL"
elif [ ${#left_out[@]} -gt 0 ]; then echo "testmap.sh: PARTIAL: what ran passed; left out: $(IFS=';'; echo "${left_out[*]}")"
else echo "testmap.sh: ALL PASS"; fi
exit $fail

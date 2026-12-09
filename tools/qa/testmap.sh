#!/usr/bin/env bash
# Test-FM check (the t2mpfix_test FM from tools/testmap/build.sh), host lane only, ~10 min:
#   1. offline: tools/testmap/test_testmap.py, make -C mod test, test_analyze.py;
#   2. build check: the FM in the workspace matches its SHA256SUMS, every spec object, link and script module is in
#      both saved missions (gen.py --check), and zones.json matches the current spec (else: rebuild with build.sh);
#   3. game run 1: every mission-1 target of testmap.py (E2 and the teleport work once per game run, so they run
#      once), the exit -> debrief -> mission 2, then mission 2's exit -> the campaign end;
#   4. game runs 2 and 3: the lava targets with damage_fix=0, then with damage_fix=1 (it kills the player).
#   testmap.sh [testmap.py options for run 1, e.g. --shots]
# Env: MODE (lanes.py setup mode, default stock), SKIP_OFFLINE=1, SKIP_LAVA=1, T2_WORKSPACE (default two levels
# above the repo). Prints one line per target; exits 1 if anything fails. The host lane is always restored at the
# end (no FM, stock, idle), as after any manual run.
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
root=$(cd ../.. && pwd)
ws=$(cd "${T2_WORKSPACE:-$root/../..}" && pwd)
fm=$ws/local/testmap/t2mpfix_test
zones=$ws/local/testmap/build/zones.json
mode=${MODE:-stock}
fail=0
step() { echo "== $*"; }
result() { if [ "$1" = 0 ]; then echo "PASS $2"; else echo "FAIL $2"; fail=1; fi; }

if [ "${SKIP_OFFLINE:-0}" != 1 ]; then
  step offline tests
  TESTMAP_TEMPLATE=$ws/local/testmap/build/tmpl_tex.mis python3 -I "$root/tools/testmap/test_testmap.py" 2>&1 | tail -1
  result "${PIPESTATUS[0]}" "test_testmap.py"
  make -s -C "$root/mod" test >/dev/null 2>&1; result $? "make -C mod test"
  python3 -I test_analyze.py >/dev/null 2>&1; result $? "test_analyze.py"
fi

step build check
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
restore() { python3 -I lanes.py kill >/dev/null; python3 -I lanes.py setup stock host:idle >/dev/null; rm -rf "$tmp"; }
trap restore EXIT
game_run() {   # <DAMAGE>: a fresh game run in the host lane with the FM, in mission 1
  python3 -I lanes.py kill >/dev/null
  DAMAGE=$1 FM=t2mpfix_test python3 -I lanes.py setup "$mode" host:idle >/dev/null || return 1
  python3 -I lanes.py launch host >/dev/null
  python3 -I lanes.py host_lobby host >/dev/null
  python3 -I lanes.py start host >/dev/null
  python3 -I lanes.py wait_ingame host 90
}

step "game run 1: mission 1 (all targets but lava), then mission 2"
if game_run 1; then
  python3 -I testmap.py "$zones" "$@"; result $? "mission 1 targets, exit to mission 2"
  python3 -I testmap.py "$zones" --mission 2 "$@"; result $? "mission 2, campaign end"
else
  result 1 "game run 1: not in the mission"
fi

if [ "${SKIP_LAVA:-0}" != 1 ]; then
  for d in 0 1; do
    step "game run $((d + 2)): lava with damage_fix=$d"
    if game_run $d; then
      python3 -I testmap.py "$zones" --lava "$@"; result $? "lava, damage_fix=$d"
    else
      result 1 "game run $((d + 2)): not in the mission"
    fi
  done
fi
[ "$fail" = 0 ] && echo "testmap.sh: ALL PASS" || echo "testmap.sh: FAIL"
exit $fail

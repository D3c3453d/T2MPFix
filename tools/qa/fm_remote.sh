#!/usr/bin/env bash
# A remote player's avatar on the test FM, per zone target: host = mover (testmap.py --marks on the host lane, the
# zones' own steps), client1 = observer; one game run per mode (E2 and the teleport work once per run).
#   fm_remote.sh <mode>...          modes as lanes.py setup (stock fixed send_only recv_only steer_only), each once
# Env: ZONES (testmap.py --zones, default D,SF,LR,W,E,PT), NETSIM (as run_ab.sh, outages and a lane's own link too, in
# meta.json's and summary.json's "netsim"; the folders get _net<d-j-l[-s]>), NET_REORDER=1 (run_ab.sh: the stress mode
# that reorders messages; the folders get _reorder too), T2_WORKSPACE (default two levels above
# the repo).
# Before any game run: the modes are known, the FM matches its SHA256SUMS and the spec (gen.py --check, zones.json),
# the desktop is unlocked. The game runs ignore the caller's FM, FM_DIR, DAMAGE, MAXP, STEER and LINK (as testmap.sh),
# install the built FM and check its hash and the mode in both lanes, and after launch what ran (lanes.py check_ran:
# ini, DLL hash, the log's active fixes, hooks and netsim). Each run ends with a normal quit (client1, host:
# quit.txt), so the logs have exit lines (and a net run's "netsim delayed" > 0).
# Results: tools/qa/results/<stamp>_fm_<mode>/ with {host,client1}_tel.csv, the logs, meta.json, testmap.json (the
# local judges, each target's mark), testmap.txt, summary.json (analyze.py: host's true path vs client1's avatar,
# a window per target) and, for all measured modes, results/<stamp>_fm_table.md (fm_table.py).
# Exit 1 if NETSIM or NET_REORDER is malformed, a setup, launch or check_ran fails (that ends the mode: no second try, no
# summary.json), the quit fails, a session does not start, testmap.py,
# analyze.py or fm_table.py give no result, a crash
# dump appears (also one kept by a retry's setup) or the restore fails. Local target FAILs are reported in
# testmap.txt and the table but are not fatal (the avatar is measured anyway). Both lanes are restored at the end
# (stock, idle, no FM) and checked.
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
root=$(cd ../.. && pwd)
ws=$(cd "${T2_WORKSPACE:-$root/../..}" && pwd)
fm=$ws/local/testmap/t2mpfix_test
zones=$ws/local/testmap/build/zones.json
sel=${ZONES:-D,SF,LR,W,E,PT}
stamp=$(date +%Y%m%d_%H%M%S)
fail=0
[ $# -gt 0 ] || { echo "usage: fm_remote.sh <mode>..."; exit 1; }
net=${NETSIM:-}
python3 -I lanes.py parse_netsim "$net" "${NET_REORDER:-}" >/dev/null || exit 1
[ "${NET_REORDER:-0}" = 1 ] && reorder=1 || reorder=
tag=${net//[,:]/-}; tag=${tag//[\/@]/_}     # as run_ab.sh
python3 -I lanes.py check_modes "$@" || exit 1
[ -z "${TESTMAP_MUTANT:-}" ] || { echo "FAIL TESTMAP_MUTANT=$TESTMAP_MUTANT is set"; exit 1; }
[ -f "$fm/miss1.mis" ] && [ -f "$zones" ] || { echo "FAIL no built FM in $fm (run tools/testmap/build.sh)"; exit 1; }
(cd "$fm" && sha256sum --quiet -c SHA256SUMS) || { echo "FAIL the FM does not match its SHA256SUMS"; exit 1; }
python3 -I "$root/tools/testmap/gen.py" --check "$fm/miss1.mis" --mission 1 >/dev/null ||
  { echo "FAIL miss1.mis does not hold the spec (gen.py --check; a mutation twin left over?)"; exit 1; }
tmp=$(mktemp -d)
python3 -I "$root/tools/testmap/gen.py" --template "$ws/local/testmap/build/tmpl_tex.mis" --out "$tmp" >/dev/null &&
  cmp -s "$tmp/zones.json" "$zones"
ok=$?; rm -rf "$tmp"
[ $ok = 0 ] || { echo "FAIL zones.json does not match spec.py (rebuild: tools/testmap/build.sh)"; exit 1; }
python3 -I lanes.py check_unlocked || exit 1

clean_env() { env -u FM -u FM_DIR -u DAMAGE -u MAXP -u STEER -u LINK -u NETSIM -u NET_REORDER "$@"; }
run_env() {   # a game run: only the caller's NETSIM and NET_REORDER get through
  clean_env ${net:+NETSIM=$net} ${reorder:+NET_REORDER=1} "$@"
}
restore() {   # both lanes as before any run: stock, idle, no FM; returns 1 if that did not work
  python3 -I lanes.py kill >/dev/null || { echo "FAIL restore: kill"; return 1; }
  clean_env python3 -I lanes.py setup stock host:idle client1:idle >/dev/null ||
    { echo "FAIL restore: setup"; return 1; }
  for l in host client1; do
    [ ! -e "$test/$l/FMs" ] || { echo "FAIL restore: $test/$l/FMs still there"; return 1; }
    ! grep -Eq '^fm [^ ;]+' "$test/$l/cam_mod.ini" || { echo "FAIL restore: active fm line in $l"; return 1; }
  done
}
mkdir -p results
marker=$(mktemp -p results .fm_remote_start.XXXXXX)   # crash dumps kept by a later setup and newer than this are ours
trap 'restore; rm -f "$marker"' EXIT
setup_mode() {   # <mode>: both lanes set up with the built FM; checks the FM hash and the mode in both lanes
  run_env FM=t2mpfix_test FM_DIR="$(dirname "$fm")" \
    python3 -I lanes.py setup "$1" host:idle client1:idle >/dev/null || { echo "FAIL $1: lanes.py setup"; return 1; }
  python3 -I - "$fm" "$1" <<'EOF' || { echo "FAIL $1: the lanes don't hold the built FM in this mode"; return 1; }
import sys; sys.path.insert(0, '.')
import lanes
want = lanes.fm_sha256(sys.argv[1])[0]
info = [lanes.lane_info(l) for l in ('host', 'client1')]
sys.exit(0 if all(i['fm_sha256'] == want and i['mode'] == sys.argv[2] for i in info) else 1)
EOF
}
dirs=()
for mode in "$@"; do
  out=results/${stamp}_fm_${mode}${tag:+_net$tag}${reorder:+_reorder}
  mkdir -p "$out" || { echo "FAIL $mode: mkdir (a NETSIM too long for a folder name?)"; exit 1; }
  started=0      # 1 in game, 0 the session didn't start, -1 no session (its FAIL line is printed)
  for try in 1 2; do    # injected menu clicks are occasionally dropped; relaunch once
    [ $try = 1 ] || echo "$mode: retry (the session did not start on try 1)"
    python3 -I lanes.py kill || { echo "FAIL $mode: lanes.py kill"; fail=1; started=-1; break; }
    setup_mode "$mode" || { fail=1; started=-1; break; }
    python3 -I lanes.py meta host client1 "$out/meta.json"
    launched=$(python3 -I lanes.py launch host client1) ||
      { echo "FAIL $mode: lanes.py launch: $(tr '\n' ' ' <<< "$launched")"; fail=1; started=-1; break; }
    run_env python3 -I lanes.py check_ran "$mode" host:idle client1:idle > "$out/ran.txt" ||
      { echo "FAIL $mode: a lane did not run what was asked: $(grep FAIL "$out/ran.txt" | tr '\n' ' ')"; fail=1; started=-1; break; }
    python3 -I lanes.py start_session host client1 >/dev/null
    if python3 -I lanes.py wait_ingame host client1 90; then started=1; break; fi
    python3 -I lanes.py shot host "${stamp}_fm_${mode}_nostart${try}_host" >/dev/null
    python3 -I lanes.py shot client1 "${stamp}_fm_${mode}_nostart${try}_client1" >/dev/null
  done
  [ $started = 0 ] && { echo "FAIL $mode: session did not start"; fail=1; }
  if [ $started != 1 ]; then python3 -I lanes.py kill; continue; fi    # end a game that did start
  sleep 3   # both players settle at the spawn before the first place
  python3 -I testmap.py "$zones" --lane host --zones "$sel" --marks | tee "$out/testmap.txt"
  tm=$(tail -1 "$out/testmap.txt" | sed -n 's/.*targets pass; //p')
  [ -n "$tm" ] && [ -f "$tm" ] && cp "$tm" "$out/testmap.json" || { echo "FAIL $mode: no testmap result"; fail=1; }
  sleep 2   # the last window gets its rest frames, and the telemetry its last flush
  # a normal quit, so the logs end with the fixes' exit counters and the DLL's exit line; kill leftovers
  python3 -I lanes.py quit_games client1 host > "$out/quit.txt" ||
    { echo "FAIL $mode: normal quit: $(tr '\n' ' ' < "$out/quit.txt")"; fail=1; }
  python3 -I lanes.py kill || { echo "FAIL $mode: lanes.py kill"; fail=1; }
  for l in host client1; do
    cp "$test/$l/T2MPFix_tel.csv" "$out/${l}_tel.csv" || fail=1
    cp "$test/$l/T2MPFix.log" "$out/${l}_T2MPFix.log" || fail=1
    if [ -f "$test/$l/crash.dmp" ]; then
      echo "FAIL $mode: $l CRASHED"; cp "$test/$l/crash.dmp" "$out/${l}_crash.dmp"; fail=1
    fi
  done
  python3 -I analyze.py "$out/host_tel.csv" "$out/client1_tel.csv" --json "$out/summary.json" \
    --meta "$out/meta.json" >/dev/null || { echo "FAIL $mode: analyze.py"; fail=1; }
  [ -f "$out/testmap.json" ] && [ -f "$out/summary.json" ] && dirs+=("$out")
done
if [ ${#dirs[@]} -gt 0 ]; then
  python3 -I fm_table.py "${dirs[@]}" --md "results/${stamp}_fm_table.md" || { echo "FAIL fm_table.py"; fail=1; }
fi
trap - EXIT
restore || fail=1
python3 -I lanes.py crashes "$marker" || { echo "FAIL crash dump(s) from this script's game runs"; fail=1; }
rm -f "$marker"
[ $fail = 0 ] && echo "fm_remote.sh: done" || echo "fm_remote.sh: FAIL"
exit $fail

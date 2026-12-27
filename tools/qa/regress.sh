#!/usr/bin/env bash
# Full regression on the current build. Prints one PASS/FAIL line per scenario, a line per failed bar and the
# report-only values (known defects) with their reason. The bars, per scenario and each with its derivation: bars.py.
#   stock (control, the steer function not hooked): must show the bug (path_dev and freeze)
#   fixed (localhost, 60/30/2, 150/75/10): on the path, no jump or freeze, every frame steered by recv_fix, stops in place
#   mixed (sender without T2MPFix; the observer's steer_fix):  path_dev_max < 4 (stock: p95 ~7, max 7.7-17.7)
#   send_only / recv_only (one half of the avatar fix on both machines): each half works on its own
#   steer_only: the stock sender's avatar is pulled toward the prediction
#   every scenario: >= 60 s, no warning, the avatar missing < 0.5 s in all and never 200 ms at once, its path length,
#     heading, rests and (localhost) mode
#   normal quit: every run ends with `cmd quit_game` on both games; each log's exit line must say "process
#     exit" (the DLL stayed loaded until the process ended: no unload under live hooks, no crash at exit), a net run's
#     "netsim delayed N" N > 0, and each run's quit.txt must show both games quit (lanes.py check_quits)
#   every run: run_ab.sh exits 0 (setup, launch, what ran: lanes.py check_ran, quit, analyze); its FAIL and retry lines
#     are printed; any crash dump newer than the start fails, also one kept in results/lanes/ by a retry's setup
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
unset BOT MOVER NETSIM NET_REORDER STEER LINK FM FM_DIR MAXP DAMAGE KEEP   # the caller's settings would change the scenarios (and the folder names)
python3 -I lanes.py check_unlocked || exit 1
sha=$(sha256sum ../../mod/build/dinput.dll | cut -c1-16)
echo "build dinput.dll sha256 $sha"
fail=0
mkdir -p results; marker=$(mktemp -p results .regress_start.XXXXXX)   # crash dumps newer than this belong to this run
trap 'rm -f "$marker"' EXIT
check() { # scenario name json: the scenario's bars (bars.py: every metric, each with its derivation)
  python3 -I bars.py "$1" "$3" "$2" || fail=1
}
latest() {   # <mode>_<mover>[_net…]: this regress's own run folder; none if that run gave no result (never an older one)
  local d; d=$(find results -maxdepth 1 -name "*_$1" -newer "$marker" | sort | tail -1); echo "${d:-results/no_run_of_$1}"
}
ab() {   # run_ab.sh arguments: its output goes to results/<stamp>_regress_run_ab.txt; its FAIL and retry lines are printed
  local log=results/$(date +%Y%m%d_%H%M%S)_regress_run_ab.txt
  ./run_ab.sh "$@" > "$log" 2>&1 || { echo "FAIL run_ab.sh $* (exit 1; $log)"; fail=1; }
  grep -E '^FAIL|retry' "$log" | sed 's/^/  /'
}

ab 70 stock fixed
check stock "stock localhost (control)" "$(latest stock_client1)/summary.json"
check fixed "fixed localhost" "$(latest fixed_client1)/summary.json"
NETSIM=60,30,2 ab 70 fixed
check fixed_net60 "fixed 60+-30ms 2% loss" "$(latest fixed_client1_net60-30-2)/summary.json"
NETSIM=150,75,10,7 ab 70 fixed
check fixed_net150 "fixed 150+-75ms 10% loss" "$(latest fixed_client1_net150-75-10-7)/summary.json"
ab 70 send_only recv_only steer_only
check send_only "send_fix only" "$(latest send_only_client1)/summary.json"
check recv_only "recv_fix only" "$(latest recv_only_client1)/summary.json"
check steer_only "steer_fix only" "$(latest steer_only_client1)/summary.json"

# mixed: the moving player runs stock (no T2MPFix), the observer runs T2MPFix
mixed() {
  python3 -I lanes.py kill || return 1
  python3 -I lanes.py setup fixed host:idle client1:walker:stock >/dev/null || return 1
  python3 -I lanes.py meta host client1 "$out/meta.json"
  local launched
  launched=$(python3 -I lanes.py launch host client1) || { echo "mixed: $launched"; return 1; }
  python3 -I lanes.py check_ran fixed host:idle client1:walker:stock > "$out/ran.txt" || return 1
  python3 -I lanes.py start_session host client1 >/dev/null
  python3 -I lanes.py wait_ingame host client1 60 >/dev/null || { echo "mixed: session did not start"; return 1; }
}
out=results/$(date +%Y%m%d_%H%M%S)_mixed; mkdir -p "$out"
if mixed; then
  sleep 70
  python3 -I lanes.py quit_games client1 host > "$out/quit.txt" ||
    { echo "FAIL mixed: normal quit: $(tr '\n' ' ' < "$out/quit.txt")"; fail=1; }
  for l in host client1; do
    cp $test/$l/T2MPFix_tel.csv "$out/${l}_tel.csv" || fail=1
    cp $test/$l/T2MPFix.log "$out/${l}_T2MPFix.log" || fail=1
  done
  python3 -I analyze.py "$out/client1_tel.csv" "$out/host_tel.csv" --json "$out/summary.json" \
    --meta "$out/meta.json" >/dev/null || { echo "FAIL mixed: analyze.py"; fail=1; }
  check mixed "mixed (mover without fix)" "$out/summary.json"
else
  echo "FAIL mixed: setup, launch, check_ran ($(grep FAIL "$out/ran.txt" 2>/dev/null | tr '\n' ' ')) or start"; fail=1
fi
for l in host client1; do
  [ -f $test/$l/crash.dmp ] && echo "CRASH $l" && cp $test/$l/crash.dmp "$out/${l}_crash.dmp" && fail=1
done
python3 -I lanes.py kill || fail=1
python3 -I lanes.py check_quits "$marker" || fail=1
python3 -I lanes.py crashes "$marker" || fail=1
[ $fail = 0 ] && echo "ALL PASS" || echo "SOME FAILED"
exit $fail

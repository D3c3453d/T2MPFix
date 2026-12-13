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
#   normal quit: every run_ab run ends with `cmd quit_game` on both games; each log's exit line must say "process
#     exit" (the DLL stayed loaded until the process ended: no unload under live hooks, no crash at exit)
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
unset BOT MOVER NETSIM STEER   # the caller's run_ab.sh settings would change the scenarios (and the folder names)
python3 -I lanes.py check_unlocked || exit 1
sha=$(sha256sum ../../mod/build/dinput.dll | cut -c1-16)
echo "build dinput.dll sha256 $sha"
fail=0
mkdir -p results; marker=$(mktemp -p results .regress_start.XXXXXX)   # crash dumps newer than this belong to this run
check() { # scenario name json: the scenario's bars (bars.py: every metric, each with its derivation)
  python3 -I bars.py "$1" "$3" "$2" || fail=1
}
latest() { ls -d results/*_"$1" | tail -1; }

./run_ab.sh 70 stock fixed >/dev/null 2>&1
check stock "stock localhost (control)" "$(latest stock_client1)/summary.json"
check fixed "fixed localhost" "$(latest fixed_client1)/summary.json"
NETSIM=60,30,2 ./run_ab.sh 70 fixed >/dev/null 2>&1
check fixed_net60 "fixed 60+-30ms 2% loss" "$(latest fixed_client1_net60-30-2)/summary.json"
NETSIM=150,75,10,7 ./run_ab.sh 70 fixed >/dev/null 2>&1
check fixed_net150 "fixed 150+-75ms 10% loss" "$(latest fixed_client1_net150-75-10-7)/summary.json"
./run_ab.sh 70 send_only recv_only steer_only >/dev/null 2>&1
check send_only "send_fix only" "$(latest send_only_client1)/summary.json"
check recv_only "recv_fix only" "$(latest recv_only_client1)/summary.json"
check steer_only "steer_fix only" "$(latest steer_only_client1)/summary.json"

# mixed: the moving player runs stock (no T2MPFix), the observer runs T2MPFix
python3 -I lanes.py kill
python3 -I lanes.py setup fixed host:idle client1:walker:stock >/dev/null
out=results/$(date +%Y%m%d_%H%M%S)_mixed; mkdir -p "$out"
python3 -I lanes.py meta host client1 "$out/meta.json"
python3 -I lanes.py launch host client1 >/dev/null
python3 -I lanes.py start_session host client1 >/dev/null
python3 -I lanes.py wait_ingame host client1 60 >/dev/null || echo "mixed: session did not start"
python3 -I -c "import time; time.sleep(70)"
for l in host client1; do cp $test/$l/T2MPFix_tel.csv "$out/${l}_tel.csv"; [ -f $test/$l/crash.dmp ] && echo "CRASH $l" && fail=1; done
python3 -I lanes.py kill
python3 -I analyze.py "$out/client1_tel.csv" "$out/host_tel.csv" --json "$out/summary.json" \
  --meta "$out/meta.json" >/dev/null
check mixed "mixed (mover without fix)" "$out/summary.json"
python3 -I - "$marker" <<'EOF' || fail=1
import glob, os, sys
sys.path.insert(0, '.')
import lanes
t = os.path.getmtime(sys.argv[1])
logs = sorted(p for p in glob.glob('results/*/*_T2MPFix.log') if os.path.getmtime(p) > t)
bad = [(p, lanes.exit_state(open(p, errors='replace').read())) for p in logs]
bad = [(p, s) for p, s in bad if s != 'process exit']
runs = [p for p in glob.glob('results/*/summary.json') if os.path.getmtime(p) > t and '_mixed' not in p]
ok = bool(logs) and not bad and len(logs) == 2 * len(runs)   # two logs per run_ab run; the mixed run copies none
print(f"{'PASS' if ok else 'FAIL'} {'normal quit, DLL exit':28s} {len(logs) - len(bad)}/{len(logs)} logs end with 'process exit'"
      f" ({len(runs)} runs)"
      + ''.join(f'\n  {p}: {s}' for p, s in bad))
sys.exit(0 if ok else 1)
EOF
crashes=$(find results -name '*_crash.dmp' -newer "$marker"); rm -f "$marker"
[ -n "$crashes" ] && echo "CRASH: $crashes" && fail=1
[ $fail = 0 ] && echo "ALL PASS" || echo "SOME FAILED"
exit $fail

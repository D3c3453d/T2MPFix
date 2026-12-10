#!/usr/bin/env bash
# A/B test: one moving player (bot), one observer; same session flow for every mode.
#   run_ab.sh <seconds> <mode>...       modes: stock fixed send_only recv_only steer_only
#   env: MOVER=host|client1 (default client1), BOT=<tools/qa/bots/ name> for the mover (default walker), NETSIM
# Results: tools/qa/results/<stamp>_<mode>/{host,client1}_tel.csv, {host,client1}_T2MPFix.log, meta.json (lanes.py
# meta: mode, ini, DLL and FM SHA-256 per lane), summary.json (with that meta) and quit.txt (each run ends with a
# normal quit, client1 then host: `lanes.py quit_games`)
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
secs=$1; shift
mover=${MOVER:-client1}   # which lane runs the moving bot
bot=${BOT:-walker}        # which bot it runs (tools/qa/bots/<bot>.txt)
[ -f "bots/$bot.txt" ] || { echo "no bot bots/$bot.txt"; exit 1; }
stamp=$(date +%Y%m%d_%H%M%S)
for mode in "$@"; do
  out=results/${stamp}_${mode}_${mover}${NETSIM:+_net${NETSIM//,/-}}${STEER:+_steer$STEER}${BOT:+_$BOT}
  mkdir -p "$out"
  python3 -I lanes.py kill
  if [ "$mover" = host ]; then bots="host:$bot client1:idle"; else bots="host:idle client1:$bot"; fi
  started=0
  for try in 1 2; do    # injected menu clicks are occasionally dropped; relaunch once
    python3 -I lanes.py kill
    python3 -I lanes.py setup "$mode" $bots >/dev/null
    python3 -I lanes.py meta host client1 "$out/meta.json"
    python3 -I lanes.py launch host client1 >/dev/null
    python3 -I lanes.py start_session host client1 >/dev/null
    if python3 -I lanes.py wait_ingame host client1 60; then started=1; break; fi
    python3 -I lanes.py shot host "${stamp}_${mode}_nostart${try}_host" >/dev/null
    python3 -I lanes.py shot client1 "${stamp}_${mode}_nostart${try}_client1" >/dev/null
  done
  if [ $started = 0 ]; then echo "$mode: session did not start"; continue; fi
  python3 -I - "$secs" <<'EOF'
import sys, time
time.sleep(float(sys.argv[1]))
EOF
  python3 -I lanes.py shot host "${stamp}_${mode}_host" >/dev/null
  # a normal quit (quit_game), so the logs end with the fixes' exit counters and the DLL's exit line; kill leftovers
  python3 -I lanes.py quit_games client1 host > "$out/quit.txt" || echo "$mode: normal quit FAILED: $(tr '\n' ' ' < "$out/quit.txt")"
  python3 -I lanes.py kill
  for l in host client1; do
    cp $test/$l/T2MPFix_tel.csv "$out/${l}_tel.csv"
    cp $test/$l/T2MPFix.log "$out/${l}_T2MPFix.log"
    [ -f $test/$l/crash.dmp ] && echo "$mode: $l CRASHED" && cp $test/$l/crash.dmp "$out/${l}_crash.dmp"
  done
  if [ "$mover" = host ]; then snd=host; rcv=client1; else snd=client1; rcv=host; fi
  echo "== $mode: $rcv's view of $snd (moving)"
  python3 -I analyze.py "$out/${snd}_tel.csv" "$out/${rcv}_tel.csv" --json "$out/summary.json" --meta "$out/meta.json"
done

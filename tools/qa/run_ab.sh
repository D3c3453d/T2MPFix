#!/usr/bin/env bash
# A/B test: one moving player (bot), one observer; same session flow for every mode.
#   run_ab.sh <seconds> <mode>...       modes: stock fixed send_only recv_only steer_only, each once
#   env: MOVER=host|client1 (default client1), BOT=<tools/qa/bots/ name> for the mover (default walker), NETSIM (lanes.py
#        parse_links: delay,jitter,loss[,seed], outages /burst= /stall= /blackout=, a lane's own link @<lane>=),
#        NET_REORDER=1 (with NETSIM: the stress mode in which messages overtake each other, which the game's transport
#        doesn't do; the folder gets _reorder after _net…, so regress.sh's "latest" can't pick it up)
# Results: tools/qa/results/<stamp>_<mode>/{host,client1}_tel.csv, {host,client1}_T2MPFix.log, meta.json (lanes.py
# meta: mode, ini, DLL and FM SHA-256 per lane), summary.json (with that meta) and quit.txt (each run ends with a
# normal quit, client1 then host: `lanes.py quit_games`)
# Exit 1 (each with a FAIL line) if a mode, NETSIM or NET_REORDER is bad (before any lane is touched), a setup, launch or kill fails, a
# lane didn't run what was asked (lanes.py check_ran: ini, DLL hash, the log's active fixes, hooks and netsim; each of these ends
# that mode: no second try, no summary.json), the session doesn't start, the quit isn't normal (or a net run's exit line says netsim delayed 0), analyze.py fails, or a
# crash dump appears (also one that a retry's setup kept in results/lanes/). A retried start prints "retry".
set -uo pipefail
test=${T2_TEST_DIR:?set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path}
cd "$(dirname "$0")"
secs=${1:-}
[[ $secs =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "FAIL seconds '$secs': run_ab.sh <seconds> <mode>..."; exit 1; }
shift
mover=${MOVER:-client1}   # which lane runs the moving bot
bot=${BOT:-walker}        # which bot it runs (tools/qa/bots/<bot>.txt)
[ -f "bots/$bot.txt" ] || { echo "no bot bots/$bot.txt"; exit 1; }
python3 -I lanes.py check_modes "$@" || exit 1
python3 -I lanes.py parse_netsim "${NETSIM:-}" "${NET_REORDER:-}" >/dev/null || exit 1
[ "${NET_REORDER:-0}" = 1 ] && reorder=_reorder || reorder=
tag=${NETSIM:-}; tag=${tag//[,:]/-}; tag=${tag//[\/@]/_}      # 60,30,2/stall=7000:500:2000 -> 60-30-2_stall=7000-500-2000
stamp=$(date +%Y%m%d_%H%M%S)
fail=0
mkdir -p results; marker=$(mktemp -p results .run_ab_start.XXXXXX)   # crash dumps newer than this are this run's
trap 'rm -f "$marker"' EXIT
for mode in "$@"; do
  out=results/${stamp}_${mode}_${mover}${tag:+_net$tag}${reorder}${STEER:+_steer$STEER}${LINK:+_link$LINK}${BOT:+_$BOT}
  mkdir -p "$out" || { echo "FAIL $mode: mkdir (a NETSIM too long for a folder name?)"; exit 1; }
  if [ "$mover" = host ]; then bots="host:$bot client1:idle"; else bots="host:idle client1:$bot"; fi
  started=0
  for try in 1 2; do    # injected menu clicks are occasionally dropped; relaunch once
    [ $try = 1 ] || echo "$mode: retry (the session did not start on try 1)"
    python3 -I lanes.py kill || { echo "FAIL $mode: lanes.py kill"; fail=1; started=-1; break; }
    python3 -I lanes.py setup "$mode" $bots >/dev/null || { echo "FAIL $mode: lanes.py setup"; fail=1; started=-1; break; }
    python3 -I lanes.py meta host client1 "$out/meta.json"
    launched=$(python3 -I lanes.py launch host client1) ||
      { echo "FAIL $mode: lanes.py launch: $(tr '\n' ' ' <<< "$launched")"; fail=1; started=-1; break; }
    python3 -I lanes.py check_ran "$mode" $bots > "$out/ran.txt" ||
      { echo "FAIL $mode: a lane did not run what was asked: $(grep FAIL "$out/ran.txt" | tr '\n' ' ')"; fail=1; started=-1; break; }
    python3 -I lanes.py start_session host client1 >/dev/null
    if python3 -I lanes.py wait_ingame host client1 60; then started=1; break; fi
    python3 -I lanes.py shot host "${stamp}_${mode}_nostart${try}_host" >/dev/null
    python3 -I lanes.py shot client1 "${stamp}_${mode}_nostart${try}_client1" >/dev/null
  done
  [ $started = 0 ] && { echo "FAIL $mode: session did not start"; fail=1; }
  if [ $started != 1 ]; then python3 -I lanes.py kill; continue; fi    # end a game that did start
  sleep "$secs"
  python3 -I lanes.py shot host "${stamp}_${mode}_host" >/dev/null
  # a normal quit (quit_game), so the logs end with the fixes' exit counters and the DLL's exit line; kill leftovers
  python3 -I lanes.py quit_games client1 host > "$out/quit.txt" ||
    { echo "FAIL $mode: normal quit: $(tr '\n' ' ' < "$out/quit.txt")"; fail=1; }
  python3 -I lanes.py kill || { echo "FAIL $mode: lanes.py kill"; fail=1; }
  for l in host client1; do
    cp $test/$l/T2MPFix_tel.csv "$out/${l}_tel.csv" || fail=1
    cp $test/$l/T2MPFix.log "$out/${l}_T2MPFix.log" || fail=1
    if [ -f $test/$l/crash.dmp ]; then echo "FAIL $mode: $l CRASHED"; cp $test/$l/crash.dmp "$out/${l}_crash.dmp"; fail=1; fi
  done
  if [ "$mover" = host ]; then snd=host; rcv=client1; else snd=client1; rcv=host; fi
  echo "== $mode: $rcv's view of $snd (moving)"
  python3 -I analyze.py "$out/${snd}_tel.csv" "$out/${rcv}_tel.csv" --json "$out/summary.json" --meta "$out/meta.json" ||
    { echo "FAIL $mode: analyze.py"; fail=1; }
done
python3 -I lanes.py crashes "$marker" || { echo "FAIL crash dump(s) from this script's game runs"; fail=1; }
exit $fail

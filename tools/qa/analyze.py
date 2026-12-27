"""Compare a player's true path (L lines on their machine) with how the other machine showed them
(R lines for the ghost of that player). Both machines run on one PC, so the QPC timestamps share a clock.

  python3 -I analyze.py <sender T2MPFix_tel.csv> <receiver T2MPFix_tel.csv> [--window LABEL[,LABEL…]] [--json out.json]
                        [--meta lanes.json]   (lanes.py meta output, stored in the result as 'meta')

Window: from 2 s after both games are in the mission (the sender's first L row, the receiver's own first L row) to the
end of either's telemetry (the sender's last L row, the receiver's last row of any type). The ghost's own rows don't
bound it: an avatar that appears late or vanishes is missing (avatar_missing_ms), not a shorter run.

Metrics (units are Dark units, roughly 1 ft; times in ms):
  path_dev     distance from the displayed avatar to the nearest point of the true path in the
               window [t - 1500 ms, t + 100 ms]. Lag alone does not count; passing through walls,
               floating, sinking and being stuck off the path does. It cannot see an avatar that
               freezes and catches up along its path (see freeze/speed_err) nor a constant offset
               (see offset_warning). Measured on R.after, which the receiver reads right after recv_fix
               wrote the position; path_dev_before_p95/max is the same on R.before, one engine frame later
               (which of the two the player sees is Unknown; report it, bar on R.after).
               path_dev_max_no_jump is the largest outside the windows marked "jump" (the whole run's without marks):
               DLLs before refine item 5cb crossed a jump inside a heartbeat gap straight; the rest must stay on the path.
  path_len_ratio  the avatar's path length (R.after, steps over TELEPORT left out: jumps count those) over the
               sender's (sender_travelled): a shaking avatar is on its path but travels too far; None under 1 unit.
  lag_err      distance to where the player really was at the same moment (lag included).
  lag_ms       along-path lag: t minus the time of the nearest true-path point, on frames where the
               avatar is on the path (path_dev < 1), the true speed there is >= 2 u/s and the truth moved
               on after it (an avatar resting just short of where the player stopped is not lagging). The
               path window ends at t + 100 ms, so an avatar ahead of the truth reads about -100 at most.
  jumps        frames where the displayed avatar moved more than 3 units at once (visible warps).
  freeze       a run of frames where the true player (shifted by the median lag) moves >= 2 u/s but the
               avatar moves less than 10 % of that; freeze_max_ms is the longest, freezes_gt200 counts
               runs >= 200 ms.
  frozen_moving_pct  per frame (refine item 1b fixed this definition; item 5b's metric): of the frames where the
               truth shifted by the median lag moves >= FROZEN_MOVING (4 u/s) over the frame, the percentage where the
               avatar (R.after) moves less than FROZEN_RATIO (20 %) of the truth's step; frozen_moving_frames counts
               the frames it is taken over. Short stutters that freeze_max_ms (one long run) does not show.
  moving_*     recv_fix's mode on the frames where the lag-shifted truth moves (>= MOVING over the frame, as for
               freeze): moving_frames, moving_interpolated / _extrapolated / _held / _single (R's first mode 0..3),
               moving_fallback (the placement fallback). A held frame while the player moves is a stutter.
  extrap_*     the extrapolated ones of those frames (guesses) by the gap between received heartbeats they fall in:
               extrap_gap_max the most in one gap (recv_fix stops guessing after max_extrap_ms), extrap_short_gap all in
               gaps < SHORT_GAP, which the buffer should cover. Their total, moving_extrapolated, depends on how many
               long gaps the run happened to have.
  step         per-frame displacement of the avatar (p50/p95/max) on the frames where it moved at all (zero
               steps are left out).
  speed_err    |avatar speed - true speed| over 100 ms (truth shifted by the median lag), u/s: catch-up
               bursts and stutter show here.
  rest_err     distance avatar - truth on frames where the true player has not moved (> 0.05) for 1 s,
               with only the AvatarZOffset removed (the fitted offset could absorb a wrong resting place).
               Per stop (a run of consecutive rest frames): rest_stops counts them, rest_stops_off those whose
               median rest_err exceeds REST_OFF (the avatar rests in the wrong place, e.g. after a lost "stopped"
               heartbeat: one bad stop is a few hundred rest frames, so p95 alone hides how often it happens),
               rest_stop_err_max the worst stop's median.
  offset       median displayed - true (the engine's AvatarZOffset between the physics origin and the
               avatar model), removed before measuring. offset_warning is set when it leaves the band
               measured from stored runs: |xy| <= 0.4 (1.0 for an avatar recv_fix does not steer on most frames) and z
               within 0.15 of the AvatarZOffset (1.41, or the value measured from matched heartbeats H.z - S.z). A shift along the path looks like lag and
               is absorbed, so only displacements no lag explains (across turns) reach the xy part.
               offset_near = the share of frames within 0.15 of that height, where the true height didn't change for 1.5 s
               (None: hardly any). A stock-steered avatar sits 1.5-4 units low for ~12 s after some jumps, so it is judged by
               that share (>= 0.25) and its z is the median of those frames; one recv_fix steers, or without such frames, by
               its height at the one lag that fits the run best.
  ghost        the receiver's object for the sender: the one whose received heartbeats (H rows) match the
               sender's sent ones (S rows: same seq, same x/y, z + 0..3), else the track closest to the true
               path. Several candidates within half the best score (players standing at one spawn send the
               same seq and x/y) are settled by the closest track and reported as ambiguous.
  hb_*         matched heartbeats: seen ratio (S rows, except the last second's, that arrived as H rows; two
               delivered in one frame log one H row, so it is not a loss rate), one-way delay, and
               hb_gap_moving_max_ms: the most time the sender spent moving (>= 2 u/s) between two received
               heartbeats (or a window edge). r_gap_max_ms: the longest gap between the ghost's R rows, the
               window's edges included; avatar_missing_ms: the sum of those gaps longer than MISSING_GAP (100 ms).
  relobj       S/H flags 0x400 (position relative to the object the player stands on: lift, platform) and
               0x4 (that object changed). Derived from the disassembly, seen in game (session 3). relobj_seconds
               is the receiver's time whose latest heartbeat had 0x400; sends_relobj_per_s the sender's rate then.
  lift_*       (telemetry since refine item 3b: L rows carry the sender's relobj and its world position, R rows the
               receiver's) on the receiver's frames whose ghost is relative to an object (R relobj != 0, a lift):
               lift_desync is |the lift on the receiver - the same lift on the sender at the same moment| (the
               moving terrain runs out of phase between machines); lift_shift_ms the time shift that best matches
               the two while the receiver's lift moves (positive: the receiver's lift shows the sender's lift that
               many ms earlier, it runs behind; a lift at rest dilutes lift_desync_p50, not the shift),
               lift_shift_err the median distance left after it. path_dev_rel is path_dev in the lift's frame on each
               machine (avatar - receiver's lift against L - sender's lift; the nominal AvatarZOffset removed,
               as for rest_err): the avatar's own error, the desync taken out. It splits into target_dev_rel
               (path_dev of the steering target, R.target, which is relative on a lift: wrong when the heartbeat or
               the prediction is) and aim_err_rel (|avatar - the receiver's lift - R.target|: the avatar is not where
               its own steering puts it, e.g. pushed by the receiver's lift). hb_rel_speed_max / hb_rel_vz_max: the largest heartbeat velocity (and its |z|) the
               receiver got while relative. Frames without the sender's lift at that moment are skipped.
               lift_moving_s is the time the sender's own lift moved (>= LIFT_MOVING) under it (its L rows),
               sends_lift_moving_per_s its send rate then (refine item 4: send_fix on moving terrain; None under 0.5 s).
  facing_*     (telemetry since refine item 6: L rows carry the sender's heading and heartbeat mode, R rows the avatar's
               drawn heading, its steering target's heading and the mode the receiver steers it with) headings in
               degrees, on the shortest arc. facing_lag_ms is the lag that best matches the avatar's heading to the
               sender's on the frames where the avatar turns (>= TURNING; the run's lag_ms median if it turns too
               little); facing_err the avatar's heading against the sender's at t - facing_lag_ms; facing_rest_err
               against the sender's heading now, on frames where the sender has neither moved (> 0.05) nor turned
               (> REST_DEG) for 1 s (a lost "stopped" heartbeat shows here; per stop as for rest_err:
               facing_rest_stops, facing_rest_stops_off over FACING_REST_OFF, facing_rest_stop_err_max);
               facing_aim_err the avatar against its own
               steering target. The steer does not set the drawn heading: 0x553c30 turns it toward the target at
               8/s of the difference, 22.5..270 deg/s (Derived), a ~125 ms lag that facing_aim_err and part of
               facing_lag_ms measure.
  mode_*       the heartbeat mode (0 stand, 1 crouch, 2 swim, 3 ladder/rope, 6 jump, 7 dead, 10 mantle; 8, 9, 14 are
               written too, meaning Unknown) the receiver steers the avatar with (its prediction's mode, = the newest
               heartbeat's) against the sender's. Two views: a frame is a mismatch when the avatar's mode is none of
               the sender's modes in [t - 1500 ms, t + 100 ms] (the path_dev window: a mode stuck or wrong for longer
               than that; lag and short episodes do not count): mode_mismatch_frames, mode_mismatch_max_ms (longest
               run), mode_mismatch_pairs {"true->shown": frames} (true = the sender's mode at t - lag_ms median). And
               per change: each time the sender's mode changes to m (mode_changes), the avatar must show m within
               MODE_SHOWN_MS: else it counts in mode_missed / mode_missed_by {m: n}; mode_lag_ms p50/max is the time
               from the sender's change to the avatar's. mode_true_s / mode_shown_s: seconds per mode on each side.
  net_*        (only with the DLL's netsim, refine item 9a: the receiver's D rows, one per heartbeat message of any
               ghost and what became of it: D, t, sim, obj, seq, event (delivered to the engine's handler | dropped |
               flushed: its ghost was removed or changed owner | ignored: it has no ghost), message (full norm terse mini obj rot ai), guaranteed (0|1), ms since it
               arrived, flags (hex, -1: the message carries none)). H rows can't show this: two heartbeats delivered in
               one frame log one H row, and a late one that the engine takes only its mode from never becomes the newest.
               net_delivered / net_dropped / net_flushed count the ghost's rows in the window; net_delivered_per_s the heartbeats that
               arrived per second of it, each once (another delivery of its seq within NET_LATE is a copy), where heartbeats_per_s
               counts the frames in which one or more did (H rows; all there is without netsim); a backlog let go counts where it
               arrives, so a short window can show more than was sent; net_delay_ms p50/max the
               time the delivered ones were held. net_guaranteed_sent: the sender's S rows with flags & GUARANTEED
               (0x805: bit 0 goes as a NormHB, 0x804 as a FullHB, both guaranteed), without the last NET_SETTLE ms of the
               receiver's telemetry and the flushed ones; net_guaranteed_undelivered those whose seq has no delivered row after the send
               (0 says nothing in a window with net_guaranteed_sent 0),
               net_guaranteed_ms_max the longest time from such a send to its delivery. net_out_of_order: delivered
               messages whose seq is not newer than the one delivered before (0 but in the stress mode NET_REORDER=1).
  outages      (refine item 9b: the netsim's bursts, stalls and blackouts, the receiver's N rows: N, t, sim, kind, 1 begins | 0
               is over) per kind: n; moving (the sender travelled >= MOVING u/s over it; the rest is over those); ms_max; step_max the
               avatar's largest step from its start to RECOVER_MAX after its end or the next outage's start (the hop); recover_ms p50/max the time from its
               end until the avatar has been within CAUGHT_DIST of the true path of the last CAUGHT_MS for CAUGHT_FOR ms (it
               includes the link's delay); not_recovered: not before the next one or RECOVER_MAX. Too short a time to tell (< CAUGHT_FOR)
               counts in neither; one that ends inside another counts only in n. The player's own teleports count in step_max.
               Whole run only, not on lifts (world positions). An outage longer than CAUGHT_MS counts for net_guaranteed_*: their
               settling time is NET_SETTLE + the longest one.
  stops_*      (refine item 7b) flag bit 0 (guaranteed, taken even when late) on the three kinds of sends that send_fix could
               take from stock without it (mode changes and a turn's end while moving are not counted), from the sender's S rows: stops_sent the heartbeats with velocity exactly 0 after a moving one, relobj_changes_sent
               those with flag 0x4, turn_stops_sent those of a standing player with turn rate 0 after a turning one;
               *_unguaranteed the ones among them without bit 0. Telemetry before item 7b has no turn rate (turn_stops_*
               None) and prints the velocity with 3 decimals, so a velocity under 0.0005 counts as a stop there.
Teleports: a step of more than TELEPORT (3) units between two of the sender's L rows (a QA place, a teleport trap)
breaks the true path: path_dev and lag_ms never match the avatar onto the line between its ends, and sender_travelled
leaves it out (a place is no travel and can't silence "barely moved"). Not so a mantle's step (refine item 3cb): the engine moves a
mantling player (mode 10 on both rows) in one-frame steps of up to 5.4 up and 2.4 forward; a rise is path, up to MANTLE_RISE and
TELEPORT sideways (not in the lift_* metrics). An avatar that takes such a step in one frame still counts as a jump (jumps_gt3, left
out of path_len_ratio).
Marks: the sender's M rows `mark X` (bots) and `qa cmd mark X` (testmap.py) open a window labelled X that
ends at the next mark. The JSON has a `windows` section with the metrics per label (all spans of a label
together; a freeze across a mark is split between the two windows); --window restricts the top-level
metrics to those labels. The offset and the median lag are
always estimated on the whole run."""
import bisect, json, math, statistics, sys

ZOFF = 1.41            # AvatarZOffset seen in every stored run (H.z - S.z, and the median offset with fixes on)
OFF_XY_MAX = 0.4       # an avatar recv_fix steers (over half the frames): 0.00 in every stored run (101 until 2026-12-15)
OFF_XY_STOCK = 1.0     # a stock-steered one: 75 stored runs <= 0.43, one 0.73 (it cuts corners, which biases the median)
OFF_Z_TOL = 0.15       # stored runs: z 1.35..1.41
OFF_FLAT_MIN = 20      # of ~400 frames: fewer on flat ground (a player who jumps all the time) give no share
OFF_NEAR_MIN = 0.25    # a stock-steered avatar must spend this share of the frames on flat ground within OFF_Z_TOL of the right height:
                       # 130 stored runs 0.40..0.89 (it sits 1.5-4 units low for ~12 s after some jumps, so its median height is no measure)
MOVING = 2.0           # u/s: the true player counts as moving
TELEPORT = 3.0         # a true-path step longer than this between two L rows is a teleport (QA place, teleport trap):
                       # a break in the path, not motion (but a mantle's step up)
MANTLE = 10            # the heartbeat mode while mantling, and the most it lifts the player in one frame (5.4 on a ledge 8 high; 10 is too high)
MANTLE_RISE = 7.5
FLAG_RELOBJ, FLAG_RELOBJ_CHANGED = 0x400, 0x4
FLAG_GUARANTEED, FLAG_NO_TURN_RATE = 0x1, 0x2
TURNING = 50.0         # deg/s over 100 ms: the sender turns (the facing lag is fitted on those frames)
MODE_SHOWN_MS = 1500  # ms: a mode change of the sender not shown on the avatar by then counts as missed
REST_DEG = 0.5         # deg: the sender's heading counts as unchanged (a resting heading does not change at all)
REST_OFF = 0.1         # units: a stop whose median rest_err is above this rests in the wrong place (stored runs with
                       # all fixes: good stops <= 0.07; a lost final "stopped" heartbeat 0.01-0.14 (the player slows
                       # down over ~150 ms and each slower step is sent), the last two lost 0.24, refine item 7)
FACING_REST_OFF = 2.0  # deg: the same for the heading at rest (worst stop in the stored runs 0.23: not visible)
SHORT_GAP = 180        # ms: recv_fix's buffer should cover a heartbeat gap shorter than this at 150+-75 ms (three send intervals of
                       # 60 ms: two lost in a row, or one and jitter). Guessed frames in such gaps, 10 % loss: 0-1 since item 5b, 3-10 before
MISSING_GAP = 100      # ms: a gap in the ghost's R rows (the window's edges included) longer than this counts whole in
                       # avatar_missing_ms (10 frames at the lanes' 100 fps cap; the longest inside the windows of the
                       # 16 regress runs of 2026-12-10: 44 ms)
FROZEN_MOVING = 4.0    # u/s and fraction: frozen_moving_pct (refine item 1b fixed this definition) counts the frames where
GUARANTEED = 0x805     # S flags the sender picks a guaranteed message for (0x554dd2: & 0x804 FullHB, else bit 0 NormHB)
NET_SETTLE = 5000      # ms: a guaranteed heartbeat sent this long before the receiver's telemetry ends must be delivered
CAUGHT_DIST, CAUGHT_MS, CAUGHT_FOR = 1.0, 600, 300     # outages: caught up (150+-75 ms/10 %: lag p95 435 ms, path_dev < 0.5)
RECOVER_MAX = 6000     # ms after an outage
NET_LATE = 60000       # ms: a delivery later than this after the send is another message's
FROZEN_RATIO = 0.2     # the lag-shifted truth moves at least FROZEN_MOVING and the avatar less than FROZEN_RATIO of that


def load(path):
    """L (t, x, y, z), R dicts, H (t, seq, obj, x, y, z, flags, mode, relobj, None, vel),
    S (t, seq, obj, x, y, z, flags, mode, relobj, relobj's world position, vel, turn rate), M (t, text). Telemetry before refine
    item 3b has no relobj, relobj position or velocity: R relobj/relpos and H/S [8:] are then None; before item 6 R
    facing/facing_target/pmode are None (L's heading and mode: load_facing). Older callers use only the leading
    fields. A mantle's step longer than TELEPORT is path (docstring): L gets rows along it."""
    L, R, H, S, M = [], [], [], [], []
    mantling = False
    with open(path, newline='') as f:
        for line in f:
            if not line.endswith('\n'):
                break  # cut off when the game was killed: a shorter number or fewer columns would parse
            p = line.rstrip('\n').split(',')
            k = p[0]
            try:
                if k == 'L':
                    row = (float(p[1]), float(p[4]), float(p[5]), float(p[6]))
                    was, mantling = mantling, len(p) > 12 and p[12].strip() == str(MANTLE)
                    if was and mantling and dist(L[-1][1:3], row[1:3]) <= TELEPORT and 0 < row[3] - L[-1][3] <= MANTLE_RISE:
                        n, a = int(dist(L[-1][1:], row[1:]) / TELEPORT) + 1, L[-1]
                        L += [tuple(x + (y - x) * i / n for x, y in zip(a, row)) for i in range(1, n)]
                    L.append(row)
                elif k == 'R':
                    R.append(dict(t=float(p[1]), obj=int(p[3]), flags=int(p[4], 16),
                                  before=tuple(map(float, p[5:8])), after=tuple(map(float, p[8:11])),
                                  target=tuple(map(float, p[11:14])), fixed=int(p[14]), mode=int(p[15]),
                                  fallback=int(p[17]) if len(p) > 17 else 0,
                                  relobj=int(p[18]) if len(p) > 21 else None,
                                  relpos=tuple(map(float, p[19:22])) if len(p) > 21 else None,
                                  facing=heading(p[22]) if len(p) > 24 else None,
                                  facing_target=heading(p[23]) if len(p) > 24 else None,
                                  pmode=int(p[24]) if len(p) > 24 else None))
                elif k == 'H':
                    ext = (int(p[10]), None, tuple(map(float, p[11:14]))) if len(p) > 13 else (None, None, None)
                    H.append((float(p[1]), int(p[4]), int(p[3]), float(p[5]), float(p[6]), float(p[7]), int(p[8], 16),
                              int(p[9])) + ext)
                elif k == 'S':
                    ext = ((int(p[10]), tuple(map(float, p[11:14])), tuple(map(float, p[14:17]))) if len(p) > 16
                           else (None, None, None)) + (int(p[17]) if len(p) > 17 else None,)
                    S.append((float(p[1]), int(p[4]), int(p[3]), float(p[5]), float(p[6]), float(p[7]), int(p[8], 16),
                              int(p[9])) + ext)
                elif k == 'M':
                    M.append((float(p[1]), ','.join(p[3:])))
            except (ValueError, IndexError):
                pass  # a line cut off when the game was killed
    return L, R, H, S, M


def bit0_metrics(S, inside):
    """The stops_*, relobj_changes_* and turn_stops_* metrics (docstring) of the sender's S rows (load()) inside(t) the
    window; the row before may lie outside it. None where the telemetry lacks the column (or there is no S row)."""
    vel = bool(S) and all(s[10] is not None for s in S)
    rate = vel and all(s[11] is not None for s in S)
    stop, rel, turn = [], [], []
    for a, b in zip([None] + S, S):
        if not inside(b[0]):
            continue
        bare = not b[6] & FLAG_GUARANTEED
        if b[6] & FLAG_RELOBJ_CHANGED:
            rel.append(bare)
        if not vel or a is None or a[2] != b[2] or any(b[10]):
            continue
        if any(a[10]):
            stop.append(bare)
        if rate and not b[6] & FLAG_NO_TURN_RATE and b[11] == 0 and a[11] != 0:
            turn.append(bare)
    return {k: v for name, xs, known in (('stops', stop, vel), ('relobj_changes', rel, vel), ('turn_stops', turn, rate))
            for k, v in ((name + '_sent', len(xs) if known else None), (name + '_unguaranteed', sum(xs) if known else None))}


def load_net(path):
    """The netsim's D rows (refine item 9a; none without netsim): [(t, obj, seq, event, message, guaranteed, held ms,
    flags or None)] in file order."""
    out = []
    with open(path, newline='') as f:
        for line in f:
            p = line.rstrip('\n').split(',')
            if p[0] != 'D':
                continue
            try:
                fl = None if p[9] == '-1' else int(p[9], 16)
                out.append((float(p[1]), int(p[3]), int(p[4]), p[5], p[6], int(p[7]), float(p[8]), fl))
            except (ValueError, IndexError):
                pass  # a line cut off when the game was killed
    return out


def load_outages(path):
    """The netsim's outages (refine item 9b), the receiver's N rows: [(kind, start, end)] by start, end inf for one still on."""
    out, on = [], {}
    with open(path, newline='') as f:
        for line in f:
            p = line.split(',')
            if p[0] != 'N' or len(p) != 5 or not line.endswith('\n'):
                continue
            if p[4].strip() == '1':
                on[p[3]] = float(p[1])
            elif p[3] in on:
                out.append((p[3], on.pop(p[3]), float(p[1])))
    out += [(kind, a, math.inf) for kind, a in on.items()]
    return sorted(out, key=lambda o: o[1])


def outage_metrics(L, Lt, rows, off, outages, t0, t1):
    """The `outages` metrics (docstring) of the outages that start in t0..t1; {} without any."""
    Rt = [r['t'] for r in rows]
    out = {}
    for i, (kind, a, b) in enumerate(outages):
        if not t0 <= a or b > t1:
            continue
        m = out.setdefault(kind, {'n': 0, 'moving': 0, 'ms_max': 0, 'step_max': 0.0, 'recover': [], 'not_recovered': 0})
        m['n'] += 1
        if any(o[1] <= b < o[2] for o in outages):
            continue        # another one goes on: its end counts
        k0, k1 = bisect.bisect_left(Lt, a), bisect.bisect_right(Lt, b)
        way = sum(d for p, q in zip(L[k0:k1], L[k0 + 1:k1]) if (d := dist(p[1:], q[1:])) <= TELEPORT)
        if b <= a or way / (b - a) * 1000 < MOVING:
            continue
        m['moving'] += 1
        m['ms_max'] = max(m['ms_max'], round(b - a))
        until = min([o[1] for o in outages[i + 1:] if o[1] >= b] + [b + RECOVER_MAX, t1])
        since = None
        for j in range(max(1, bisect.bisect_left(Rt, a)), bisect.bisect_right(Rt, until)):
            r = rows[j]
            m['step_max'] = max(m['step_max'], round(dist(r['after'], rows[j - 1]['after']), 2))
            if r['t'] < b or since is not None and r['t'] - since >= CAUGHT_FOR:
                continue
            on = nearest(L, Lt, tuple(r['after'][k] - off[k] for k in range(3)), r['t'], CAUGHT_MS)[0] <= CAUGHT_DIST
            since = (r['t'] if since is None else since) if on else None
        last = Rt[bisect.bisect_right(Rt, until) - 1]
        if since is not None and last - since >= CAUGHT_FOR:
            m['recover'].append(since - b)
        elif since is None and until - b >= CAUGHT_FOR:
            m['not_recovered'] += 1
    for m in out.values():
        rec = m.pop('recover')
        m['recover_ms_p50'], m['recover_ms_max'] = rnd(pct(rec, 0.5), 0), rnd(max(rec, default=float('nan')), 0)
    return out


def net_metrics(S, D, t_end, inside, settle=NET_SETTLE, seconds=None):
    """The net_* metrics (docstring): S the sender's S rows, D the ghost's D rows (load_net) in delivery order, t_end the
    end of the receiver's telemetry, inside(t) the window, seconds its length. {} without D rows (no netsim, or a DLL before item 9a)."""
    if not D:
        return {}
    got, older, last, gone, new = {}, [], None, {}, []
    for d in D:
        if d[3] == 'flushed':
            gone.setdefault(d[2], []).append(d[0])
        if d[3] == 'delivered':
            if d[2] not in got or d[0] - got[d[2]][-1] > NET_LATE:
                new.append(d[0])
            got.setdefault(d[2], []).append(d[0])
            if last is not None and not 0 < (d[2] - last) % 65536 < 32768:
                older.append(d[0])
            last = d[2]
    sent = [s for s in S if s[6] & GUARANTEED and inside(s[0]) and s[0] <= t_end - settle
            and not any(0 <= t - s[0] <= NET_LATE for t in gone.get(s[1], ()))]   # its ghost went first (a player left)
    # at most NET_LATE after the send: the 16-bit seq comes round again after about an hour
    took = [min((t - s[0] for t in got.get(s[1], ()) if 0 <= t - s[0] <= NET_LATE), default=None) for s in sent]
    Dw = [d for d in D if inside(d[0])]
    held = [d[6] for d in Dw if d[3] == 'delivered']
    return {
        'net_delivered': len(held), 'net_delivered_per_s': round(sum(map(inside, new)) / seconds, 2) if seconds else None,
        'net_dropped': sum(d[3] == 'dropped' for d in Dw),
        'net_flushed': sum(d[3] == 'flushed' for d in Dw),
        'net_delay_ms_p50': rnd(pct(held, 0.5), 0), 'net_delay_ms_max': rnd(max(held, default=float('nan')), 0),
        'net_guaranteed_sent': len(sent), 'net_guaranteed_undelivered': sum(x is None for x in took),
        'net_guaranteed_ms_max': rnd(max((x for x in took if x is not None), default=float('nan')), 0),
        'net_out_of_order': sum(inside(t) for t in older),
    }


def own_span(path):
    """(the first L row's time, the last row's time of any type) of a telemetry file: when that game was in the mission
    (its own player's rows) and when its telemetry ends (a quit writes its M row last). The first R row stands in when
    there are no L rows; (None, None) for an empty file."""
    first_l = first_r = last = None
    with open(path, newline='') as f:
        for line in f:
            p = line.split(',', 2)
            try:
                t = float(p[1])
            except (ValueError, IndexError):
                continue
            last = t if last is None else max(last, t)
            if p[0] == 'L' and first_l is None:
                first_l = t
            elif p[0] == 'R' and first_r is None:
                first_r = t
    return (first_l if first_l is not None else first_r), last


def load_lift(path):
    """The sender's lift track from its L rows (since refine item 3b): {relobj: [(t, relobj's world position,
    player's position relative to it)]} for the rows where the player stood on moving terrain."""
    out = {}
    with open(path, newline='') as f:
        for line in f:
            p = line.rstrip('\n').split(',')
            if p[0] != 'L' or len(p) < 11:
                continue
            try:
                t, pos, rel, rp = float(p[1]), tuple(map(float, p[4:7])), int(p[7]), tuple(map(float, p[8:11]))
            except ValueError:
                continue
            if rel:
                out.setdefault(rel, []).append((t, rp, tuple(pos[k] - rp[k] for k in range(3))))
    return out


def heading(text):
    """A telemetry heading (0..65535, the engine's u16 angle) or None for -1 (no position)."""
    h = int(text)
    return None if h < 0 else h % 65536


def ang_diff(a, b):
    """|a - b| in degrees on the shortest arc, headings in 0..65535."""
    d = (a - b) % 65536
    return min(d, 65536 - d) * 360 / 65536


def load_facing(path):
    """The sender's heading and heartbeat mode from its L rows (since refine item 6): [(t, heading or None, mode or
    None)]; [] for older telemetry."""
    out = []
    with open(path, newline='') as f:
        for line in f:
            p = line.rstrip('\n').split(',')
            if p[0] != 'L' or len(p) < 13:
                continue
            try:
                m = int(p[12])
                out.append((float(p[1]), heading(p[11]), None if m < 0 else m))
            except ValueError:
                continue
    return out


class FacingTrack:
    """The sender's heading and mode (load_facing), looked up by time."""
    def __init__(self, rows):
        self.h = sorted((t, h) for t, h, _ in rows if h is not None)
        self.ht = [x[0] for x in self.h]
        self.m = sorted((t, m) for t, _, m in rows if m is not None)
        self.mt = [x[0] for x in self.m]

    def heading_at(self, t):
        """The sender's heading at time t, interpolated on the shortest arc (clamped at the ends); None without rows."""
        if not self.h:
            return None
        i = bisect.bisect_left(self.ht, t)
        if i <= 0:
            return self.h[0][1]
        if i >= len(self.h):
            return self.h[-1][1]
        (ta, a), (tb, b) = self.h[i - 1], self.h[i]
        d = (b - a) % 65536
        if d > 32768:
            d -= 65536
        u = (t - ta) / (tb - ta) if tb > ta else 0
        return (a + d * u) % 65536

    def turn_rate(self, t):
        """deg/s over the 100 ms before t."""
        a, b = self.heading_at(t - 100), self.heading_at(t)
        return None if a is None else ang_diff(a, b) * 10

    def resting(self, t, span=1000):
        """True if the heading stayed within REST_DEG of the heading at t over [t - span, t] (and rows cover it)."""
        if not self.h or self.ht[0] > t - span:
            return False
        here = self.heading_at(t)
        i0, i1 = bisect.bisect_left(self.ht, t - span), bisect.bisect_right(self.ht, t)
        return all(ang_diff(h, here) <= REST_DEG for _, h in self.h[max(0, i0 - 1):i1])

    def mode_at(self, t):
        """The sender's mode at time t (its latest row at or before t), None before the first."""
        i = bisect.bisect_right(self.mt, t) - 1
        return self.m[i][1] if i >= 0 else None

    def modes_in(self, a, b):
        """The sender's modes during [a, b]."""
        i0, i1 = bisect.bisect_right(self.mt, a), bisect.bisect_right(self.mt, b)
        out = {m for _, m in self.m[i0:i1]}
        first = self.mode_at(a)
        if first is not None:
            out.add(first)
        return out


def fit_facing_lag(facing, rows, fallback):
    """The lag (0..1500 ms by 25) at which the avatar's heading best matches the sender's (median error), fitted on
    frames where the avatar turns (>= TURNING over the ~100 ms before; frames picked by the sender's turning would
    favour too short a lag once the lag exceeds about half a turn); ties go to the smaller lag. `fallback` (rounded)
    when fewer than 10 such frames."""
    av = [(r['t'], r['facing']) for r in rows if r.get('facing') is not None]
    avt = [x[0] for x in av]
    def av_rate(i):   # the avatar's own turn rate over the ~100 ms before frame i (deg/s)
        j = bisect.bisect_left(avt, av[i][0] - 100)
        dt = av[i][0] - av[j][0]
        return ang_diff(av[i][1], av[j][1]) / dt * 1000 if dt >= 50 else 0
    fr = [dict(t=t, facing=h) for i, (t, h) in enumerate(av) if av_rate(i) >= TURNING][::3]
    if len(fr) < 10:
        return round(fallback)
    best = None
    for lag in range(0, 1501, 25):
        m = statistics.median(ang_diff(r['facing'], facing.heading_at(r['t'] - lag)) for r in fr)
        if best is None or m < best[1] - 1e-9:
            best = (lag, m)
    return best[0]


LIFT_GAP = 200         # ms: the sender's lift rows further apart than this don't bracket a moment (it left the lift)


class LiftTrack:
    """The sender's lift position and relative path per relobj (load_lift), looked up by time."""
    def __init__(self, track):
        self.rows = {o: sorted(v) for o, v in track.items()}
        self.ts = {o: [x[0] for x in v] for o, v in self.rows.items()}

    def lift_at(self, obj, t):
        """The sender's lift `obj` position at time t, or None if the sender wasn't on it then."""
        ts = self.ts.get(obj)
        if not ts:
            return None
        i = bisect.bisect_left(ts, t)
        rows = self.rows[obj]
        if i < len(ts) and ts[i] == t:
            return rows[i][1]
        if i == 0 or i >= len(ts) or ts[i] - ts[i - 1] > LIFT_GAP:
            return None
        a, b = rows[i - 1], rows[i]
        u = (t - a[0]) / (b[0] - a[0])
        return tuple(a[1][k] + (b[1][k] - a[1][k]) * u for k in range(3))

    def path_dev(self, obj, t, shown):
        """Distance from `shown` (relative to the lift) to the sender's relative path on `obj` in [t - 1500, t + 100],
        or None if the sender wasn't on it then."""
        ts = self.ts.get(obj)
        if not ts:
            return None
        rows = self.rows[obj]
        t0, t1 = t - 1500, t + 100
        i0, i1 = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1)
        pts = [(x[0], x[2]) for x in rows[i0:i1]]
        def cut(i, tc):   # the point at tc on the segment before row i, if that is a piece of the path
            if not 0 < i < len(rows):
                return []
            a, b = rows[i - 1], rows[i]
            if b[0] - a[0] > LIFT_GAP or dist(a[2], b[2]) > TELEPORT:
                return []
            u = (tc - a[0]) / (b[0] - a[0])
            return [(tc, tuple(a[2][k] + (b[2][k] - a[2][k]) * u for k in range(3)))]
        pts = cut(i0, t0) + pts + cut(i1, t1)
        best = dist(shown, pts[0][1]) if pts else None
        for a, b in zip(pts, pts[1:]):
            if b[0] - a[0] > LIFT_GAP or dist(a[1], b[1]) > TELEPORT:
                d = min(dist(shown, a[1]), dist(shown, b[1]))
            else:
                d = seg_dist(shown, a[1], b[1])
            best = min(best, d)
        return best


LIFT_MOVING = 0.5      # u/s: the receiver's lift counts as moving (the shift is fitted on those frames only: a lift at
                       # rest matches any shift that keeps it at rest)


def lift_shift(frames, lift):
    """(shift ms, median distance left) that best matches the receiver's lift to the sender's: receiver(t) against
    sender(t - shift), shift in -3000..3000 ms by 25, on the frames where the receiver's lift moves. Ties go to the
    smallest |shift| (a cycling lift also matches a period away). None if fewer than 10 frames, or fewer than half of
    the moving ones, can be compared."""
    fr = [f for f in frames if f.get('relpos') is not None and f.get('lift_moving')][::3]
    best = None
    for sh in range(-3000, 3001, 25):
        ds = [dist(f['relpos'], q) for f in fr for q in [lift.lift_at(f['relobj'], f['t'] - sh)] if q is not None]
        if len(ds) >= 10 and len(ds) >= len(fr) // 2:
            m = statistics.median(ds)
            if best is None or m < best[1] - 1e-9 or (abs(m - best[1]) <= 1e-9 and abs(sh) < abs(best[0])):
                best = (sh, m)
    return best


dist = math.dist   # built in: with the sums in seg_nearest written out, an all-lift run takes a third of the time


def truth_at(L, Lt, t):
    i = bisect.bisect_left(Lt, t)
    if i <= 0:
        return L[0][1:]
    if i >= len(L):
        return L[-1][1:]
    a, b = L[i - 1], L[i]
    u = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
    return tuple(a[k] + (b[k] - a[k]) * u for k in (1, 2, 3))


def seg_nearest(p, a, b):
    """(distance from p to segment ab, fraction u of the nearest point along ab)."""
    ax, ay, az = a
    dx, dy, dz = b[0] - ax, b[1] - ay, b[2] - az
    den = dx * dx + dy * dy + dz * dz
    if den == 0:
        return dist(p, a), 0
    u = ((p[0] - ax) * dx + (p[1] - ay) * dy + (p[2] - az) * dz) / den
    u = 0.0 if u < 0 else 1.0 if u > 1 else u
    return dist(p, (ax + dx * u, ay + dy * u, az + dz * u)), u


def seg_dist(p, a, b):
    return seg_nearest(p, a, b)[0]


def pct(xs, q):
    if not xs:
        return float('nan')
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def rnd(x, n=3):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, n)


def mark_spans(M, t_end):
    """[(label, t_from, t_to)] from `mark X` / `qa cmd mark X` rows; each span ends at the next mark."""
    marks = []
    for t, text in M:
        for pre in ('mark ', 'qa cmd mark '):
            if text.startswith(pre) and text[len(pre):].strip():
                marks.append((t, text[len(pre):].strip()))
    marks.sort()
    return [(lab, t, marks[i + 1][0] if i + 1 < len(marks) else t_end) for i, (t, lab) in enumerate(marks)]


def match_heartbeats(S, H):
    """Pairs (s, h) of a sent and a received heartbeat: same seq, same x/y, z higher by 0..3 (the AvatarZOffset),
    received 0..5 s after sending; the latest such send (a seq reset gives an older one)."""
    by_seq = {}
    for s in S:
        by_seq.setdefault(s[1], []).append(s)
    pairs = []
    for h in H:
        ok = [s for s in by_seq.get(h[1], ()) if 0 <= h[0] - s[0] <= 5000 and abs(h[3] - s[3]) < 0.02
              and abs(h[4] - s[4]) < 0.02 and 0 <= h[5] - s[5] <= 3]
        if ok:
            pairs.append((max(ok, key=lambda s: s[0]), h))
    return pairs


def pick_ghost(L, Lt, rows, S, H, t0, t1):
    """The receiver's object for the sender, how it was chosen, and the score per candidate."""
    objs = sorted({r['obj'] for r in rows})
    S_w = [s for s in S if t0 - 5000 <= s[0] <= t1]
    scores = {o: len(match_heartbeats(S_w, [h for h in H if h[2] == o and t0 <= h[0] <= t1])) for o in objs}
    def score(o):  # median distance to the true path; fooled when the right ghost stops getting heartbeats
        sample = [r for r in rows if r['obj'] == o][::50]
        return statistics.median(dist(r['after'], truth_at(L, Lt, r['t'])) for r in sample)
    best = max(scores.values(), default=0)
    if S_w and best > 0:
        top = [o for o in objs if scores[o] * 2 > best]  # players standing at one spawn send the same seq and x/y
        if len(top) == 1:
            return top[0], 'heartbeat seq', scores
        return min(top, key=score), 'ambiguous heartbeat seq, closest track', scores
    if len(objs) == 1:
        return objs[0], 'only ghost', scores
    return min(objs, key=score), 'closest track', scores


def nearest(L, Lt, p, t, back=1500):
    """(path_dev, tau): the distance from p to the true path in [t - back, t + 100] (segments between L rows; a
    teleport's segment is skipped) and the time of its nearest point; (nan, None) without a segment."""
    i0 = bisect.bisect_left(Lt, t - back)
    i1 = bisect.bisect_right(Lt, t + 100)
    seg = L[max(0, i0 - 1):min(len(L), i1 + 1)]
    best, tau = float('nan'), None
    for a, b in zip(seg, seg[1:]):
        if dist(a[1:], b[1:]) > TELEPORT:
            continue   # a teleport: the line between its ends is not a path the avatar could be "on"
        d, u = seg_nearest(p, a[1:], b[1:])
        if not d > best:  # on a tie the latest point: a resting truth then reads speed 0 in frame_metrics
            best, tau = d, a[0] + (b[0] - a[0]) * u
    return best, tau


def still(L, Lt, a, b):
    """True if the truth did not move (> 0.05) from time a to time b (a < b): an avatar matched onto the path just
    before a stop rests there, it does not lag (its "lag" would grow with the time since the stop). Under 100 ms it
    can't tell (a player moving at MOVING covers 0.2 in 100 ms, but 0.05 in 25 ms): False."""
    if b - a < 100:
        return False
    end = truth_at(L, Lt, b)
    i = bisect.bisect_right(Lt, b) - 1
    while i >= 0 and Lt[i] >= a:
        if dist(L[i][1:], end) > 0.05:
            return False
        i -= 1
    return dist(truth_at(L, Lt, a), end) <= 0.05


def frame_metrics(L, Lt, rows, off, lag_med=None, zoff=ZOFF, lift=None, facing=None, facing_lag=None):
    """Per-frame values. With lag_med None only path_dev, lag_err, lag_ms and jumps are filled. rest_err is
    measured against the nominal AvatarZOffset (0, 0, zoff), not the fitted offset, which can absorb it. With a
    LiftTrack, frames whose ghost is relative to an object get the lift_* values (docstring). With a FacingTrack and
    facing_lag (ms), frames with the item-6 columns get the facing_* and mode values."""
    Rt = [r['t'] for r in rows]
    out = []
    prev = None
    prev_lift = None   # the previous frame relative to a lift: (t, relobj, its position)
    for i, r in enumerate(rows):
        t = r['t']
        shown = tuple(r['after'][k] - off[k] for k in range(3))
        best, tau = nearest(L, Lt, shown, t)
        f = dict(t=t, path_dev=best, lag_err=dist(shown, truth_at(L, Lt, t)),
                 jump=prev is not None and dist(prev, r['after']) > 3.0, lag_ms=None)
        prev = r['after']
        if tau is not None and best < 1.0:
            v = dist(truth_at(L, Lt, tau), truth_at(L, Lt, tau - 100)) / 0.1
            if v >= MOVING and not still(L, Lt, tau + 100, t):
                f['lag_ms'] = t - tau
        if lag_med is not None:
            tl = t - lag_med
            f['path_dev_before'] = nearest(L, Lt, tuple(r['before'][k] - off[k] for k in range(3)), t)[0]
            f['rf_mode'], f['fallback'] = r['mode'], r['fallback']
            if i:
                dt = t - rows[i - 1]['t']
                step = dist(r['after'], rows[i - 1]['after'])
                true_step = dist(truth_at(L, Lt, tl), truth_at(L, Lt, tl - dt))
                true_v = true_step / dt * 1000 if dt > 0 else 0.0
                f['dt'], f['step'] = dt, step
                f['moving'] = true_v >= MOVING
                f['frozen'] = f['moving'] and step < 0.1 * true_step
                if true_v >= FROZEN_MOVING:
                    f['frozen_moving'] = step < FROZEN_RATIO * true_step
            j = bisect.bisect_left(Rt, t - 100)
            if t - Rt[j] >= 50:  # speed over the last ~100 ms of displayed frames
                span = (t - Rt[j]) / 1000
                v_shown = dist(r['after'], rows[j]['after']) / span
                v_true = dist(truth_at(L, Lt, tl), truth_at(L, Lt, tl - (t - Rt[j]))) / span
                if max(v_shown, v_true) >= MOVING:
                    f['speed_err'] = abs(v_shown - v_true)
            here = truth_at(L, Lt, t)
            k0 = bisect.bisect_left(Lt, t - 1000)
            if k0 > 0 and Lt[0] <= t - 1000 and all(dist(L[k][1:], here) <= 0.05 for k in range(k0 - 1, min(len(L), bisect.bisect_right(Lt, t)))):
                f['rest_err'] = dist((r['after'][0], r['after'][1], r['after'][2] - zoff), here)
        if lift is not None and r.get('relobj'):
            obj, rp = r['relobj'], r['relpos']
            f['relobj'], f['relpos'] = obj, rp
            if prev_lift and prev_lift[1] == obj and 0 < t - prev_lift[0] <= LIFT_GAP:
                f['lift_moving'] = dist(rp, prev_lift[2]) / (t - prev_lift[0]) * 1000 >= LIFT_MOVING
            prev_lift = (t, obj, rp)
            q = lift.lift_at(obj, t)
            if q is not None:
                f['lift_desync'] = dist(rp, q)
            nominal = (0.0, 0.0, zoff)  # not the fitted offset: on a lift-heavy run it could absorb an overshoot
            rel = tuple(r['after'][k] - nominal[k] - rp[k] for k in range(3))
            target = tuple(r['target'][k] - nominal[k] for k in range(3))
            for key, shown_rel in (('path_dev_rel', rel), ('target_dev_rel', target)):
                d = lift.path_dev(obj, t, shown_rel)
                if d is not None:
                    f[key] = d
            f['aim_err_rel'] = dist(rel, target)
        if facing is not None and facing_lag is not None:
            tf = t - facing_lag
            if r.get('facing') is not None and facing.h:
                f['facing_err'] = ang_diff(r['facing'], facing.heading_at(tf))
                if r.get('facing_target') is not None:
                    f['facing_aim_err'] = ang_diff(r['facing'], r['facing_target'])
                if 'rest_err' in f and facing.resting(t):
                    f['facing_rest_err'] = ang_diff(r['facing'], facing.heading_at(t))
            if r.get('pmode') is not None and facing.m and facing.mt[0] <= t - 1500:
                f['mode_shown'], f['mode_true'] = r['pmode'], facing.mode_at(t - lag_med)
                f['mode_ok'] = r['pmode'] in facing.modes_in(t - 1500, t + 100)
        out.append(f)
    return out


def lift_metrics(F, hbs, lift, sends=(), inside=lambda t: True):
    """The lift_* metrics (docstring) of the frames F, received heartbeats hbs and the sender's sends in the window
    (inside); {} without the item-3b columns."""
    if lift is None:
        return {}
    # the sender's own lift moving under it (its L rows): that time, and the sends in it
    segs = [(a[0], b[0]) for rows in lift.rows.values() for a, b in zip(rows, rows[1:])
            if 0 < b[0] - a[0] <= LIFT_GAP and inside(a[0]) and inside(b[0])
            and dist(a[1], b[1]) / (b[0] - a[0]) * 1000 >= LIFT_MOVING]
    moving_s = sum(b - a for a, b in segs) / 1000
    st = sorted(s[0] for s in sends)
    n_moving = sum(bisect.bisect_left(st, b) - bisect.bisect_left(st, a) for a, b in segs)
    LF = [f for f in F if 'relobj' in f]
    def stats(key, n=3):
        xs = [f[key] for f in LF if key in f]
        return {f'{key}_p50': rnd(pct(xs, 0.5), n), f'{key}_p95': rnd(pct(xs, 0.95), n),
                f'{key}_max': rnd(max(xs, default=float('nan')), n), f'{key}_frames': len(xs)}
    out = {'lift_frames': len(LF), 'lift_objs': sorted({f['relobj'] for f in LF}),
           'lift_objs_sender': sorted(lift.rows), 'lift_moving_s': round(moving_s, 1),
           'sends_lift_moving_per_s': round(n_moving / moving_s, 1) if moving_s >= 0.5 else None}
    for key in ('lift_desync', 'path_dev_rel', 'target_dev_rel', 'aim_err_rel'):
        out.update(stats(key))
    sh = lift_shift(LF, lift)
    out['lift_shift_ms'], out['lift_shift_err'] = (sh[0], rnd(sh[1])) if sh else (None, None)
    vel = [h[10] for h in hbs if h[6] & FLAG_RELOBJ and len(h) > 10 and h[10] is not None]
    out['hb_rel_speed_max'] = rnd(max((math.sqrt(sum(x * x for x in v)) for v in vel), default=float('nan')), 2)
    out['hb_rel_vz_max'] = rnd(max((abs(v[2]) for v in vel), default=float('nan')), 2)
    return out


def stop_medians(fr, keep, key):
    """The median of `key` over each run of consecutive kept frames that have it (a stop, for rest_err and
    facing_rest_err), in order."""
    out, cur = [], []
    for f, k in zip(fr, keep):
        if k and key in f:
            cur.append(f[key])
        elif cur:
            out.append(statistics.median(cur)); cur = []
    if cur:
        out.append(statistics.median(cur))
    return out


def facing_metrics(fr, keep, rows, facing, inside, all_rows):
    """The facing_* and mode_* metrics (docstring) of the frames fr where keep is true; {} without the item-6
    columns."""
    if facing is None:
        return {}
    F = [f for f, k in zip(fr, keep) if k]
    def stats(key):
        xs = [f[key] for f in F if key in f]
        return {f'{key}_p50': rnd(pct(xs, 0.5), 1), f'{key}_p95': rnd(pct(xs, 0.95), 1),
                f'{key}_max': rnd(max(xs, default=float('nan')), 1), f'{key}_frames': len(xs)}
    out = {}
    for key in ('facing_err', 'facing_rest_err', 'facing_aim_err'):
        out.update(stats(key))
    stops = stop_medians(fr, keep, 'facing_rest_err')
    out |= {'facing_rest_stops': len(stops), 'facing_rest_stops_off': sum(x > FACING_REST_OFF for x in stops),
            'facing_rest_stop_err_max': rnd(max(stops, default=float('nan')), 1)}
    # mode mismatch runs: consecutive kept frames, broken by a frame outside the window (like the freeze runs)
    runs, cur, pairs_m = [], 0.0, {}
    for f, k in zip(fr, keep):
        if k and f.get('mode_ok') is False:
            cur += f.get('dt', 0.0)
            key = f"{f['mode_true']}->{f['mode_shown']}"
            pairs_m[key] = pairs_m.get(key, 0) + 1
        elif cur:
            runs.append(cur); cur = 0.0
    if cur:
        runs.append(cur)
    # per change of the sender's mode: when (if) the avatar shows the new mode
    Rm = [(r['t'], r['pmode']) for r in all_rows if r.get('pmode') is not None]
    Rmt = [x[0] for x in Rm]
    changes, missed, lags = 0, {}, []
    for a, b in zip(facing.m, facing.m[1:]):
        # only changes inside the window that the avatar's rows cover from the change to MODE_SHOWN_MS after it
        if a[1] == b[1] or not inside(b[0]) or not Rmt or b[0] < Rmt[0] or b[0] + MODE_SHOWN_MS > Rmt[-1]:
            continue
        changes += 1
        i = bisect.bisect_left(Rmt, b[0])
        while i < len(Rm) and Rm[i][0] <= b[0] + MODE_SHOWN_MS and Rm[i][1] != b[1]:
            i += 1
        if i < len(Rm) and Rm[i][0] <= b[0] + MODE_SHOWN_MS:
            lags.append(Rm[i][0] - b[0])
        else:
            missed[str(b[1])] = missed.get(str(b[1]), 0) + 1
    true_s, shown_s = {}, {}
    for a, b in zip(facing.m, facing.m[1:]):
        if inside(a[0]) and inside(b[0]) and b[0] - a[0] < 200:
            true_s[str(a[1])] = true_s.get(str(a[1]), 0.0) + (b[0] - a[0]) / 1000
    for a, b in zip(rows, rows[1:]):
        if a.get('pmode') is not None and inside(a['t']) and inside(b['t']) and b['t'] - a['t'] < 200:
            shown_s[str(a['pmode'])] = shown_s.get(str(a['pmode']), 0.0) + (b['t'] - a['t']) / 1000
    out.update({
        'mode_frames': sum('mode_ok' in f for f in F),
        'mode_mismatch_frames': sum(f.get('mode_ok') is False for f in F),
        'mode_mismatch_max_ms': round(max(runs, default=0.0)),
        'mode_mismatch_pairs': dict(sorted(pairs_m.items())),
        'mode_changes': changes, 'mode_missed': sum(missed.values()),
        'mode_missed_by': dict(sorted(missed.items(), key=lambda kv: int(kv[0]))),
        'mode_lag_ms_p50': rnd(pct(lags, 0.5), 0), 'mode_lag_ms_max': rnd(max(lags, default=float('nan')), 0),
        'mode_true_s': {m: round(x, 1) for m, x in sorted(true_s.items(), key=lambda kv: int(kv[0]))},
        'mode_shown_s': {m: round(x, 1) for m, x in sorted(shown_s.items(), key=lambda kv: int(kv[0]))},
    })
    return out


def window_seconds(t0, t1, spans=None):
    """The length of [t0, t1], or of what spans [(t_from, t_to)] cover of it."""
    return (sum(min(b, t1) - max(a, t0) for a, b in spans if b > t0 and a < t1) if spans is not None else t1 - t0) / 1000


def summarize(fr, L, Lt, rows, H, S, pairs, t0, t1, spans=None, lift=None, facing=None):
    """Metrics over the frames in [t0, t1], or only inside spans [(t_from, t_to)] when given."""
    def inside(t):
        return t0 <= t <= t1 and (spans is None or any(a <= t < b for a, b in spans))
    keep = [inside(f['t']) for f in fr]
    F = [f for f, k in zip(fr, keep) if k]
    if not F:
        return {'error': 'no frames in this window'}
    dur = window_seconds(t0, t1, spans)
    path_dev = [f['path_dev'] for f in F]
    lag_err = [f['lag_err'] for f in F]
    lags = [f['lag_ms'] for f in F if f['lag_ms'] is not None]
    # freeze runs: consecutive kept frames, broken by a frame outside the window
    runs, cur = [], 0.0
    for f, k in zip(fr, keep):
        if k and f.get('frozen'):
            cur += f['dt']
        elif cur:
            runs.append(cur); cur = 0.0
    if cur:
        runs.append(cur)
    steps = [f['step'] for f in F if 'step' in f and f['step'] > 0]
    sp = [f['speed_err'] for f in F if 'speed_err' in f]
    rest = [f['rest_err'] for f in F if 'rest_err' in f]
    stops = stop_medians(fr, keep, 'rest_err')
    Lw = [x for x in L if inside(x[0])]
    travelled = sum(d for a, b in zip(Lw, Lw[1:]) if spans is None or b[0] - a[0] < 200
                    for d in [dist(a[1:], b[1:])] if d <= TELEPORT)   # a place or teleport is no travel
    sends = [s for s in S if inside(s[0])]
    hbs = [h for h in H if inside(h[0])]
    pw = [(s, h) for s, h in pairs if inside(h[0])]
    seen = {(s[0], s[1]) for s, _ in pairs}
    early = [s for s in sends if s[0] <= t1 - 1000]  # the last second's sends may still be on their way
    delays = [h[0] - s[0] for s, h in pw]
    # the spans of this window; pairs of consecutive rows count only inside one span
    clip = [(t0, t1)] if spans is None else [(max(a, t0), min(b, t1)) for a, b in spans if b > t0 and a < t1]
    # moving time of the sender (true speed >= MOVING) up to each L row, to measure gaps by it
    mv = [0.0]
    for a, b in zip(L, L[1:]):
        dt = b[0] - a[0]
        mv.append(mv[-1] + (dt if dt > 0 and dist(a[1:], b[1:]) / dt * 1000 >= MOVING else 0.0))

    def moved_ms(x, y):
        def at(t):
            i = bisect.bisect_right(Lt, t) - 1
            if i < 0: return 0.0
            if i + 1 >= len(L): return mv[-1]
            part = (t - Lt[i]) / (Lt[i + 1] - Lt[i]) if Lt[i + 1] > Lt[i] else 0
            return mv[i] + (mv[i + 1] - mv[i]) * part
        return at(y) - at(x)
    # gaps between received heartbeats (and from the window edges): the sender's moving time inside each; gaps between
    # the ghost's R rows, also from the window's edges (an avatar that appears late or vanishes is missing there)
    gaps, pairs_R, r_gaps = [], [], []
    for a, b in clip:
        ts = [a] + [h[0] for h in hbs if a <= h[0] < b] + [b]
        gaps += [moved_ms(x, y) for x, y in zip(ts, ts[1:])]
        span_rows = [r for r in rows if a <= r['t'] < b or (b == t1 and r['t'] == t1)]
        pairs_R += list(zip(span_rows, span_rows[1:]))
        edges = [a] + [r['t'] for r in span_rows] + [b]
        r_gaps += [y - x for x, y in zip(edges, edges[1:])]
    Rw = [r for r in rows if inside(r['t'])]
    r_gap = max(r_gaps, default=0.0)
    missing = sum(g for g in r_gaps if g > MISSING_GAP)
    # the avatar's path length (steps over TELEPORT are jumps, counted there) against the sender's: a shaking avatar
    av_len = sum(d for a, b in pairs_R for d in [dist(a['after'], b['after'])] if d <= TELEPORT)
    # recv_fix's mode on the frames where the lag-shifted truth moves (MOVING)
    MF = [f for f in F if f.get('moving')]
    # guessed frames per gap between two received heartbeats (the one after the last is open: never short)
    Hb = [h[0] for h in H]
    per_gap = {}
    for f in MF:
        if f['rf_mode'] == 1:
            j = bisect.bisect_right(Hb, f['t'])
            per_gap[j] = per_gap.get(j, 0) + 1
    in_short = sum(n for j, n in per_gap.items() if 0 < j < len(Hb) and Hb[j] - Hb[j - 1] < SHORT_GAP)
    fm4 = [f['frozen_moving'] for f in F if 'frozen_moving' in f]
    pdb = [f['path_dev_before'] for f in F if 'path_dev_before' in f]
    # relobj: the receiver's frames whose latest heartbeat said "relative to an object"
    Ht = [h[0] for h in H]
    rel_s = 0.0
    for a, b in pairs_R:
        j = bisect.bisect_right(Ht, a['t']) - 1
        if j >= 0 and H[j][6] & FLAG_RELOBJ:
            rel_s += (b['t'] - a['t']) / 1000
    sends_rel = sum(1 for s in sends if s[6] & FLAG_RELOBJ)
    return bit0_metrics(S, inside) | lift_metrics(F, hbs, lift, sends, inside) | facing_metrics(fr, keep, Rw, facing, inside, rows) | {
        'seconds': round(dur, 1), 'frames': len(F),
        'sender_travelled': round(travelled, 1),
        'warning': 'sender barely moved: this run proves nothing' if travelled < dur else None,
        'path_dev_p50': rnd(pct(path_dev, 0.5)), 'path_dev_p95': rnd(pct(path_dev, 0.95)),
        'path_dev_max': rnd(max(path_dev)),
        'path_dev_before_p95': rnd(pct(pdb, 0.95)), 'path_dev_before_max': rnd(max(pdb, default=float('nan'))),
        'path_len_ratio': rnd(av_len / travelled, 3) if travelled >= 1 else None,
        'frames_off_path_gt1': sum(d > 1 for d in path_dev), 'frames_off_path_gt3': sum(d > 3 for d in path_dev),
        'lag_err_p50': rnd(pct(lag_err, 0.5)), 'lag_err_p95': rnd(pct(lag_err, 0.95)),
        'lag_err_max': rnd(max(lag_err)), 'jumps_gt3': sum(f['jump'] for f in F),
        'lag_ms_p50': rnd(pct(lags, 0.5), 0), 'lag_ms_p95': rnd(pct(lags, 0.95), 0), 'lag_frames': len(lags),
        'freeze_max_ms': round(max(runs, default=0.0)), 'freezes_gt200': sum(x >= 200 for x in runs),
        'frozen_moving_pct': rnd(100 * sum(fm4) / len(fm4), 2) if fm4 else None, 'frozen_moving_frames': len(fm4),
        'step_p50': rnd(pct(steps, 0.5)), 'step_p95': rnd(pct(steps, 0.95)), 'step_max': rnd(max(steps, default=0.0)),
        'speed_err_p50': rnd(pct(sp, 0.5), 2), 'speed_err_p95': rnd(pct(sp, 0.95), 2),
        'rest_frames': len(rest), 'rest_err_p50': rnd(pct(rest, 0.5)), 'rest_err_p95': rnd(pct(rest, 0.95)),
        'rest_err_max': rnd(max(rest, default=float('nan'))),
        'rest_stops': len(stops), 'rest_stops_off': sum(x > REST_OFF for x in stops),
        'rest_stop_err_max': rnd(max(stops, default=float('nan'))),
        'sends_per_s': round(len(sends) / dur, 1) if dur else 0, 'heartbeats_per_s': round(len(hbs) / dur, 1) if dur else 0,
        'hb_seen_ratio': rnd(sum((s[0], s[1]) in seen for s in early) / len(early), 3) if early and pairs else None,
        'hb_delay_ms_p50': rnd(pct(delays, 0.5), 1), 'hb_delay_ms_p95': rnd(pct(delays, 0.95), 1),
        'hb_gap_moving_max_ms': round(max(gaps, default=0.0)), 'r_gap_max_ms': round(r_gap),
        'avatar_missing_ms': round(missing),
        'fixed_frames': sum(r['fixed'] for r in Rw), 'fallback_frames': sum(r['fallback'] for r in Rw),
        'moving_frames': len(MF), 'moving_interpolated': sum(f['rf_mode'] == 0 for f in MF),
        'moving_extrapolated': sum(f['rf_mode'] == 1 for f in MF), 'moving_held': sum(f['rf_mode'] == 2 for f in MF),
        'extrap_gap_max': max(per_gap.values(), default=0) if Hb else None, 'extrap_short_gap': in_short if Hb else None,
        'moving_single': sum(f['rf_mode'] == 3 for f in MF), 'moving_fallback': sum(f['fallback'] for f in MF),
        'sends_relobj': sends_rel, 'sends_relobj_changed': sum(1 for s in sends if s[6] & FLAG_RELOBJ_CHANGED),
        'hb_relobj': sum(1 for h in hbs if h[6] & FLAG_RELOBJ),
        'hb_relobj_changed': sum(1 for h in hbs if h[6] & FLAG_RELOBJ_CHANGED),
        'relobj_seconds': round(rel_s, 1), 'sends_relobj_per_s': round(sends_rel / rel_s, 1) if rel_s >= 0.5 else None,
    }


def level(L, Lt, a, b):
    """True if the true height stayed within 0.1 from time a to time b."""
    zs = [x[3] for x in L[bisect.bisect_left(Lt, a):bisect.bisect_right(Lt, b)]]
    return bool(zs) and max(zs) - min(zs) <= 0.1


def height_at_one_lag(L, Lt, rows):
    """The median height of the avatar above the truth at the one lag that fits all rows best (sideways distance plus the
    spread of the height): for an avatar recv_fix steers, whose lag is nearly constant."""
    best = None
    for lag in range(0, 1500, 25):
        ds = [[r['after'][k] - q[k] for k in range(3)] for r in rows for q in [truth_at(L, Lt, r['t'] - lag)]]
        z = statistics.median(d[2] for d in ds)
        cost = sum(math.hypot(d[0], d[1]) + abs(d[2] - z) for d in ds)
        if best is None or cost < best[0]:
            best = (cost, z)
    return best[1]


def analyze(sender, receiver, t_from=None, t_to=None, windows=None):
    L, _, _, S, M = load(sender)
    _, R, H, _, _ = load(receiver)
    # the item-3b columns: the sender's lift track (L rows) and the receiver's (R rows); older telemetry has neither
    lift = LiftTrack(load_lift(sender)) if R and R[0]['relobj'] is not None else None
    # the item-6 columns: the sender's heading and mode (L rows), the avatar's (R rows)
    facing = FacingTrack(load_facing(sender)) if R and R[0]['pmode'] is not None else None
    if facing is not None and not (facing.h or facing.m):
        facing = None
    if not L or not R:
        return {'error': f'no data: {len(L)} L lines, {len(R)} R lines'}
    Lt = [x[0] for x in L]
    # the window: from 2 s after both games are in the mission to the end of either's telemetry; the ghost's own rows
    # don't bound it (an avatar that appears late or vanishes is missing, not a shorter run)
    own0, own1 = own_span(receiver)
    t0, t1 = max(L[0][0], own0) + 2000, min(L[-1][0], own1)
    if t_from is not None: t0 = max(t0, t_from)
    if t_to is not None: t1 = min(t1, t_to)
    rows = [r for r in R if t0 <= r['t'] <= t1]
    if not rows:
        return {'error': 'no overlapping time range'}
    # several remote players: object ids differ per machine, so match the heartbeats it received
    # with the ones the sender sent; without S/H rows take the track closest to the true path
    ghost, how, scores = pick_ghost(L, Lt, rows, S, H, t0, t1)
    rows = [r for r in rows if r['obj'] == ghost]
    H = [h for h in H if h[2] == ghost]
    D = [d for d in load_net(receiver) if d[1] == ghost]
    outages = load_outages(receiver)
    settle = NET_SETTLE + max((min(b, own1) - a for _, a, b in outages), default=0)
    def net(spans_):
        inside = in_spans(spans_)
        return net_metrics(S, D, own1, lambda t: t0 <= t <= t1 and inside(t), settle, window_seconds(t0, t1, spans_))
    pairs = match_heartbeats([s for s in S if t0 - 5000 <= s[0] <= t1], [h for h in H if t0 <= h[0] <= t1])
    zs = [h[5] - s[5] for s, h in pairs if not (s[6] | h[6]) & FLAG_RELOBJ]
    zoff = statistics.median(zs) if len(zs) >= 5 else ZOFF
    # constant offset: median of displayed - true, using the best lag per frame (path matching, at the right height: matched
    # as it is, an avatar on the floor pairs with the top of a jump)
    offs = []
    sample = rows[:: max(1, len(rows) // 400)]
    for r in sample:
        p = (r['after'][0], r['after'][1], r['after'][2] - zoff)
        best = min((truth_at(L, Lt, r['t'] - lag) for lag in range(0, 1500, 25)), key=lambda q: dist(q, p))
        offs.append([r['after'][k] - best[k] for k in range(3)])
    off = [statistics.median(o[k] for o in offs) for k in range(3)]
    # the share of frames at the right height, where the ground is flat: in a jump a sunk avatar pairs with a lower part of the jump
    flat = [o[2] for o, r in zip(offs, sample) if level(L, Lt, r['t'] - 1500, r['t'])]
    zs = [z for z in flat if abs(z - zoff) <= OFF_Z_TOL]
    near_z = len(zs) / len(flat) if len(flat) >= OFF_FLAT_MIN else None
    off_warn = None
    steered = 2 * sum(r['fixed'] for r in rows) > len(rows)
    if steered or near_z is None:
        off[2] = height_at_one_lag(L, Lt, sample)
    elif near_z >= OFF_NEAR_MIN:
        off[2] = statistics.median(zs)   # its low stretches are deviations from the path, not its offset
    if math.hypot(off[0], off[1]) > (OFF_XY_MAX if steered else OFF_XY_STOCK) or abs(off[2] - zoff) > OFF_Z_TOL:
        off_warn = (f'offset {[round(x, 2) for x in off]} is not the AvatarZOffset [0, 0, {zoff:.2f}] ({"no" if near_z is None else f"{100 * near_z:.0f} %"} '
                    'of the frames on flat ground at that height): the avatar may sink, float or sit beside its path, and path_dev hides it')

    lag_med = statistics.median([f['lag_ms'] for f in frame_metrics(L, Lt, rows[::5], off) if f['lag_ms'] is not None] or [0.0])
    facing_lag = fit_facing_lag(facing, rows, lag_med) if facing is not None else None
    fr = frame_metrics(L, Lt, rows, off, lag_med, zoff, lift, facing, facing_lag)
    spans = mark_spans(M, t1)
    wanted = None
    if windows:
        wanted = [(a, b) for lab, a, b in spans if lab in windows]
    in_spans = lambda spans_: lambda t: spans_ is None or any(a <= t < b for a, b in spans_)
    out = summarize(fr, L, Lt, rows, H, S, pairs, t0, t1, wanted, lift, facing) | net(wanted)
    if windows and not wanted:
        out = {'error': f'no marks {sorted(windows)} in the sender telemetry'}
    out.update({
        'offset': [round(x, 2) for x in off], 'offset_zoff': round(zoff, 2), 'offset_near': rnd(near_z, 2), 'offset_warning': off_warn,
        'lag_ms_median_used': round(lag_med), 'ghost_obj': ghost, 'ghost_by': how,
        'ghost_scores': {str(o): n for o, n in scores.items()} if len(scores) > 1 else None,
        'window': sorted(windows) if windows else None,
    })
    if facing is not None:
        out['facing_lag_ms'] = facing_lag
    if outages:
        out['outages'] = outage_metrics(L, Lt, rows, off, outages, t0, t1)
    odd = sorted(set(out.get('lift_objs') or ()) - set(out.get('lift_objs_sender') or ()))
    lift_warn = odd and (f'the avatar is relative to lift(s) {odd}, the sender only ever stood on {out["lift_objs_sender"]}: the machines '
                         'number them differently (or the relobj is wrong), and nothing relative to a lift is measured there')
    out['warnings'] = [w for w in (out.get('warning'), off_warn, lift_warn) if w]
    labels = sorted({lab for lab, _, _ in spans})
    if labels:
        of = {lab: [(a, b) for l2, a, b in spans if l2 == lab] for lab in labels}
        out['windows'] = {lab: summarize(fr, L, Lt, rows, H, S, pairs, t0, t1, of[lab], lift, facing)
                          | net(of[lab]) for lab in labels}
    if 'path_dev_max' in out:
        rest = [w.get('path_dev_max') for lab, w in out.get('windows', {}).items() if lab != 'jump']
        rest = [x for x in rest if x is not None]
        out['path_dev_max_no_jump'] = max(rest) if rest else out['path_dev_max']
    return out


if __name__ == '__main__':
    args = sys.argv[1:]
    win = args[args.index('--window') + 1].split(',') if '--window' in args else None
    out = analyze(args[0], args[1], windows=win)
    if '--meta' in args:
        out['meta'] = json.load(open(args[args.index('--meta') + 1]))
    print(json.dumps(out, indent=1))
    if '--json' in args:
        with open(args[args.index('--json') + 1], 'w') as f:
            json.dump(out, f, indent=1)
    sys.exit(1 if 'error' in out else 0)

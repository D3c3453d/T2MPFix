/* recv_fix: show each remote player on their real path, a small adaptive delay behind.
 *
 * Stock dead-reckons with gravity and a raycast, then steers the avatar's physics body toward that guess with
 * a velocity, colliding with the world on the way, and only teleports past 12 units: avatars stick on door
 * frames, float, sink or lag. This half buffers the received states (interp.c), writes the interpolated state
 * into the ghost's prediction and sets the force-warp flag, so the stock steer code places the avatar there.
 * It only acts on players whose seq rate proves they run send_fix (sender_class.h); others keep stock steering. */
#include <windows.h>
#include <string.h>
#include "engine.h"
#include "interp.h"
#include "sender_class.h"
#include "send_rule.h"
#include "common.h"
#include "fixes.h"

static interp_cfg_t ic;
static unsigned fallbacks, to_fast, to_slow, resets;

typedef struct {
    int obj;
    sender_class_t cls;  /* .fast: the sender's stream is send_fix's (sender_class.h) */
    interp_t buf;
} rstate_t;

static rstate_t rs[16];

static rstate_t *rstate(int obj)
{
    rstate_t *free_ = NULL;
    for (int i = 0; i < 16; i++) {
        if (rs[i].obj == obj) return &rs[i];
        if (!rs[i].obj && !free_) free_ = &rs[i];
    }
    if (!free_) free_ = &rs[(unsigned)obj % 16];
    memset(free_, 0, sizeof *free_);
    free_->obj = obj;
    return free_;
}

/* A player without send_fix sends ~1.3 heartbeats/s while moving, one with it 11-20/s depending on its frame rate.
 * Interpolating the sparse stock stream would cut corners, so keep stock behaviour for that player. The class comes
 * from the sender's seq rate (sender_class.h); a line in the log when it flips. */
static void classify_sender(rstate_t *st, uint8_t *rg, double now)
{
    uint16_t seq = FLD(rg, RG_SEQ, uint16_t);
    int moving = len3((float *)(rg + RG_INFO + HB_VEL)) >= 1.0f;
    switch (sc_update(&st->cls, now, seq, moving)) {
    case SC_TO_FAST:
        to_fast++;
        logf_("recv_fix: player %d fast (%.1f sends/s over %.0f ms, seq %u)", st->obj, st->cls.rate_hz,
              st->cls.span_ms, seq);
        break;
    case SC_TO_SLOW:
        to_slow++;
        logf_("recv_fix: player %d slow (%.1f sends/s over %.0f ms moving, seq %u)", st->obj, st->cls.rate_hz,
              st->cls.span_ms, seq);
        break;
    case SC_RESET:
        resets++;
        logf_("recv_fix: player %d new ghost (seq %u), slow until proven", st->obj, seq);
        break;
    }
}

static void pre(uint8_t *rg, double now, int new_hb, steer_info_t *si)
{
    rstate_t *st = rstate(FLD(rg, RG_OBJ, int));
    if (new_hb) {
        snap_t s;
        s.t_ms = now;
        memcpy(s.pos, rg + RG_INFO + HB_POS, 12);
        memcpy(s.vel, rg + RG_INFO + HB_VEL, 12);
        s.heading = FLD(rg, RG_INFO + HB_HEADING, uint16_t);
        s.relobj = FLD(rg, RG_RELOBJ, int32_t);
        s.mode = FLD(rg, RG_INFO + HB_MODE, uint8_t);
        s.seq = FLD(rg, RG_SEQ, uint16_t);
        s.turn = send_turn_rate(FLD(rg, RG_INFO + HB_FLAGS, uint16_t), FLD(rg, RG_INFO + HB_ANGVEL_Z, int16_t));
        interp_push(&st->buf, &ic, &s);
        classify_sender(st, rg, now);
    }
    interp_out_t o;
    if (st->cls.fast && interp_sample(&st->buf, &ic, now, &o) && o.relobj == FLD(rg, RG_RELOBJ, int32_t)) {
        memcpy(rg + RG_PRED + HB_POS, o.pos, 12);
        memcpy(rg + RG_PRED + HB_VEL, o.vel, 12);
        FLD(rg, RG_PRED + HB_HEADING, uint16_t) = o.heading;
        FLD(rg, RG_FLAGS, uint32_t) |= RGF_FORCE_WARP;          /* stock code warps to pred */
        si->fixed = 1;
        si->mode = o.mode;
        si->delay_ms = o.delay_ms;
        si->reported = o.reported;
    }
}

/* If the engine's warp refused (the avatar's body doesn't fit) a place the sender was at, place the avatar unconditionally
 * (place_refused(), interp.h). */
static void post(uint8_t *rg, const float target[3], steer_info_t *si)
{
    int obj = FLD(rg, RG_OBJ, int);
    float *mp = model_pos(obj);
    if (!si->fixed || !mp) return;
    float d[3] = { mp[0] - target[0], mp[1] - target[1], mp[2] - target[2] };
    int16_t *fac = obj_facing(obj);
    if (place_refused(si->reported, FLD(rg, RG_RELOBJ, int32_t), len3(d)) && fac) {
        int16_t keep[3] = { fac[0], fac[1], fac[2] };
        obj_pos_update(obj, target, keep);
        si->fallback = 1;
        fallbacks++;
    }
}

static const char *init(const char *ini)
{
    if (!GetPrivateProfileIntA("T2MPFix", "recv_fix", 1, ini)) return "off in T2MPFix.ini";
    if (!(g_hook_mask & HK_STEER)) return "off ([qa] hooks)";
    if (!SIG(A_REMOTE_STEER, SIG_REMOTE_STEER)) return sig_mismatch(A_REMOTE_STEER);
    if (!SIG(A_PHYS_GET_MODEL, SIG_PHYS_GET_MODEL)) return sig_mismatch(A_PHYS_GET_MODEL);
    if (!sig_rebased(A_OBJ_POS_UPDATE, SIG_OBJ_POS_UPDATE, sizeof(SIG_OBJ_POS_UPDATE) - 1))
        return sig_mismatch(A_OBJ_POS_UPDATE);
    ic.delay_min_ms = GetPrivateProfileIntA("T2MPFix", "delay_min_ms", 60, ini);
    ic.delay_max_ms = GetPrivateProfileIntA("T2MPFix", "delay_max_ms", 300, ini);
    ic.nominal_gap_ms = GetPrivateProfileIntA("T2MPFix", "send_interval_ms", 50, ini);   /* the senders' interval */
    ic.max_extrap_ms = GetPrivateProfileIntA("T2MPFix", "max_extrap_ms", 100, ini);
    ic.snap_dist = (float)GetPrivateProfileIntA("T2MPFix", "snap_dist", 20, ini);
    ghost_steer_pre = pre;
    ghost_steer_post = post;
    logf_("recv_fix: delay %.0f..%.0f ms, extrapolate <= %.0f ms, snap %.0f", ic.delay_min_ms, ic.delay_max_ms,
          ic.max_extrap_ms, ic.snap_dist);
    return NULL;
}

static void exit_(void)
{
    logf_("recv_fix: placement fallbacks %u; senders classified fast %u, slow %u, reset %u", fallbacks, to_fast,
          to_slow, resets);
}

const fix_t fix_recv = { "recv_fix", init, NULL, exit_ };

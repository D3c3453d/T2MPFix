/* send_fix: while the local player moves or turns, send a heartbeat every send_interval_ms (default 50).
 *
 * Stock sends a player heartbeat only when the receiver's dead-reckoned guess would be more than 4 units off
 * on an axis (about 1.3/s while moving). This half alone makes the others' stock code steer your avatar from
 * fresh data; with recv_fix on the receiving side it is what lets them interpolate your real path.
 * On moving terrain (lifts, platforms) the heartbeat is relative to it, so riding counts as moving while the lift
 * moves (send_rule.h). A forced stop, relobj change or end of a turn is sent guaranteed, as stock sends it, and
 * once the player comes to rest the rest state is sent a few more times (send_rule.h). */
#include <windows.h>
#include "engine.h"
#include "common.h"
#include "fixes.h"
#include "send_rule.h"

static int interval_ms;
static unsigned forced, forced_relobj, forced_lift, forced_rest, forced_guaranteed, with_pos;
static lift_track_t lift;
static send_rest_t rest;

static int force(uint8_t *lg, uint8_t *hb)
{
    int obj = FLD(lg, LG_OBJ, int);
    /* 0x554fe0 fills the heartbeat on every path except "no physics model" (0x555000; the two null checks after it
     * can't fail for a real model): with a model, hb holds this frame's state, relative to hb+0x22 when that is set */
    if (!model_pos(obj)) return 0;
    int32_t rel = FLD(hb, HB_RELOBJ, int32_t);
    uint32_t now = sim_ms();
    float rp[3];
    relobj_pos(rel, rp);
    float ls = lift_speed(&lift, rel, rp, now);
    int why = send_force_why(now - FLD(lg, LG_LAST_SEND_MS, uint32_t), (uint32_t)interval_ms, (float *)(hb + HB_POS),
                             (float *)(hb + HB_VEL), FLD(hb, HB_HEADING, uint16_t), (float *)(lg + LG_SENT + HB_POS),
                             (float *)(lg + LG_SENT + HB_VEL), FLD(lg, LG_SENT + HB_HEADING, uint16_t), rel, ls, &rest);
    if (!why) return 0;
    forced++;
    if (rel) forced_relobj++;
    if (why == SEND_WHY_LIFT) forced_lift++;
    if (why == SEND_WHY_REST) forced_rest++;
    /* guaranteed where stock would have made it so (send_rule.h) */
    uint16_t flags = FLD(hb, HB_FLAGS, uint16_t);
    FLD(hb, HB_FLAGS, uint16_t) = send_guarantee(flags, (float *)(hb + HB_VEL), (float *)(lg + LG_SENT + HB_VEL),
                                                 FLD(hb, HB_ANGVEL_Z, int16_t), FLD(lg, LG_SENT + HB_ANGVEL_Z, int16_t));
    if (FLD(hb, HB_FLAGS, uint16_t) != flags) forced_guaranteed++;
    /* a forced send always carries the position (send_rule.h) */
    if (send_keep_pos((float *)(hb + HB_POS), (float *)(hb + HB_VEL), (float *)(lg + LG_SENT + HB_POS),
                      (float *)(lg + LG_SENT + HB_VEL)))
        with_pos++;
    return 1;
}

static const char *init(const char *ini)
{
    if (!GetPrivateProfileIntA("T2MPFix", "send_fix", 1, ini)) return "off in T2MPFix.ini";
    if (!(g_hook_mask & HK_SEND_DECIDE)) return "off ([qa] hooks)";
    if (!SIG(A_SEND_DECIDE, SIG_SEND_DECIDE)) return sig_mismatch(A_SEND_DECIDE);
    if (!SIG(A_PHYS_GET_MODEL, SIG_PHYS_GET_MODEL)) return sig_mismatch(A_PHYS_GET_MODEL);
    interval_ms = GetPrivateProfileIntA("T2MPFix", "send_interval_ms", 50, ini);
    ghost_send_force = force;
    logf_("send_fix: interval %d ms", interval_ms);
    return NULL;
}

static void exit_(void)
{
    logf_("send_fix: forced sends %u (%u on moving terrain, %u of them only for its motion; %u rest repeats; %u made "
          "to carry the position; %u made guaranteed)", forced, forced_relobj, forced_lift, forced_rest, with_pos,
          forced_guaranteed);
}

const fix_t fix_send = { "send_fix", init, NULL, exit_ };

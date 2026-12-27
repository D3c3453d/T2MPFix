/* T2MPFix: fixes for Thief 2 NewDark 1.29 multiplayer, as independent modules (see fixes.h):
 *  - smooth remote players: send_fix (fix_send.c) + recv_fix (fix_recv.c) + link_fix (fix_link.c: a lost packet
 *    doesn't hold up the ones behind it);
 *  - stock steering for players that aren't interpolated: steer_fix (fix_steer.c);
 *  - the player limit: max_players (fix_players.c);
 *  - damage from local-only hazards (e.g. lava): damage_fix (fix_damage.c).
 * This file is the core: the exe check, config, log, engine helpers, the ghost hooks the avatar fixes plug
 * into (also used by QA telemetry), and the QA bot and network impairment.
 *
 * Stock behaviour (see docs/NOTES.md):
 *  - the sender only sends a player heartbeat when the receiver's dead-reckoned guess is off by
 *    more than 4 units on an axis;
 *  - the receiver dead-reckons with gravity and a raycast that stops at walls, then *steers* the
 *    avatar's physics body toward that guess with a velocity (gain 2/s), colliding with the world
 *    on the way, and only teleports when the error exceeds 12 units.
 * Result: avatars that lag, stick on doorframes and stairs, float, sink, or vanish into walls.
 */
#include <windows.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "MinHook.h"
#include "hook_enable.h"
#include "engine.h"
#include "fixes.h"
#include "common.h"
#include "netsim.h"

uintptr_t g_base;
int g_hook_mask;
int g_hooked;
static int g_pinned;

static const fix_t *const fixes[] = { &fix_send, &fix_recv, &fix_steer, &fix_link, &fix_players, &fix_damage };
#define N_FIXES (int)(sizeof fixes / sizeof fixes[0])
static int fix_on[N_FIXES];

int (*ghost_send_force)(uint8_t *lg, uint8_t *hb);
void (*ghost_steer_pre)(uint8_t *rg, double now, int new_hb, steer_info_t *si);
void (*ghost_steer_post)(uint8_t *rg, const float target[3], steer_info_t *si);

static struct {
    int telemetry, qa;
    net_cfg_t net;                  /* QA: impair incoming heartbeats (netsim.h) */
    char bot[MAX_PATH];
} cfg;

static FILE *g_log;
FILE *g_tel;
static LARGE_INTEGER g_qpf;
static int g_local_player;          /* obj id of our player (from the local ghost table) */
static int g_local_relobj;          /* telemetry: the moving terrain under our player at the last send decision */
static int g_local_mode = -1;        /* telemetry: the heartbeat mode (hb+0x20) of our player at the last send decision */
static unsigned g_frames;
int qa_local_player(void) { return g_local_player; }

/* ---------- utilities ---------- */

double now_ms(void)
{
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart * 1000.0 / (double)g_qpf.QuadPart;
}

void logf_(const char *fmt, ...)
{
    if (!g_log) return;
    va_list ap;
    va_start(ap, fmt);
    fprintf(g_log, "[%10.1f] ", now_ms());
    vfprintf(g_log, fmt, ap);
    fputc('\n', g_log);
    fflush(g_log);
    va_end(ap);
}

uint32_t sim_ms(void) { return *(uint32_t *)VA(A_SIM_TIME_MS); }

float len3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

typedef uint8_t *(__stdcall *phys_get_model_t)(int obj);   /* ret 4 */
float *model_pos(int obj)
{
    uint8_t *m = ((phys_get_model_t)VA(A_PHYS_GET_MODEL))(obj);
    return m ? (float *)(m + PM_POS) : NULL;
}

void command_execute(const char *cmd)
{
    char buf[256];
    lstrcpynA(buf, cmd, sizeof buf);
    void *f = VA(A_COMMAND_EXECUTE);
    __asm__ volatile("call *%1" : : "a"(buf), "r"(f) : "ecx", "edx", "memory", "cc");
}

static uint8_t *obj_position(int obj)
{
    uint8_t *tab = *(uint8_t **)VA(A_POSITION_TABLE);
    if (!tab || obj < 0 || (uint32_t)obj >= *(uint32_t *)(tab + 0x20)) return NULL;
    return (*(uint8_t ***)(tab + 0x18))[obj];
}

int16_t *obj_facing(int obj)
{
    uint8_t *pos = obj_position(obj);
    return pos ? (int16_t *)(pos + 0x10) : NULL;
}

/* The world position of the object a ghost's positions are relative to (a lift, a platform), as the steer adds it
 * (0x553340: position table, translation only); 0, 0, 0 for relobj 0 or an object without a position. Used by the
 * telemetry and by send_fix (the lift's speed). */
void relobj_pos(int relobj, float out[3])
{
    uint8_t *pos = relobj > 0 ? obj_position(relobj) : NULL;
    out[0] = pos ? ((float *)pos)[0] : 0;
    out[1] = pos ? ((float *)pos)[1] : 0;
    out[2] = pos ? ((float *)pos)[2] : 0;
}

/* Unconditional placement (no "does the body fit" check), used when the engine's warp refuses. */
void obj_pos_update(int obj, const float *pos, const int16_t *facing)
{
    void *f = VA(A_OBJ_POS_UPDATE);
    __asm__ volatile("push %3\n\tcall *%2\n\tadd $4, %%esp"
                     : "+c"(pos), "+d"(obj)
                     : "r"(f), "r"(facing)
                     : "eax", "memory", "cc");
}

/* Input binder command, e.g. "forward 2", "turn -1", "jump": what a bound key would run. */
void binder_cmd(const char *cmd)
{
    void **binder = *(void ***)VA(A_INPUT_BINDER);
    if (!binder) return;
    char buf[256];
    lstrcpynA(buf, cmd, sizeof buf);
    typedef long(__stdcall * pc_t)(void *, char *);
    ((pc_t)((void **)*binder)[0x30 / 4])(binder, buf);
}

/* Bot and QA verbs: "bind <binder command>", "mark <text>" (telemetry only), else engine command. */
void run_verb(const char *c)
{
    if (strncmp(c, "bind ", 5) == 0) binder_cmd(c + 5);
    else if (strncmp(c, "mark ", 5) != 0) command_execute(c);
}

/* Called from the message loop hook (menus and in game). */
void game_tick(void)
{
    for (int i = 0; i < N_FIXES; i++)
        if (fix_on[i] && fixes[i]->tick) fixes[i]->tick();
}

/* ---------- bot: timed engine commands, for automated QA ---------- */

static struct { double at; char cmd[120]; } bot_steps[512];
static int bot_n, bot_next;
static double bot_t0, bot_loop_ms;

static void bot_load(void)
{
    if (!cfg.bot[0]) return;
    FILE *f = fopen(cfg.bot, "r");
    if (!f) { logf_("bot: cannot open %s", cfg.bot); return; }
    char line[200];
    while (fgets(line, sizeof line, f) && bot_n < 512) {
        double at; char cmd[120];
        if (line[0] == '#' || line[0] == '\n') continue;
        if (sscanf(line, "loop %lf", &at) == 1) { bot_loop_ms = at; continue; }
        if (sscanf(line, "%lf %119[^\r\n]", &at, cmd) == 2) {
            bot_steps[bot_n].at = at;
            lstrcpynA(bot_steps[bot_n].cmd, cmd, 120);
            bot_n++;
        }
    }
    fclose(f);
    logf_("bot: %d steps from %s, loop %.0f ms", bot_n, cfg.bot, bot_loop_ms);
}

static void bot_tick(void)
{
    if (!bot_n || !g_local_player) return;
    double t = now_ms();
    if (bot_t0 == 0) bot_t0 = t;
    while (bot_next < bot_n && t - bot_t0 >= bot_steps[bot_next].at) {
        const char *c = bot_steps[bot_next].cmd;
        if (g_tel) fprintf(g_tel, "M,%.3f,%u,%s\n", t, sim_ms(), c);
        run_verb(c);
        bot_next++;
    }
    if (bot_next == bot_n && bot_loop_ms > 0 && t - bot_t0 >= bot_loop_ms) { bot_t0 = t; bot_next = 0; }
}

/* ---------- ghost hooks: telemetry, local player, and the avatar fixes' extension points ---------- */

static void tel_remote_frame(int after);

typedef void(__cdecl *ghost_frame_t)(int dt_ms);
typedef int(__cdecl *send_decide_t)(uint8_t *lg, uint8_t *hb);
typedef void(__cdecl *send_t)(uint8_t *lg, uint8_t *hb);
typedef void(__cdecl *steer_t)(uint8_t *rg, float dt);
static ghost_frame_t o_ghost_frame;
static send_decide_t o_send_decide;
static send_t o_send;
static steer_t o_steer;

/* The engine's remote ghost of obj, or NULL. */
static uint8_t *remote_ghost(int obj)
{
    uint8_t *hash = VA(A_REMOTE_GHOSTS);
    uint8_t ***buckets = *(uint8_t ****)(hash + 4);
    uint32_t n = *(uint32_t *)(hash + 8);
    for (uint32_t i = 0; buckets && i < n; i++)
        for (uint8_t **node = buckets[i]; node; node = (uint8_t **)node[1])
            if (node[0] && FLD(node[0], RG_OBJ, int) == obj) return node[0];
    return NULL;
}

/* ---------- QA network impairment: delay, jitter, loss on incoming ghost heartbeats ----------
 * The game's transport is DirectPlay (the exe also imports 19 WS2_32 functions, use unknown, probably the global
 * server), so instead of a UDP relay the impairment sits in front of the stock heartbeat message handlers: each message
 * is copied as it arrives (they all point into one receive buffer) and its handler runs when netsim.h says it is due, on the
 * link of the player who sent it.
 * In front of the handlers, not of 0x5539d0 behind them: they fill what their message lacks (a mode, a position) from
 * the ghost's newest state, which must be the state at delivery. Both machines apply it, so each direction sees the
 * configured one-way delay. All of its hooks or none: net_ready stays 0 and the detours pass through. */

typedef void(__cdecl *hb_full_t)(int obj, int seq, int relobj, uint8_t *hb, int16_t *extra);
typedef void(__cdecl *hb_msg_t)(int obj, int seq, uint8_t *msg);
typedef void(__cdecl *remote_remove_t)(int obj);
typedef void(__cdecl *ghost_owner_t)(int obj, int hosted_here);
static hb_full_t o_hb_full;
static hb_msg_t o_hb_norm, o_hb_mini, o_hb_obj, o_hb_rot, o_hb_ai;
static remote_remove_t o_remote_remove;
static ghost_owner_t o_ghost_owner;
static net_queue_t net_q;
static int net_ready;
static unsigned net_dropped, net_delayed, net_flushed, net_early, net_ignored;
static int net_most;                /* the longest the queue got */
static int net_now;                 /* the outages (net_outage()) at the last ghost frame */
static unsigned net_outages[3];     /* bursts, stalls, blackouts seen */

static int netsim_on(void) { return net_on(&cfg.net); }

/* Telemetry: what became of one heartbeat message. delay = since it arrived. */
static void tel_net(const net_msg_t *m, const char *event, double t)
{
    if (!g_tel) return;
    int flags = m->kind <= NET_TERSE ? FLD(m->data, HB_FLAGS, uint16_t) : -1;   /* the short messages carry none */
    fprintf(g_tel, "D,%.3f,%u,%d,%u,%s,%s,%d,%.3f,", t, sim_ms(), m->obj, (unsigned)m->seq & 0xffff, event,
            net_kind_name(m->kind), net_guaranteed(m->kind), t - m->arrived);
    fprintf(g_tel, flags < 0 ? "-1\n" : "%04x\n", (unsigned)flags);
}

static void net_handle(net_msg_t *m)
{
    switch (m->kind) {
    case NET_FULL: o_hb_full(m->obj, m->seq, m->relobj, m->data, m->has_extra ? m->extra : NULL); break;
    case NET_MINI: o_hb_mini(m->obj, m->seq, m->data); break;
    case NET_OBJ:  o_hb_obj(m->obj, m->seq, m->data); break;
    case NET_ROT:  o_hb_rot(m->obj, m->seq, m->data); break;
    case NET_AI:   o_hb_ai(m->obj, m->seq, m->data); break;
    default:       o_hb_norm(m->obj, m->seq, m->data); break;
    }
}

static void net_deliver(int i, double t)
{
    net_msg_t m;
    net_take(&net_q, i, &m);
    if (m.lost) {
        net_dropped++;
        tel_net(&m, "dropped", t);
        return;
    }
    net_delayed++;
    tel_net(&m, "delivered", t);
    net_handle(&m);
}

/* Every ghost frame, before the remote ghosts move. */
static void netsim_tick(void)
{
    static const char *const name[3] = { "burst", "stall", "blackout" };
    static unsigned losses;
    int i;
    double t = now_ms();
    int was = net_now;
    net_run(&net_q, &cfg.net, t);
    for (; losses < net_q.packets_lost; losses++)       /* when, which player's packet, which one */
        if (g_tel && net_q.packets_lost - losses <= NET_LOSSES) {
            const net_loss_t *l = &net_q.loss[losses % NET_LOSSES];
            fprintf(g_tel, "P,%.3f,%u,%d,%u\n", l->at, sim_ms(), l->sender, l->packet);
        }
    net_now = net_outage(&net_q, &cfg.net, t);
    for (i = 0; i < 3; i++) {
        int on = net_now >> i & 1;
        if (on == (was >> i & 1)) continue;
        net_outages[i] += on;
        if (g_tel) fprintf(g_tel, "N,%.3f,%u,%s,%d\n", t, sim_ms(), name[i], on);
    }
    while ((i = net_next(&net_q, t)) >= 0) net_deliver(i, t);
}

/* The player whose message is being handled: DirectPlay's id. */
static int net_sender(void)
{
    uint8_t *nm = *(uint8_t **)VA(A_NETMANAGER);
    return nm && *(void **)nm == (void *)VA(A_NETMANAGER_VTABLE) ? FLD(nm, NETMAN_SENDER, int) : -1;
}

static void net_arrive(int kind, int obj, int seq, int relobj, const uint8_t *msg, const int16_t *extra)
{
    net_msg_t m = { .arrived = now_ms(), .sender = net_sender(), .obj = obj, .seq = seq, .relobj = relobj, .kind = kind,
                    .has_extra = extra != NULL };
    static int links;
    memcpy(m.data, msg, net_payload(kind));
    if (extra) memcpy(m.extra, extra, sizeof m.extra);
    if (!remote_ghost(obj)) {           /* the handlers ignore it; held, it could reach a ghost created meanwhile */
        net_ignored++;
        tel_net(&m, "ignored", m.arrived);
        return;
    }
    while (net_q.n == NET_QUEUE) {      /* full: the next one goes early (nothing is lost, the order is kept) */
        net_early++;
        net_deliver(net_next(&net_q, HUGE_VAL), m.arrived);
    }
    net_send(&net_q, &cfg.net, m.arrived, &m);
    if (net_q.n > net_most) net_most = net_q.n;
    if (net_q.links != links) logf_("netsim: a link for player %08x (ghost %d)", (unsigned)m.sender, obj);
    links = net_q.links;
}

static void __cdecl hk_hb_full(int obj, int seq, int relobj, uint8_t *hb, int16_t *extra)
{
    if (net_ready) net_arrive(NET_FULL, obj, seq, relobj, hb, extra);
    else o_hb_full(obj, seq, relobj, hb, extra);
}

static void __cdecl hk_hb_norm(int obj, int seq, uint8_t *msg)
{
    if (net_ready) net_arrive(net_norm_kind(FLD(msg, HB_FLAGS, uint16_t)), obj, seq, 0, msg, NULL);
    else o_hb_norm(obj, seq, msg);
}

#define HB_DETOUR(name, kind) \
    static void __cdecl hk_##name(int obj, int seq, uint8_t *msg) \
    { \
        if (net_ready) net_arrive(kind, obj, seq, 0, msg, NULL); \
        else o_##name(obj, seq, msg); \
    }
HB_DETOUR(hb_mini, NET_MINI)
HB_DETOUR(hb_obj, NET_OBJ)
HB_DETOUR(hb_rot, NET_ROT)
HB_DETOUR(hb_ai, NET_AI)

/* Drop what is pending for a ghost whose sequence numbers start again: an old number would become its newest, and
 * the engine would reject the new sender's until they pass it. */
static void net_flush(int obj, const char *why)
{
    net_msg_t m;
    int i, n = 0;
    for (; (i = net_find(&net_q, obj)) >= 0; n++) {
        net_take(&net_q, i, &m);
        tel_net(&m, "flushed", now_ms());
    }
    net_flushed += n;
    if (n) logf_("netsim ghost %d %s: %d pending heartbeats flushed", obj, why, n);
}

/* A remote ghost goes (its object or player left; a mission change removes them all): the id may be used again. */
static void __cdecl hk_remote_remove(int obj)
{
    o_remote_remove(obj);
    if (!remote_ghost(obj)) net_flush(obj, "removed");   /* the engine keeps a loaded one before its first frame (0x20000) */
}

/* Another machine owns the object now and numbers its heartbeats from 1; the ghost stays. */
static void __cdecl hk_ghost_owner(int obj, int hosted_here)
{
    o_ghost_owner(obj, hosted_here);
    net_flush(obj, "has a new owner");
}

static void netsim_init(void)
{
    static const struct { uintptr_t va; const char *sig; size_t n; void *det; void **orig; const char *name; } h[] = {
#define NET_HOOK(va, sig, name) { va, sig, sizeof(sig) - 1, hk_##name, (void **)&o_##name, #name }
        NET_HOOK(A_HB_FULL, SIG_HB_FULL, hb_full),
        NET_HOOK(A_HB_NORM, SIG_HB_NORM, hb_norm),
        NET_HOOK(A_HB_MINI, SIG_HB_FILL, hb_mini),
        NET_HOOK(A_HB_OBJ, SIG_HB_FILL, hb_obj),
        NET_HOOK(A_HB_ROT, SIG_HB_FILL, hb_rot),
        NET_HOOK(A_HB_AI, SIG_HB_FILL, hb_ai),
        NET_HOOK(A_REMOTE_REMOVE, SIG_REMOTE_REMOVE, remote_remove),
        NET_HOOK(A_GHOST_OWNER, SIG_GHOST_OWNER, ghost_owner),
#undef NET_HOOK
    };
    enum { N = sizeof h / sizeof h[0] };
    if (!o_ghost_frame) { logf_("netsim: hook failed, off (no ghost_frame hook, nothing would deliver)"); return; }
    for (int i = 0; i < N; i++)
        if (!sig_ok(h[i].va, h[i].sig, h[i].n)) { logf_("netsim: off, %s", sig_mismatch(h[i].va)); return; }
    for (int i = 0; i < N; i++)
        if (!hook(h[i].va, h[i].det, h[i].orig, h[i].name)) { logf_("netsim: hook failed, off"); return; }
    net_q.rng = net_seed_state(cfg.net.seed);
    cfg.net.pause_max_ms = link_model(&cfg.net.copies, &cfg.net.copy_ms);
    net_ready = 1;
    char what[256];
    net_describe(&cfg.net, what, sizeof what);
    logf_("netsim: %s", what);
    logf_("netsim link: %d copies, %d ms apart, longest retry pause %d ms (our own link_fix, taken for the senders' too)", cfg.net.copies,
          cfg.net.copy_ms, cfg.net.pause_max_ms ? cfg.net.pause_max_ms : NET_PAUSE_MAX_MS);
}

static void __cdecl hk_ghost_frame(int dt_ms)
{
    if (net_ready) netsim_tick();
    if (g_tel && !o_steer) tel_remote_frame(0);
    o_ghost_frame(dt_ms);
    if (g_tel && !o_steer) tel_remote_frame(1);
    g_frames++;
    bot_tick();
    if (g_tel && g_local_player) {
        float *p = model_pos(g_local_player), lp[3];
        int16_t *fac = obj_facing(g_local_player);   /* facing[2] = heading, what the heartbeat sends (0x5552bb) */
        relobj_pos(g_local_relobj, lp);
        if (p) fprintf(g_tel, "L,%.3f,%u,%d,%.3f,%.3f,%.3f,%d,%.3f,%.3f,%.3f,%d,%d\n", now_ms(), sim_ms(), g_local_player,
                       p[0], p[1], p[2], g_local_relobj, lp[0], lp[1], lp[2], fac ? (uint16_t)fac[2] : -1, g_local_mode);
    }
    if (g_tel && (g_frames % 120) == 0) fflush(g_tel);
}

static int __cdecl hk_send_decide(uint8_t *lg, uint8_t *hb)
{
    int r = o_send_decide(lg, hb);
    if ((FLD(lg, LG_FLAGS, uint32_t) & GF_TYPE_MASK) != GF_TYPE_PLAYER) return r;
    int obj = FLD(lg, LG_OBJ, int);
    if (g_local_player != obj) { g_local_player = obj; logf_("local player obj %d", obj); }
    /* the stock decide writes hb+0x22 (0 or the moving terrain under the player) unless the player has no model */
    if (g_tel && model_pos(obj)) {
        g_local_relobj = FLD(hb, HB_RELOBJ, int);
        g_local_mode = FLD(hb, HB_MODE, uint8_t);
    }
    if (!r && ghost_send_force) r = ghost_send_force(lg, hb);
    return r;
}

static void __cdecl hk_send(uint8_t *lg, uint8_t *hb)
{
    o_send(lg, hb);
    if (g_tel && (FLD(lg, LG_FLAGS, uint32_t) & GF_TYPE_MASK) == GF_TYPE_PLAYER) {
        float *p = (float *)(hb + HB_POS), *v = (float *)(hb + HB_VEL), rp[3];
        int rel = FLD(hb, HB_RELOBJ, int);
        relobj_pos(rel, rp);
        /* %.9g: "stopped" is a velocity of exactly 0 (send_rule.h) */
        fprintf(g_tel, "S,%.3f,%u,%d,%u,%.3f,%.3f,%.3f,%04x,%u,%d,%.3f,%.3f,%.3f,%.9g,%.9g,%.9g,%d\n", now_ms(), sim_ms(),
                FLD(lg, LG_OBJ, int), FLD(lg, LG_SEQ, uint16_t), p[0], p[1], p[2], FLD(hb, HB_FLAGS, uint16_t),
                FLD(hb, HB_MODE, uint8_t), rel, rp[0], rp[1], rp[2], v[0], v[1], v[2], FLD(hb, HB_ANGVEL_Z, int16_t));
    }
}

/* Last heartbeat seen per remote player, to tell a new one from a repeat. */
static struct { int obj; uint16_t seq; uint32_t recv_ms; } seen[16];

static int new_heartbeat(int obj, uint16_t seq, uint32_t rms)
{
    int slot = -1;
    for (int i = 0; i < 16 && slot < 0; i++)
        if (seen[i].obj == obj) slot = i;
    for (int i = 0; i < 16 && slot < 0; i++)
        if (!seen[i].obj) slot = i;
    if (slot < 0) slot = (unsigned)obj % 16;
    if (seen[slot].obj == obj && seen[slot].seq == seq && seen[slot].recv_ms == rms) return 0;
    seen[slot].obj = obj;
    seen[slot].seq = seq;
    seen[slot].recv_ms = rms;
    return 1;
}

static void tel_heartbeat(uint8_t *rg, double t)
{
    float *info = (float *)(rg + RG_INFO + HB_POS), *v = (float *)(rg + RG_INFO + HB_VEL);
    fprintf(g_tel, "H,%.3f,%u,%d,%u,%.3f,%.3f,%.3f,%04x,%u,%d,%.3f,%.3f,%.3f,%d\n", t, sim_ms(), FLD(rg, RG_OBJ, int),
            FLD(rg, RG_SEQ, uint16_t), info[0], info[1], info[2], FLD(rg, RG_INFO + HB_FLAGS, uint16_t),
            FLD(rg, RG_INFO + HB_MODE, uint8_t), FLD(rg, RG_INFO_RELOBJ, int), v[0], v[1], v[2],
            FLD(rg, RG_INFO + HB_ANGVEL_Z, int16_t));
}

static void tel_steer(uint8_t *rg, uint32_t flags, double t, const float before[3], const float target[3],
                      const steer_info_t *si)
{
    int obj = FLD(rg, RG_OBJ, int), rel = FLD(rg, RG_RELOBJ, int);
    float *mp = model_pos(obj), rp[3];
    int16_t *fac = obj_facing(obj);   /* the avatar's heading as drawn: the steer turns it toward pred's (0x553c30) */
    relobj_pos(rel, rp);
    fprintf(g_tel, "R,%.3f,%u,%d,%08x,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d,%.1f,%d,%d,%.3f,%.3f,%.3f,%d,%u,%u\n",
            t, sim_ms(), obj, flags, before[0], before[1], before[2], mp ? mp[0] : 0, mp ? mp[1] : 0, mp ? mp[2] : 0,
            target[0], target[1], target[2], si->fixed, si->mode, si->delay_ms, si->fallback, rel, rp[0], rp[1], rp[2],
            fac ? (uint16_t)fac[2] : -1, FLD(rg, RG_PRED + HB_HEADING, uint16_t), FLD(rg, RG_PRED + HB_MODE, uint8_t));
}

/* Telemetry without hooking the steer function: walk the remote ghost table around the stock ghost frame.
 * Pass 0 (before) keeps each player's position, pass 1 (after) writes the H and R lines. */
static void tel_remote_frame(int after)
{
    static struct { int obj; float pos[3]; uint32_t flags; } pre[16];
    static int n_pre;
    uint8_t *hash = VA(A_REMOTE_GHOSTS);
    uint8_t ***buckets = *(uint8_t ****)(hash + 4);
    uint32_t n = *(uint32_t *)(hash + 8);
    if (!after) n_pre = 0;
    double t = now_ms();
    for (uint32_t i = 0; buckets && i < n; i++) {
        for (uint8_t **node = buckets[i]; node; node = (uint8_t **)node[1]) {
            uint8_t *rg = node[0];
            if (!rg || (FLD(rg, RG_FLAGS, uint32_t) & GF_TYPE_MASK) != GF_TYPE_PLAYER) continue;
            int obj = FLD(rg, RG_OBJ, int);
            float *mp = model_pos(obj);
            if (!after) {
                if (n_pre < 16 && mp) {
                    pre[n_pre].obj = obj;
                    memcpy(pre[n_pre].pos, mp, 12);
                    pre[n_pre].flags = FLD(rg, RG_FLAGS, uint32_t);
                    n_pre++;
                }
                continue;
            }
            int k = 0;
            while (k < n_pre && pre[k].obj != obj) k++;
            if (k == n_pre) continue;                        /* new this frame */
            if (new_heartbeat(obj, FLD(rg, RG_SEQ, uint16_t), FLD(rg, RG_RECV_MS, uint32_t))) tel_heartbeat(rg, t);
            steer_info_t si = { 0, -1, 0, 0.0, 0 };
            tel_steer(rg, pre[k].flags, t, pre[k].pos, (float *)(rg + RG_PRED + HB_POS), &si);
        }
    }
}

static void __cdecl hk_steer(uint8_t *rg, float dt)
{
    uint32_t flags = FLD(rg, RG_FLAGS, uint32_t);
    if ((flags & GF_TYPE_MASK) != GF_TYPE_PLAYER) { o_steer(rg, dt); return; }

    int obj = FLD(rg, RG_OBJ, int);
    double t = now_ms();
    int new_hb = new_heartbeat(obj, FLD(rg, RG_SEQ, uint16_t), FLD(rg, RG_RECV_MS, uint32_t));
    if (new_hb && g_tel) tel_heartbeat(rg, t);

    float *mp = model_pos(obj);
    float before[3] = { 0, 0, 0 };
    if (mp) memcpy(before, mp, 12);

    steer_info_t si = { 0, -1, 0, 0.0, 0 };
    if (ghost_steer_pre) ghost_steer_pre(rg, t, new_hb, &si);
    float *pred = (float *)(rg + RG_PRED + HB_POS);
    float target[3] = { pred[0], pred[1], pred[2] };

    o_steer(rg, dt);

    if (ghost_steer_post) ghost_steer_post(rg, target, &si);
    if (g_tel) tel_steer(rg, flags, t, before, target, &si);
}

/* ---------- setup ---------- */

int sig_ok(uintptr_t va, const char *sig, size_t n)
{
    return memcmp(VA(va), sig, n) == 0;
}

int sig_rebased(uintptr_t va, const char *sig, size_t n)
{
    char buf[32];
    memcpy(buf, sig, n);
    uint32_t a = *(uint32_t *)(buf + 1) - EXE_PREF_BASE + (uint32_t)g_base;
    memcpy(buf + 1, &a, 4);
    return memcmp(VA(va), buf, n) == 0;
}

const char *sig_mismatch(uintptr_t va)
{
    static char buf[64];
    snprintf(buf, sizeof buf, "signature mismatch at %#x, left stock", (unsigned)va);
    return buf;
}

int hook(uintptr_t va, void *det, void **orig, const char *name)
{
    MH_STATUS s = hook_enable(MH_CreateHook(VA(va), det, orig), VA(va), orig);
    MEMORY_BASIC_INFORMATION mbi = { 0 };
    if (*orig) VirtualQuery(*orig, &mbi, sizeof mbi);
    logf_("hook %-14s %#x: %s, trampoline %p protect %#lx", name, (unsigned)va, MH_StatusToString(s), *orig,
          (unsigned long)mbi.Protect);
    if (s == MH_OK) g_hooked++;
    return s == MH_OK;
}

int patch_bytes(uintptr_t va, const void *bytes, size_t n)
{
    DWORD old;
    if (!VirtualProtect(VA(va), n, PAGE_EXECUTE_READWRITE, &old)) return 0;
    memcpy(VA(va), bytes, n);
    VirtualProtect(VA(va), n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), VA(va), n);
    logf_("patch %#x: %u bytes", (unsigned)va, (unsigned)n);
    return 1;
}

/* A core ghost hook, if something needs it and its bytes match. */
static void ghost_hook(unsigned need, unsigned bit, uintptr_t va, const char *sig, size_t n, void *det, void **orig,
                       const char *name)
{
    if (!(need & bit)) return;
    if (!sig_ok(va, sig, n)) { logf_("hook %-14s %#x: signature mismatch, not hooked", name, (unsigned)va); return; }
    hook(va, det, orig, name);
}
#define GHOST_HOOK(need, bit, va, sig, det, orig, name) ghost_hook(need, bit, va, sig, sizeof(sig) - 1, det, (void **)orig, name)

static void load_config(const char *ini, const char *dir)
{
    cfg.telemetry = GetPrivateProfileIntA("T2MPFix", "telemetry", 0, ini);
    cfg.qa = GetPrivateProfileIntA("qa", "enable", 0, ini);
    g_hook_mask = GetPrivateProfileIntA("qa", "hooks", 31, ini);   /* bisecting aid */
    cfg.net.delay_ms = GetPrivateProfileIntA("qa", "net_delay_ms", 0, ini);
    cfg.net.jitter_ms = GetPrivateProfileIntA("qa", "net_jitter_ms", 0, ini);
    cfg.net.loss_pct = GetPrivateProfileIntA("qa", "net_loss_pct", 0, ini);
    cfg.net.seed = GetPrivateProfileIntA("qa", "net_seed", 1, ini);
    cfg.net.reorder = GetPrivateProfileIntA("qa", "net_reorder", 0, ini);   /* stress: not what the transport does */
    cfg.net.burst_good_ms = GetPrivateProfileIntA("qa", "net_burst_good_ms", 0, ini);
    cfg.net.burst_bad_ms = GetPrivateProfileIntA("qa", "net_burst_bad_ms", 0, ini);
    cfg.net.burst_loss_pct = GetPrivateProfileIntA("qa", "net_burst_loss_pct", 0, ini);
    cfg.net.stall_every_ms = GetPrivateProfileIntA("qa", "net_stall_every_ms", 0, ini);
    cfg.net.stall_min_ms = GetPrivateProfileIntA("qa", "net_stall_min_ms", 0, ini);
    cfg.net.stall_max_ms = GetPrivateProfileIntA("qa", "net_stall_max_ms", 0, ini);
    cfg.net.blackout_every_ms = GetPrivateProfileIntA("qa", "net_blackout_every_ms", 0, ini);
    cfg.net.blackout_ms = GetPrivateProfileIntA("qa", "net_blackout_ms", 0, ini);
    cfg.net.lone_ms = GetPrivateProfileIntA("qa", "net_lone_ms", 0, ini);
    char bot[MAX_PATH] = "";
    GetPrivateProfileStringA("qa", "bot", "", bot, sizeof bot, ini);
    if (bot[0]) snprintf(cfg.bot, sizeof cfg.bot, "%s%s", dir, bot);
}

/* Keep this DLL loaded until the process ends. The exe FreeLibrary's dinput.dll in an atexit handler (0x78b950)
 * while our hooks, the steer trampoline and the QA window subclass still lead here; pinned, that FreeLibrary is a
 * no-op and DLL_PROCESS_DETACH comes only at process exit (see detach_note in fixes.h). */
static void pin_self(void)
{
    HMODULE m;
    g_pinned = GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                                  (LPCWSTR)(void *)pin_self, &m) != 0;
    if (g_pinned) logf_("module pinned: stays loaded until the process exits");
    else logf_("module pin failed (error %lu): the exe's FreeLibrary at exit will unload hooked code",
               (unsigned long)GetLastError());
}

static void init(void)
{
    char dir[MAX_PATH];
    GetModuleFileNameA(NULL, dir, MAX_PATH);
    char *slash = strrchr(dir, '\\');
    if (slash) slash[1] = 0;

    HMODULE exe = GetModuleHandleA(NULL);
    g_base = (uintptr_t)exe;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)((uint8_t *)exe + ((IMAGE_DOS_HEADER *)exe)->e_lfanew);
    if (nt->FileHeader.TimeDateStamp != EXE_TIMESTAMP || nt->OptionalHeader.SizeOfImage != EXE_IMAGESIZE)
        return;   /* not the 1.29 MP exe (e.g. single-player thief2.exe): stay a plain dinput proxy */

    QueryPerformanceFrequency(&g_qpf);
    char ini[MAX_PATH], path[MAX_PATH];
    snprintf(ini, sizeof ini, "%sT2MPFix.ini", dir);
    load_config(ini, dir);
    snprintf(path, sizeof path, "%sT2MPFix.log", dir);
    g_log = fopen(path, "w");
    logf_("T2MPFix 0.3 on Thief2MP 1.29, base %p; telemetry=%d qa=%d hooks=%d", (void *)g_base, cfg.telemetry,
          cfg.qa, g_hook_mask);
    pin_self();
    if (MH_Initialize() != MH_OK) { logf_("MH_Initialize failed"); return; }

    /* Each fix decides on its own: a missing switch or a signature mismatch only turns that fix off. */
    char active[128] = "";
    int any_tick = 0;
    for (int i = 0; i < N_FIXES; i++) {
        const char *why = fixes[i]->init(ini);
        fix_on[i] = why == NULL;
        logf_("%s: %s", fixes[i]->name, why ? why : "on");
        if (fix_on[i]) {
            strcat(active, " ");
            strcat(active, fixes[i]->name);
            any_tick |= fixes[i]->tick != NULL;
        }
    }
    logf_("active:%s", active[0] ? active : " none (stock game)");

    if (cfg.telemetry) {
        snprintf(path, sizeof path, "%sT2MPFix_tel.csv", dir);
        g_tel = fopen(path, "w");
        if (g_tel) setvbuf(g_tel, NULL, _IOFBF, 1 << 16);
    }
    bot_load();
    unsigned need = ghost_hooks_needed(ghost_send_force != NULL, ghost_steer_pre != NULL, cfg.telemetry, cfg.qa,
                                       bot_n > 0, netsim_on()) & (unsigned)g_hook_mask;
    if ((need & (HK_GHOST_FRAME | HK_SEND_DECIDE | HK_STEER)) && !SIG(A_PHYS_GET_MODEL, SIG_PHYS_GET_MODEL)) {
        logf_("%s, ghost hooks not installed", sig_mismatch(A_PHYS_GET_MODEL));
        need = 0;
    }
    GHOST_HOOK(need, HK_GHOST_FRAME, A_GHOST_FRAME, SIG_GHOST_FRAME, hk_ghost_frame, &o_ghost_frame, "ghost_frame");
    GHOST_HOOK(need, HK_SEND_DECIDE, A_SEND_DECIDE, SIG_SEND_DECIDE, hk_send_decide, &o_send_decide, "send_decide");
    GHOST_HOOK(need, HK_SEND, A_SEND, SIG_SEND, hk_send, &o_send, "send");
    GHOST_HOOK(need, HK_STEER, A_REMOTE_STEER, SIG_REMOTE_STEER, hk_steer, &o_steer, "remote_steer");
    if (ghost_send_force && !o_send_decide) { ghost_send_force = NULL; logf_("send_fix: hook failed, off"); }
    if (ghost_steer_pre && !o_steer) { ghost_steer_pre = NULL; ghost_steer_post = NULL; logf_("recv_fix: hook failed, off"); }
    if (netsim_on()) netsim_init();
    if (cfg.qa || any_tick) qa_init(dir, cfg.qa, any_tick);
}

/* DLL_PROCESS_DETACH. The files are closed and their pointers cleared first, so a hook that still runs afterwards
 * (only possible at process exit, from another DLL's detach) finds no log or telemetry file instead of a closed one. */
static void shutdown_(int process_exit)
{
    if (!g_log) return;
    for (int i = 0; i < N_FIXES; i++)
        if (fix_on[i] && fixes[i]->exit) fixes[i]->exit();
    if (net_ready) logf_("netsim totals: packets %u, lost %u, repeated or given up %u, links %d; heartbeats delivered %u, flushed %u, "
                         "ignored %u (no ghost), early %u (queue full), pending %d, longest queue %d; bursts %u, stalls %u, blackouts %u",
                         net_q.packets, net_q.packets_lost, net_q.resent, net_q.links, net_delayed, net_flushed, net_ignored, net_early,
                         net_q.n, net_most, net_outages[0], net_outages[1], net_outages[2]);
    logf_("exit: frames %u, netsim delayed %u dropped %u; %s (%d hooks, %s)", g_frames, net_delayed, net_dropped,
          detach_note(process_exit, g_hooked), g_hooked, g_pinned ? "pinned" : "not pinned");
    FILE *t = g_tel, *l = g_log;
    g_tel = NULL;
    g_log = NULL;
    if (t) fclose(t);
    fclose(l);
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved)
{
    if (reason == DLL_PROCESS_ATTACH) { DisableThreadLibraryCalls(h); init(); }
    else if (reason == DLL_PROCESS_DETACH) shutdown_(reserved != NULL);
    return TRUE;
}

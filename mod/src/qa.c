/* QA command channel: the test harness writes qa_cmd.txt into the game folder; this runs the
 * commands on the game thread (polled from a PeekMessageA hook, so it works in menus too).
 *   click x y      left click at UI coords (game screen space, 800x600 here)
 *   move x y       move the UI cursor
 *   cmd <text>     run an engine command (e.g. "+walk", "quit_game")
 *   wait <ms>      pause the queue
 *   place x y z    put the local player there, keeping its facing (no "does it fit" check)
 *   port n         host or join on UDP port n instead of 5198 (before the lobby; tools/qa/relay.py: the relay sits on 5198's place)
 *   caps [r i d]   log DirectPlay's send settings; first set dwNumSendRetries r, dwMaxSendRetryInterval i (ms), dwDropThresholdRate d (%)
 *   copies n ms    link_fix: n copies of each packet, ms apart (0: none), instead of the ini's; what link_fix learned about the players' lines is forgotten
 *   conn           log each player's connection as DirectPlay sees it
 *   restore        un-minimize the game window without activating it
 *   status         write qa_status.txt
 * Mouse input is injected at the engine's mouse event queue (FUN_00689480, the Looking Glass
 * mouse event {short x, short y, u8 type, u32 time, u8 buttons}), because input posted from
 * outside the process is not reliable for a background window. */
#include <windows.h>
#include <dplay8.h>
#include <stdio.h>
#include <string.h>
#include "MinHook.h"
#include "hook_enable.h"
#include "engine.h"
#include "common.h"
#include "fixes.h"

#define A_MOUSE_EVENT   0x689480   /* void (u32 xy, u32 type|time<<8, u32 time>>24|buttons<<8, u32) */
#define A_MOUSE_TIMEFN  0x86be28   /* u32 (*)(void): the mouse library's millisecond clock */
#define NET_PORT        0x78       /* u16, 5198: the port hosted on, and the one joined (0x684440, L"port") */
#define ME_MOTION 1
#define ME_LDOWN  2
#define ME_LUP    4

static char cmd_path[MAX_PATH], status_path[MAX_PATH];
static char queue[64][160];
static int q_n, q_i;
static double wait_until, last_tick;
static HWND game_wnd;

typedef BOOL(WINAPI *peek_t)(LPMSG, HWND, UINT, UINT, UINT);
static peek_t o_peek;
static WNDPROC o_wndproc;

/* The engine pauses its whole loop on WM_ACTIVATEAPP(FALSE). For tests with several instances on
 * one desktop, keep every instance running. */
static LRESULT CALLBACK hk_wndproc(HWND h, UINT m, WPARAM w, LPARAM l)
{
    if ((m == WM_ACTIVATEAPP && !w) || (m == WM_ACTIVATE && LOWORD(w) == WA_INACTIVE) || m == WM_KILLFOCUS) return 0;
    return CallWindowProcA(o_wndproc, h, m, w, l);
}

static void mouse_event_(int x, int y, int type, int buttons)
{
    typedef void(__cdecl *ev_t)(uint32_t, uint32_t, uint32_t, uint32_t);
    typedef uint32_t(__cdecl *tm_t)(void);
    uint32_t ts = (*(tm_t *)VA(A_MOUSE_TIMEFN))();
    ((ev_t)VA(A_MOUSE_EVENT))((uint16_t)x | ((uint32_t)(uint16_t)y << 16), (uint32_t)type | (ts << 8),
                              (ts >> 24) | ((uint32_t)buttons << 8), 0);
}

static BOOL CALLBACK find_wnd(HWND h, LPARAM l)
{
    DWORD pid;
    GetWindowThreadProcessId(h, &pid);
    if (pid == GetCurrentProcessId() && IsWindowVisible(h) && !GetWindow(h, GW_OWNER)) { *(HWND *)l = h; return FALSE; }
    return TRUE;
}

static void write_status(void)
{
    FILE *f = fopen(status_path, "w");
    if (!f) return;
    fprintf(f, "time %.0f\nsim %u\nlocal_player %d\n", now_ms(), sim_ms(), qa_local_player());
    fclose(f);
}

static void caps(const char *args)
{
    struct IDirectPlay8Peer *p = dplay_peer();
    if (!p) { logf_("qa: caps: no DirectPlay object"); return; }
    DPN_CAPS_EX c = { .dwSize = sizeof c };
    HRESULT got = p->lpVtbl->GetCaps(p, (DPN_CAPS *)&c, 0), set = 0;
    DWORD r, i, d;
    if (got == 0 && sscanf(args, "%lu %lu %lu", &r, &i, &d) == 3) {
        c.dwDropThresholdRate = d;
        c.dwNumSendRetries = r;
        c.dwMaxSendRetryInterval = i;
        set = p->lpVtbl->SetCaps(p, (DPN_CAPS *)&c, 0);
        got = p->lpVtbl->GetCaps(p, (DPN_CAPS *)&c, 0);
    }
    logf_("qa: caps: get %#lx set %#lx; connect %lu ms x %lu, keep-alive %lu ms, retries %lu, interval %lu ms, drop %lu %%, throttle %lu %%",
          got, set, c.dwConnectTimeout, c.dwConnectRetries, c.dwTimeoutUntilKeepAlive, c.dwNumSendRetries, c.dwMaxSendRetryInterval,
          c.dwDropThresholdRate, c.dwThrottleRate);
}

static void conn(void)
{
    struct IDirectPlay8Peer *p = dplay_peer();
    DPNID id[16];
    DWORD n = 16;
    HRESULT r = p ? p->lpVtbl->EnumPlayersAndGroups(p, id, &n, DPNENUM_PLAYERS) : -1;
    if (r != 0) { logf_("qa: conn: %#lx", r); return; }
    for (DWORD i = 0; i < n; i++) {
        DPN_CONNECTION_INFO c = { .dwSize = sizeof c };
        if (p->lpVtbl->GetConnectionInfo(p, id[i], &c, 0) != 0) continue;      /* ourselves */
        logf_("qa: conn: player %#lx: round trip %lu ms, throughput %lu (peak %lu) B/s, sent %lu + %lu packets, retried %lu, dropped %lu",
              id[i], c.dwRoundTripLatencyMS, c.dwThroughputBPS, c.dwPeakThroughputBPS, c.dwPacketsSentGuaranteed,
              c.dwPacketsSentNonGuaranteed, c.dwPacketsRetried, c.dwPacketsDropped);
    }
}

static void run(const char *c)
{
    int x, y, ms;
    float p[3];
    logf_("qa: %s", c);
    if (g_tel) fprintf(g_tel, "M,%.3f,%u,qa %s\n", now_ms(), sim_ms(), c);
    if (sscanf(c, "click %d %d", &x, &y) == 2) {
        mouse_event_(x, y, ME_MOTION, 0);
        mouse_event_(x, y, ME_LDOWN, 1);
        mouse_event_(x, y, ME_LUP, 0);
    } else if (sscanf(c, "move %d %d", &x, &y) == 2) {
        mouse_event_(x, y, ME_MOTION, 0);
    } else if (sscanf(c, "wait %d", &ms) == 1) {
        wait_until = now_ms() + ms;
    } else if (sscanf(c, "place %f %f %f", &p[0], &p[1], &p[2]) == 3) {
        int obj = qa_local_player();
        int16_t *fac = obj ? obj_facing(obj) : NULL;
        if (fac) {
            int16_t keep[3] = { fac[0], fac[1], fac[2] };
            obj_pos_update(obj, p, keep);
        } else {
            logf_("qa: place: no local player");
        }
    } else if (sscanf(c, "port %d", &x) == 1) {
        uint8_t *net = *(uint8_t **)VA(A_NET);
        if (!net || x <= 0 || x > 65535) { logf_("qa: port: no net object, or not a port"); return; }
        logf_("qa: port %u -> %d", FLD(net, NET_PORT, uint16_t), x);
        FLD(net, NET_PORT, uint16_t) = (uint16_t)x;
    } else if (strncmp(c, "cmd ", 4) == 0) {
        run_verb(c + 4);
    } else if (strncmp(c, "caps", 4) == 0) {
        caps(c + 4);
    } else if (sscanf(c, "copies %d %d", &x, &y) == 2) {
        link_copies(x, y);
    } else if (strcmp(c, "conn") == 0) {
        conn();
    } else if (strcmp(c, "restore") == 0) {
        if (!game_wnd) EnumWindows(find_wnd, (LPARAM)&game_wnd);
        if (game_wnd && IsIconic(game_wnd)) ShowWindow(game_wnd, SW_SHOWNOACTIVATE);
    } else if (strcmp(c, "activate") == 0) {
        if (game_wnd && o_wndproc) {
            CallWindowProcA(o_wndproc, game_wnd, WM_ACTIVATEAPP, TRUE, 0);
            CallWindowProcA(o_wndproc, game_wnd, WM_ACTIVATE, WA_ACTIVE, 0);
            CallWindowProcA(o_wndproc, game_wnd, WM_SETFOCUS, 0, 0);
        }
    } else if (strcmp(c, "status") == 0) {
        write_status();
    } else {
        logf_("qa: unknown command");
    }
}

static int qa_on;

static void tick(void)
{
    game_tick();
    if (!qa_on) return;
    double t = now_ms();
    if (t - last_tick < 50) return;
    last_tick = t;
    if (q_i >= q_n) {
        FILE *f = fopen(cmd_path, "r");
        if (!f) return;
        q_n = q_i = 0;
        while (q_n < 64 && fgets(queue[q_n], sizeof queue[0], f)) {
            queue[q_n][strcspn(queue[q_n], "\r\n")] = 0;
            if (queue[q_n][0] && queue[q_n][0] != '#') q_n++;
        }
        fclose(f);
        DeleteFileA(cmd_path);
    }
    while (q_i < q_n && t >= wait_until) run(queue[q_i++]);
    if (q_i >= q_n && q_n) { q_n = q_i = 0; write_status(); }
}

static BOOL WINAPI hk_peek(LPMSG m, HWND h, UINT a, UINT b, UINT r)
{
    static DWORD game_tid;
    if (!game_tid) {
        if (!game_wnd) EnumWindows(find_wnd, (LPARAM)&game_wnd);
        if (game_wnd) {
            game_tid = GetWindowThreadProcessId(game_wnd, NULL);
            if (qa_on) {
                o_wndproc = (WNDPROC)SetWindowLongPtrA(game_wnd, GWLP_WNDPROC, (LONG_PTR)hk_wndproc);
                if (o_wndproc) g_hooked++;
                logf_("qa: game window %p subclassed", (void *)game_wnd);
            }
        }
    }
    if (game_tid && GetCurrentThreadId() == game_tid) tick();
    return o_peek(m, h, a, b, r);
}

void qa_init(const char *dir, int enabled, int need_tick)
{
    qa_on = enabled;
    snprintf(cmd_path, sizeof cmd_path, "%sqa_cmd.txt", dir);
    snprintf(status_path, sizeof status_path, "%sqa_status.txt", dir);
    DeleteFileA(cmd_path);
    void *target = NULL;                /* only this one: MH_ALL_HOOKS would turn on any hook whose own enable failed */
    MH_STATUS s = MH_CreateHookApiEx(L"user32", "PeekMessageA", hk_peek, (void **)&o_peek, &target);
    s = hook_enable(s, target, (void **)&o_peek);
    if (s == MH_OK) g_hooked++;
    logf_("tick hook: %s%s%s", MH_StatusToString(s), need_tick ? ", fix ticks" : "", qa_on ? ", QA channel on" : "");
}

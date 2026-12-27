/* link_fix: a lost packet no longer stops everyone's movement for half a second or more. Two halves, both on the sending side:
 *  - DirectPlay's packets go out again, as exact copies, copy_ms, 3 x and 6 x copy_ms later (resend.h). DirectPlay itself repeats a lost
 *    packet only after ~2.5 round trips + 120 ms and sends nothing new meanwhile. A player whose line the copies would fill gets none (adapt.h);
 *  - its pauses between repeats stay <= RETRY_PAUSE_MS. Stock lets them grow to 5 s, so after an outage the link stays silent for
 *    up to 5 s more. RETRIES keeps the time until a silent player is dropped where it was (~30 s).
 * The hook sits on WSASendTo and touches only calls that come from dpnet.dll. */
#include <winsock2.h>
#include <windows.h>
#include <dplay8.h>
#include "MinHook.h"
#include "hook_enable.h"
#include "engine.h"
#include "common.h"
#include "fixes.h"
#include "resend.h"
#include "adapt.h"

#define RETRY_PAUSE_MS  1000
#define RETRIES         35
#define COPIES          3
#define COPY_MS         20

typedef int(WSAAPI *sendto_t)(SOCKET, LPWSABUF, DWORD, LPDWORD, DWORD, const struct sockaddr *, int, LPWSAOVERLAPPED,
                              LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static sendto_t o_sendto;
static CRITICAL_SECTION lock;           /* DirectPlay sends from its own threads too */
static rs_queue_t rs;
static int copies, copy_ms;
static unsigned send_failed;

/* The other players, as DirectPlay knows them. Only the game thread changes the table, under the lock; hk_sendto reads it there. */
#define PEERS 16
typedef struct { DPNID id; uint8_t ip[4], port[2]; int known, copies; adapt_t a; } peer_t;  /* ip, port: in network order; not known: gets all copies */
static peer_t peer[PEERS];
static int peers;
static unsigned stopped, elsewhere;     /* how often a player's copies were stopped; packets to an address no player has (all copies) */

struct IDirectPlay8Peer *dplay_peer(void)
{
    uint8_t *net = *(uint8_t **)VA(A_NET);
    return net ? FLD(net, NET_PEER, struct IDirectPlay8Peer *) : NULL;
}

int link_model(int *n, int *ms)
{
    if (!o_sendto) return 0;
    *n = copies;
    *ms = copy_ms;
    return RETRY_PAUSE_MS;
}

void link_copies(int n, int ms)
{
    if (!o_sendto) logf_("link_fix is off: no copies");
    EnterCriticalSection(&lock);
    copies = n;
    copy_ms = ms;
    for (int i = 0; i < peers; i++) {       /* everyone from the start again */
        peer[i].copies = n;
        peer[i].a = (adapt_t){ 0 };
    }
    LeaveCriticalSection(&lock);
}

static int copies_for(const struct sockaddr *to)     /* under the lock */
{
    const struct sockaddr_in *in = (const struct sockaddr_in *)to;
    for (int i = 0; to->sa_family == AF_INET && i < peers; i++)
        if (peer[i].known && !memcmp(peer[i].port, &in->sin_port, 2) && !memcmp(peer[i].ip, &in->sin_addr, 4))
            return peer[i].copies < copies ? peer[i].copies : copies;
    elsewhere++;
    return copies;
}

/* Where DirectPlay sends a player's packets. */
static void find_address(struct IDirectPlay8Peer *p, peer_t *e)
{
    struct IDirectPlay8Address *addr = NULL;
    WCHAR host[64] = L"";
    DWORD port = 0, size = sizeof host, type;
    HRESULT r = p->lpVtbl->GetPeerAddress(p, e->id, &addr, 0);
    if (r == 0) {
        r = addr->lpVtbl->GetComponentByName(addr, DPNA_KEY_HOSTNAME, host, &size, &type);
        size = sizeof port;
        if (r == 0) r = addr->lpVtbl->GetComponentByName(addr, DPNA_KEY_PORT, &port, &size, &type);
        addr->lpVtbl->Release(addr);
    }
    host[63] = 0;
    e->known = r == 0 && rs_ipv4((const uint16_t *)host, e->ip) && port;
    e->port[0] = (uint8_t)(port >> 8);
    e->port[1] = (uint8_t)port;
    logf_("link_fix: player %#lx: %s (%#lx)", e->id, e->known ? "address known" : "address unknown, always gets all copies", r);   /* not the address: people post their logs */
}

/* How each player's line is doing. DirectPlay is asked without the lock: its threads hold its own locks when they come to hk_sendto. */
static void look(void)
{
    static peer_t now_[PEERS];
    static int lines;
    struct IDirectPlay8Peer *p = dplay_peer();
    DPNID id[PEERS];
    DWORD n = PEERS;
    int m = 0;
    if (!p || p->lpVtbl->EnumPlayersAndGroups(p, id, &n, DPNENUM_PLAYERS) != 0) n = 0;
    for (DWORD i = 0; i < n; i++) {
        DPN_CONNECTION_INFO c = { .dwSize = sizeof c };
        if (p->lpVtbl->GetConnectionInfo(p, id[i], &c, 0) != 0) continue;       /* ourselves */
        peer_t *e = &now_[m++];
        int k = 0;
        while (k < peers && peer[k].id != id[i]) k++;
        if (k < peers) *e = peer[k];
        else { *e = (peer_t){ .id = id[i], .copies = copies }; find_address(p, e); }
        int was = e->copies;
        e->copies = ad_look(&e->a, now_ms(), c.dwRoundTripLatencyMS, c.dwPacketsRetried + c.dwPacketsDropped, copies);
        if (was && !e->copies) stopped++;
        if (e->copies != was && lines < 200) {
            lines++;
            logf_("link_fix: player %#lx: %d -> %d copies; round trip %lu ms, usual %.0f, repeats %lu", id[i], was, e->copies, c.dwRoundTripLatencyMS,
                  ad_usual(&e->a), c.dwPacketsRetried + c.dwPacketsDropped);
        }
        if (g_tel) fprintf(g_tel, "C,%.3f,%u,%lx,%lu,%.0f,%lu,%d\n", now_ms(), sim_ms(), id[i], c.dwRoundTripLatencyMS, ad_usual(&e->a),
                           c.dwPacketsRetried + c.dwPacketsDropped, e->copies);
    }
    EnterCriticalSection(&lock);
    memcpy(peer, now_, (size_t)m * sizeof peer[0]);
    peers = m;
    LeaveCriticalSection(&lock);
}

/* Where dpnet.dll is: looked up on the game thread only (it takes the loader's lock), every second, as COM may unload and reload it. */
static volatile uintptr_t dpnet_start, dpnet_size;
static void find_dpnet(void)
{
    HMODULE m = GetModuleHandleA("dpnet.dll");
    if ((uintptr_t)m == dpnet_start) return;
    dpnet_size = 0;
    dpnet_start = (uintptr_t)m;
    if (m) dpnet_size = ((IMAGE_NT_HEADERS *)((uint8_t *)m + ((IMAGE_DOS_HEADER *)m)->e_lfanew))->OptionalHeader.SizeOfImage;
}

static int WSAAPI hk_sendto(SOCKET s, LPWSABUF bufs, DWORD n, LPDWORD sent, DWORD flags, const struct sockaddr *to, int to_len,
                            LPWSAOVERLAPPED ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE done)
{
    if (to && copies > 0 && (uintptr_t)__builtin_return_address(0) - dpnet_start < dpnet_size) {
        uint8_t b[RS_BYTES];
        DWORD len = 0;
        for (DWORD i = 0; i < n && len <= RS_BYTES; i++) {
            if (len + bufs[i].len <= RS_BYTES) memcpy(b + len, bufs[i].buf, bufs[i].len);
            len += bufs[i].len;
        }
        EnterCriticalSection(&lock);
        if (rs_wanted(b, (int)len)) rs_sent(&rs, now_ms(), s, b, (int)len, to, to_len, copies_for(to), copy_ms);
        LeaveCriticalSection(&lock);
    }
    return o_sendto(s, bufs, n, sent, flags, to, to_len, ov, done);
}

static void send_copies(void)
{
    static rs_packet_t p;               /* game thread only */
    for (;;) {
        EnterCriticalSection(&lock);
        int got = rs_next(&rs, now_ms(), &p);
        LeaveCriticalSection(&lock);
        if (!got) return;
        WSABUF b = { (ULONG)p.len, (char *)p.data };
        DWORD n;
        if (o_sendto(p.sock, &b, 1, &n, 0, (struct sockaddr *)p.addr, p.addr_len, NULL, NULL) != 0) send_failed++;  /* the session ended */
    }
}

/* The game makes a new DirectPlay object per session, so tick() looks every second. The settings count from the next pause on (Observed). */
static void short_pauses(void)
{
    static struct IDirectPlay8Peer *refused;    /* tried once is enough */
    struct IDirectPlay8Peer *p = dplay_peer();
    if (!p) refused = NULL;
    if (p == refused) return;
    DPN_CAPS_EX c = { .dwSize = sizeof c };
    if (p->lpVtbl->GetCaps(p, (DPN_CAPS *)&c, 0) != 0) return;
    if (c.dwMaxSendRetryInterval == RETRY_PAUSE_MS && c.dwNumSendRetries == RETRIES) return;
    DWORD was = c.dwMaxSendRetryInterval, was_n = c.dwNumSendRetries;
    c.dwMaxSendRetryInterval = RETRY_PAUSE_MS;
    c.dwNumSendRetries = RETRIES;
    HRESULT r = p->lpVtbl->SetCaps(p, (DPN_CAPS *)&c, 0);
    DPN_CAPS_EX now = { .dwSize = sizeof now };
    if (r != 0 || p->lpVtbl->GetCaps(p, (DPN_CAPS *)&now, 0) != 0 || now.dwMaxSendRetryInterval != RETRY_PAUSE_MS || now.dwNumSendRetries != RETRIES) refused = p;
    logf_("link_fix: longest retry pause %lu -> %d ms, retries %lu -> %d: %#lx", was, RETRY_PAUSE_MS, was_n, RETRIES, r);
}

static void tick(void)
{
    static double next, next_look;
    send_copies();
    if (now_ms() >= next_look) { next_look = now_ms() + AD_EVERY; look(); }
    if (now_ms() < next) return;
    next = now_ms() + 1000;
    find_dpnet();
    short_pauses();
}

static const char *init(const char *ini)
{
    InitializeCriticalSection(&lock);
    if (!GetPrivateProfileIntA("T2MPFix", "link_fix", 1, ini)) return "off in T2MPFix.ini";
    copies = GetPrivateProfileIntA("T2MPFix", "link_copies", COPIES, ini);
    copy_ms = GetPrivateProfileIntA("T2MPFix", "link_copy_ms", COPY_MS, ini);
    if (copies < 0 || copies > RS_MAX_COPIES) copies = COPIES;
    if (copy_ms < 1 || copy_ms > 200) copy_ms = COPY_MS;
    void *target = NULL;
    MH_STATUS s = MH_CreateHookApiEx(L"ws2_32", "WSASendTo", hk_sendto, (void **)&o_sendto, &target);
    s = hook_enable(s, target, (void **)&o_sendto);
    if (s != MH_OK) { o_sendto = NULL; return "hook failed (WSASendTo)"; }
    g_hooked++;
    logf_("link_fix: %d copies, %d ms apart", copies, copy_ms);
    return NULL;
}

static void fix_exit(void)
{
    logf_("link_fix: copies sent %u (%u failed), left out: too late %u, over budget %u, queue full %u; stopped %u times; packets to an address no player has %u", rs.copied,
          send_failed, rs.late, rs.over_budget, rs.full, stopped, elsewhere);
}

const fix_t fix_link = { "link_fix", init, tick, fix_exit };

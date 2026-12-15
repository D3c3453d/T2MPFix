/* Host-side tests for hook_enable.h with a fake MinHook. gcc -O1 -I../src test_hook.c && ./a.out */
#include <stdio.h>

typedef enum { MH_OK, MH_ERROR_ALREADY_CREATED, MH_ERROR_MEMORY_PROTECT } MH_STATUS;
static void *enabled, *removed;         /* the target of the last call, NULL: not called */
static int enables, removes;
static MH_STATUS enable_result;
static MH_STATUS MH_EnableHook(void *t) { enabled = t; enables++; return enable_result; }
static MH_STATUS MH_RemoveHook(void *t) { removed = t; removes++; return MH_OK; }
#include "hook_enable.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void run(MH_STATUS created, MH_STATUS enable, MH_STATUS want, int want_enables, int want_removes, int want_orig)
{
    int target, trampoline;
    void *orig = created == MH_OK ? &trampoline : 0;    /* MH_CreateHook writes it only on success */
    enabled = removed = 0;
    enables = removes = 0;
    enable_result = enable;
    MH_STATUS s = hook_enable(created, &target, &orig);
    CHECK(s == want, "status %d, want %d", s, want);
    CHECK(enables == want_enables && (!enables || enabled == &target), "enabled %d times, target %p", enables, enabled);
    CHECK(removes == want_removes && (!removes || removed == &target), "removed %d times, target %p", removes, removed);
    CHECK((orig != 0) == want_orig, "orig %p", orig);
}

int main(void)
{
    run(MH_OK, MH_OK, MH_OK, 1, 0, 1);
    /* created, not enabled: gone from MinHook's list and reported as not hooked */
    run(MH_OK, MH_ERROR_MEMORY_PROTECT, MH_ERROR_MEMORY_PROTECT, 1, 1, 0);
    /* not created: somebody else's hook of that target is left alone */
    run(MH_ERROR_ALREADY_CREATED, MH_OK, MH_ERROR_ALREADY_CREATED, 0, 0, 0);
    int target, trampoline;
    void *orig = &trampoline;
    CHECK(hook_enable(MH_ERROR_ALREADY_CREATED, &target, &orig) == MH_ERROR_ALREADY_CREATED && orig == &trampoline,
          "a failed creation leaves *orig to the first hook's owner");
    printf(fails ? "hook: %d FAILED\n" : "hook: all passed\n", fails);
    return fails != 0;
}

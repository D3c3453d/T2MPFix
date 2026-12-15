/* Enabling a hook that MinHook just created, so that a failure leaves nothing behind (unit tested in
 * tests/test_hook.c; include MinHook.h first). Without this a hook that was created but not enabled stays in MinHook's
 * list, where a later MH_EnableHook(MH_ALL_HOOKS) turns it on although its owner reported "off", and *orig stays set
 * although the detour isn't in place: main.c and the fixes read a NULL orig as "not hooked".
 * *orig is cleared only together with the hook: the detours call it unconditionally. */
#pragma once

static inline MH_STATUS hook_enable(MH_STATUS created, void *target, void **orig)
{
    if (created != MH_OK) return created;
    MH_STATUS s = MH_EnableHook(target);
    if (s != MH_OK) {
        MH_RemoveHook(target);      /* a failed enable patched nothing (hook.c EnableHookLL) */
        *orig = 0;
    }
    return s;
}

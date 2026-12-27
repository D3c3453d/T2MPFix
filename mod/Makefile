# The release DLL is built by tools/build.sh (llvm-mingw in a container); this rule is the same command
# for a host that has i686-w64-mingw32-clang on PATH. `make test` runs the interpolation, damage-filter,
# hook-selection, send-rule, sender-class, netsim-schedule, packet-copy, copy-count and hook-failure tests with host gcc.
CC      = i686-w64-mingw32-clang
CFLAGS  = -O2 -mstackrealign -Wall -Wextra -Wno-unused-parameter -Isrc -Ithird_party/minhook/include
MH      = third_party/minhook/src/hook.c third_party/minhook/src/buffer.c third_party/minhook/src/trampoline.c \
          third_party/minhook/src/hde/hde32.c
SRC     = src/main.c src/proxy.c src/interp.c src/qa.c src/fix_send.c src/fix_recv.c src/fix_steer.c \
          src/fix_link.c src/fix_players.c src/fix_damage.c

build/dinput.dll: $(SRC) $(MH) src/common.h src/engine.h src/fixes.h src/interp.h src/damage.h src/send_rule.h \
                src/sender_class.h src/netsim.h src/resend.h src/adapt.h src/hook_enable.h src/dinput.def
	mkdir -p build
	$(CC) $(CFLAGS) -shared -o $@ $(SRC) $(MH) src/dinput.def -s -static -Wl,--no-insert-timestamp

build/test_interp: tests/test_interp.c src/interp.c src/interp.h
	mkdir -p build
	gcc -O1 -Wall -Isrc -o $@ tests/test_interp.c src/interp.c -lm

build/test_damage: tests/test_damage.c src/damage.h
	mkdir -p build
	gcc -O1 -Wall -Isrc -o $@ tests/test_damage.c

build/test_fixes: tests/test_fixes.c src/fixes.h
	mkdir -p build
	gcc -O1 -Wall -Isrc -o $@ tests/test_fixes.c

build/test_class: tests/test_class.c src/sender_class.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Isrc -o $@ tests/test_class.c

build/test_send: tests/test_send.c src/send_rule.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Isrc -o $@ tests/test_send.c -lm

build/test_resend: tests/test_resend.c src/resend.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Isrc -fsanitize=address,undefined -o $@ tests/test_resend.c

build/test_adapt: tests/test_adapt.c src/adapt.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Isrc -fsanitize=address,undefined -o $@ tests/test_adapt.c

build/test_netsim: tests/test_netsim.c src/netsim.h src/resend.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Wno-missing-field-initializers -Isrc -fsanitize=address -o $@ tests/test_netsim.c -lm

build/test_hook: tests/test_hook.c src/hook_enable.h
	mkdir -p build
	gcc -O1 -Wall -Wextra -Isrc -o $@ tests/test_hook.c

test: build/test_interp build/test_damage build/test_fixes build/test_send build/test_class build/test_netsim build/test_resend build/test_adapt build/test_hook
	./build/test_interp
	./build/test_damage
	./build/test_fixes
	./build/test_send
	./build/test_class
	./build/test_netsim
	./build/test_resend
	./build/test_adapt
	./build/test_hook

.PHONY: test

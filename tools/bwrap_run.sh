#!/usr/bin/env bash
# Stands in for "docker run" in build.sh on Linux and WSL, with bubblewrap (bwrap) instead of Docker: no daemon, no image, no VM.
#   tools/bwrap_run.sh --rm [-u <ignored>] -v <dir>:<dir>[:ro]... [-w <dir>] <image, ignored> <command...>
# The command sees the host's /usr read-only, the -v folders and nothing else: no home folder, no network, an empty environment.
# It runs as the caller. build.sh gives the same DLL with it as with Docker: the toolchain brings its own headers and libraries.
set -euo pipefail
die() { echo "bwrap_run.sh: $*" >&2; exit 125; }

mounts=() cwd=/
while [ $# -gt 0 ]; do
  case $1 in
    --rm) shift ;;
    -u) shift 2 ;;
    -w) cwd=$2; shift 2 ;;
    -v) spec=$2 how=--bind; shift 2
        case $spec in *:ro) spec=${spec%:ro} how=--ro-bind ;; esac
        [ -d "${spec%:*}" ] || die "no such folder: ${spec%:*}"
        mounts+=("$how" "${spec%:*}" "${spec##*:}") ;;
    -*) die "option not supported: $1" ;;
    *) break ;;
  esac
done
[ $# -ge 2 ] || die "see the usage in this file"
shift   # the image
command -v bwrap >/dev/null || die "bwrap not found (Debian and Ubuntu: the package bubblewrap)"
exec bwrap --unshare-all --die-with-parent --clearenv --setenv PATH /usr/bin:/bin \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --proc /proc --dev /dev --tmpfs /tmp "${mounts[@]}" --chdir "$cwd" "$@"

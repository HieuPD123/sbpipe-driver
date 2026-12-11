#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
umask 022
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if (( EUID != 0 )); then
    echo "Run with sudo in the Ubuntu VM." >&2
    exit 2
fi
if [[ $(uname -m) != x86_64 || $(uname -r) != 7.0.* ]] || (( $(nproc) < 2 )); then
    echo "Acceptance requires Ubuntu x86-64, Linux 7.0, and at least 2 online CPUs." >&2
    exit 2
fi
if [[ -e /sys/module/sbpipe || -e /sys/module/sbpipe_fault ]]; then
    echo "Close device descriptors and unload existing sbpipe modules first." >&2
    exit 2
fi

out=${1:-results/$(date -u +%Y%m%dT%H%M%SZ)-$$}
mkdir -p -- "$(dirname -- "$out")"
mkdir -- "$out"
out=$(realpath -- "$out")
exec > >(tee "$out/run.log") 2>&1
printf 'case\tresult\n' >"$out/results.tsv"

active_case=
loaded=
monitor=
tag=sbpipe-suite-$(date +%s)-$$

begin_case() {
    active_case=$1
    printf 'RUN %s\n' "$active_case"
}

pass_case() {
    printf '%s\tPASS\n' "$active_case" >>"$out/results.tsv"
    printf 'OK %s\n' "$active_case"
    active_case=
}

write_marker() {
    local marker="$tag $1"
    for ((i = 0; i < 50; ++i)); do
        printf '<6>%s\n' "$marker" >/dev/kmsg
        sleep 0.05
        if grep -Fq -- "$marker" "$out/dmesg-during.log"; then
            return 0
        fi
    done
    echo "Kernel log capture did not see marker $marker" >&2
    return 1
}

finish() {
    local status=$?
    trap - EXIT
    set +e
    if [[ -n $loaded ]]; then
        if ! rmmod "$loaded"; then
            echo "Cleanup failed to unload $loaded" >&2
            status=1
        fi
    fi
    if [[ -n $monitor ]]; then
        write_marker FINISH || status=1
        kill "$monitor" 2>/dev/null
        wait "$monitor" 2>/dev/null
        dmesg --color=never >"$out/dmesg.log" || status=1
        if grep -E -i '(^|[^[:alnum:]_])(oops|bug|warning)([^[:alnum:]_]|$)|K[AC]SAN:|possible circular locking dependency|scheduling while atomic' \
            "$out/dmesg-during.log" >"$out/kernel-findings.log"; then
            cat "$out/kernel-findings.log"
            echo "FAIL K01: kernel log contains a warning or fault" >&2
            status=1
            printf 'K01\tFAIL\n' >>"$out/results.tsv"
        elif (( status == 0 )); then
            printf 'K01\tPASS\n' >>"$out/results.tsv"
            echo 'OK K01: kernel log is clean'
        fi
    fi
    if [[ -n $active_case ]]; then
        printf '%s\tFAIL\n' "$active_case" >>"$out/results.tsv"
        printf 'FAIL %s (exit %d)\n' "$active_case" "$status" >&2
    fi
    printf 'Evidence: %s\n' "$out"
    exit "$status"
}

trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

{ uname -a; nproc; cat /etc/os-release; } | tee "$out/platform.log"
stdbuf -oL dmesg --follow-new --color=never >"$out/dmesg-during.log" &
monitor=$!
write_marker BEGIN

begin_case BUILD
# Clean first so build.log records actual compiler invocations.
make clean 2>&1 | tee "$out/clean.log"
make test-bin 2>&1 | tee "$out/test-build.log"
make module fault 2>&1 | tee "$out/module-build.log"
if grep -Ei '(^|[[:space:]])warning:' "$out/module-build.log"; then
    echo 'Module build emitted compiler warnings' >&2
    exit 1
fi
pass_case

wait_for_nodes() {
    for ((i = 0; i < 50; ++i)); do
        if [[ -c /dev/sbpipe0 && -c /dev/sbpipe1 ]]; then
            return 0
        fi
        sleep 0.05
    done
    echo 'Character device nodes did not appear' >&2
    return 1
}

load_module() {
    local name=$1 file=$2
    shift 2
    insmod "$file" "$@"
    loaded=$name
    wait_for_nodes
}

unload_module() {
    local name=$loaded
    rmmod "$name"
    loaded=
    for ((i = 0; i < 50; ++i)); do
        if [[ ! -e /dev/sbpipe0 && ! -e /dev/sbpipe1 && ! -e /sys/class/sbpipe ]]; then
            break
        fi
        sleep 0.05
    done
    [[ ! -e /dev/sbpipe0 && ! -e /dev/sbpipe1 && ! -e /sys/class/sbpipe && ! -e /sys/module/$name ]]
    if grep -Eq '^[[:space:]]*[0-9]+[[:space:]]+sbpipe$' /proc/devices; then
        echo 'sbpipe still registered in /proc/devices' >&2
        return 1
    fi
}

begin_case B00
if insmod ./sbpipe.ko capacity=63 >"$out/invalid-capacity.log" 2>&1; then
    loaded=sbpipe
    echo 'Module accepted capacity=63' >&2
    exit 1
fi
cat "$out/invalid-capacity.log"
grep -Eq 'Invalid (argument|parameters)' "$out/invalid-capacity.log"
[[ ! -e /sys/class/sbpipe && ! -e /dev/sbpipe0 && ! -e /dev/sbpipe1 ]]
load_module sbpipe ./sbpipe.ko
[[ $(</sys/module/sbpipe/parameters/capacity) == 4096 ]]
IFS=: read -r major0 minor0 </sys/class/sbpipe/sbpipe0/dev
IFS=: read -r major1 minor1 </sys/class/sbpipe/sbpipe1/dev
[[ $major0 =~ ^[0-9]+$ && $major0 == "$major1" && $minor0 == 0 && $minor1 == 1 ]]
[[ $(stat -c '%t:%T' /dev/sbpipe0) == "$(printf '%x:0' "$major0")" ]]
[[ $(stat -c '%t:%T' /dev/sbpipe1) == "$(printf '%x:1' "$major1")" ]]
unload_module
pass_case

begin_case N01
load_module sbpipe_fault ./tests/fault/sbpipe_fault.ko capacity=256
fault_status=0
timeout -k 3s 12s ./tests/sbpipe_test B04 >"$out/fault.log" 2>&1 || fault_status=$?
cat "$out/fault.log"
[[ $fault_status == 1 ]]
grep -Fxq 'B04_FAIL: writer blocked until the reader received SIGUSR1' "$out/fault.log"
unload_module
pass_case

load_module sbpipe ./sbpipe.ko capacity=256
[[ $(</sys/module/sbpipe/parameters/capacity) == 256 ]]
for test_id in B01 B02 B03 B04 B05 B06 B07 B08 B09 B11 S01; do
    begin_case "$test_id"
    test_timeout=12s
    [[ $test_id != S01 ]] || test_timeout=120s
    timeout -k 3s "$test_timeout" ./tests/sbpipe_test "$test_id"
    pass_case
done

begin_case B10
exec {held}<>/dev/sbpipe0
if rmmod sbpipe >"$out/busy-module.log" 2>&1; then
    loaded=
    echo 'rmmod unexpectedly succeeded while fd was open' >&2
    exit 1
fi
cat "$out/busy-module.log"
grep -Fq 'is in use' "$out/busy-module.log"
[[ -d /sys/module/sbpipe && -c /dev/sbpipe0 && -c /dev/sbpipe1 ]]
exec {held}>&-
unload_module
pass_case

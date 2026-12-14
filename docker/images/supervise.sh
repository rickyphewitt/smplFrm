#!/bin/bash
# Minimal process supervisor for the smplFrm container, sourced by
# entrypoint.sh. Needs bash 5.1+ for `wait -n -p`
# (https://www.gnu.org/software/bash/manual/bash.html#index-wait).
#
#   supervise_start NAME CMD [ARGS...]  start CMD in the background
#   supervise_wait                      block until a child exits or a stop
#                                       signal arrives, then stop the rest
#   supervise_run CMD [ARGS...]         run CMD to the end, but stop it and
#                                       exit 143 on SIGTERM or SIGINT
#
# Stopping the rest: SIGTERM to each remaining child, then up to
# SMPL_FRM_STOP_TIMEOUT seconds (default 8) for all of them together, then
# SIGKILL to the process group of any child still running. The default stays
# under Docker's 10 second stop timeout, so the supervisor exits on its own
# instead of being killed with exit 137. The Celery worker's warm shutdown
# waits for running tasks, and a library scan has no time limit, so without
# this deadline a failure could leave the container hanging.
#
# supervise_wait returns:
#   0  after SIGTERM or SIGINT (`docker stop`), once every child has exited.
#   N  the status of the first child that exited on its own. A child that
#      exits 0 still returns 1: none of them is meant to stop by itself.
# A non-zero exit lets a compose `restart:` policy bring the container back.

declare -A _supervise_names=()
_supervise_run_pid=""

_supervise_log() {
    echo "supervise: $*"
}

# PID 1 ignores signals it has no handler for, and bash runs a trap only
# after its foreground child ends. So a step run in the foreground, such as
# the worker's wait for migrations, would ignore `docker stop` until Docker
# kills it. Running it in the background and waiting on it lets the trap run
# at once. Returns the command's own status.
supervise_run() {
    "$@" &
    _supervise_run_pid=$!
    trap 'kill -TERM "$_supervise_run_pid" 2>/dev/null; exit 143' TERM INT
    local rc=0
    wait "$_supervise_run_pid" || rc=$?
    trap - TERM INT
    _supervise_run_pid=""
    return "$rc"
}

supervise_start() {
    local name=$1
    shift
    # Job control gives each child its own process group, so a SIGKILL after
    # the deadline also reaches its children (uv runs python as a child).
    set -m
    "$@" &
    set +m
    _supervise_names[$!]=$name
    _supervise_log "started $name (pid $!)"
}

supervise_wait() {
    local stopping=0 failed=0 status=0 pid="" child rc timer
    local timeout=${SMPL_FRM_STOP_TIMEOUT:-8}
    local -A running=()

    # At least 1: a 0 would SIGKILL every child without a graceful stop.
    if [[ ! $timeout =~ ^[1-9][0-9]*$ ]]; then
        _supervise_log "invalid SMPL_FRM_STOP_TIMEOUT '$timeout', using 8"
        timeout=8
    fi

    # PID 1 ignores signals it has no handler for, so this trap is what makes
    # `docker stop` work at all.
    trap 'stopping=1' TERM INT

    # Returns when any child exits, including one that exited before this
    # call, or when a trapped signal interrupts the wait.
    wait -n -p pid || status=$?

    if ((stopping)); then
        _supervise_log "stop signal received, stopping all processes"
    else
        failed=1
        _supervise_log "${_supervise_names[${pid:-0}]:-pid ${pid:-?}}" \
            "exited with status $status, stopping the rest"
        ((status != 0)) || status=1
    fi

    for child in "${!_supervise_names[@]}"; do
        # Already reaped and logged above. `wait -n -p` unsets pid on a signal.
        [[ $child == "${pid:-}" ]] && continue
        running[$child]=1
        kill -TERM "$child" 2>/dev/null || true
    done

    # The timer is one more child, so a single `wait -n` returns on whichever
    # comes first: a child exiting or the deadline.
    sleep "$timeout" &
    timer=$!

    while ((${#running[@]})); do
        pid=""
        rc=0
        wait -n -p pid "$timer" "${!running[@]}" || rc=$?
        if [[ -z $pid ]]; then
            # A signal interrupted `wait`; the children still run.
            continue
        fi
        if [[ $pid == "$timer" ]]; then
            for child in "${!running[@]}"; do
                _supervise_log "${_supervise_names[$child]} still running" \
                    "after ${timeout}s, sending SIGKILL"
                kill -KILL -- "-$child" 2>/dev/null ||
                    kill -KILL "$child" 2>/dev/null || true
            done
            timer=""
            # Reap the killed children.
            for child in "${!running[@]}"; do
                while true; do
                    rc=0
                    wait "$child" || rc=$?
                    # A signal interrupts `wait` (status > 128) before the
                    # child is reaped; wait again until it is.
                    if ((rc > 128)) && kill -0 "$child" 2>/dev/null; then
                        continue
                    fi
                    break
                done
                _supervise_log "${_supervise_names[$child]} exited with status $rc"
            done
            running=()
            break
        fi
        _supervise_log "${_supervise_names[$pid]} exited with status $rc"
        unset "running[$pid]"
    done

    if [[ -n $timer ]]; then
        kill "$timer" 2>/dev/null || true
        wait "$timer" 2>/dev/null || true
    fi
    _supervise_log "all processes stopped"

    if ((failed)); then
        return "$status"
    fi
    return 0
}

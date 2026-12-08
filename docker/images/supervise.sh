#!/bin/bash
# Minimal process supervisor for the smplFrm container, sourced by
# entrypoint.sh. Needs bash 5.1+ for `wait -n -p`
# (https://www.gnu.org/software/bash/manual/bash.html#index-wait).
#
#   supervise_start NAME CMD [ARGS...]  start CMD in the background
#   supervise_wait                      block until a child exits or a stop
#                                       signal arrives, then stop the rest
#
# supervise_wait returns:
#   0  after SIGTERM or SIGINT (`docker stop`), once every child has exited.
#   N  the status of the first child that exited on its own. A child that
#      exits 0 still returns 1: none of them is meant to stop by itself.
# A non-zero exit lets a compose `restart:` policy bring the container back.

declare -A _supervise_names=()

_supervise_log() {
    echo "supervise: $*"
}

supervise_start() {
    local name=$1
    shift
    "$@" &
    _supervise_names[$!]=$name
    _supervise_log "started $name (pid $!)"
}

supervise_wait() {
    local stopping=0 status=0 pid="" child rc

    # PID 1 ignores signals it has no handler for, so this trap is what makes
    # `docker stop` work at all.
    trap 'stopping=1' TERM INT

    # Returns when any child exits, including one that exited before this
    # call, or when a trapped signal interrupts the wait.
    wait -n -p pid || status=$?

    if ((stopping)); then
        _supervise_log "stop signal received, stopping all processes"
    else
        _supervise_log "${_supervise_names[${pid:-0}]:-pid ${pid:-?}}" \
            "exited with status $status, stopping the rest"
        ((status != 0)) || status=1
    fi

    for child in "${!_supervise_names[@]}"; do
        kill -TERM "$child" 2>/dev/null || true
    done
    for child in "${!_supervise_names[@]}"; do
        # Already reaped and logged above. `wait -n -p` unsets pid on a signal.
        [[ $child == "${pid:-}" ]] && continue
        while true; do
            rc=0
            wait "$child" || rc=$?
            # A second signal interrupts `wait` (status > 128) while the
            # child still runs; keep waiting until it is gone.
            if ((rc > 128)) && kill -0 "$child" 2>/dev/null; then
                continue
            fi
            break
        done
        _supervise_log "${_supervise_names[$child]} exited with status $rc"
    done
    _supervise_log "all processes stopped"

    if ((stopping)); then
        return 0
    fi
    return "$status"
}

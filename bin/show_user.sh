# Sourced by the bin/ start and stop scripts (not run on its own).
#
# The show runs as the user who owns $SYNCHRONIZED_LIGHTS_HOME, never as root.
# The gpio and audio groups give that user the hardware (lgpio uses
# /dev/gpiochip*), and every file the show writes (.sync caches, logs,
# state.cfg) stays writable by the API, which runs as the same user.
# Root-owned caches used to crash web-UI shows before their postshow.

# Owner of $SYNCHRONIZED_LIGHTS_HOME (GNU stat, then BSD stat)
lsp_show_user() {
    stat -c %U "$SYNCHRONIZED_LIGHTS_HOME" 2>/dev/null || stat -f %Su "$SYNCHRONIZED_LIGHTS_HOME"
}

# True when this script was started as root (an old root crontab, sudo) and
# hasn't re-run itself as the show user yet
lsp_started_as_root() {
    [ "$(id -u)" -eq 0 ] && [ -z "${LSP_AS_SHOW_USER:-}" ]
}

# Run a command as user $1, keeping the conda PATH (sudo's secure_path would
# replace it). runuser (root only, Linux) first: unlike sudo with use_pty it
# opens no pty, whose teardown could hang up the show loop left running in
# the background. Root switching users never prompts either way.
_lsp_as() {
    local owner=$1
    shift
    if command -v runuser >/dev/null 2>&1; then
        runuser -u "$owner" -- env PATH="$PATH" \
            SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" "$@"
    else
        sudo -E -H -u "$owner" env PATH="$PATH" \
            SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" "$@"
    fi
}

# Started as root: re-run this script as the show user.
# Call as: lsp_run_as_show_user "$@"
# LSP_AS_SHOW_USER stops a re-exec loop.
lsp_run_as_show_user() {
    lsp_started_as_root || return 0
    local owner
    owner=$(lsp_show_user)
    if [ -z "$owner" ] || [ "$owner" = "root" ]; then
        echo "⚠ $SYNCHRONIZED_LIGHTS_HOME is owned by root; running as root" >&2
        return 0
    fi
    # exec: no root parent is left behind (a stop pass would try to kill it)
    if command -v runuser >/dev/null 2>&1; then
        exec runuser -u "$owner" -- env PATH="$PATH" \
            SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" LSP_AS_SHOW_USER=1 \
            bash "$0" "$@"
    fi
    exec sudo -E -H -u "$owner" env PATH="$PATH" \
        SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" LSP_AS_SHOW_USER=1 \
        bash "$0" "$@"
}

# Run one command as the show user: directly when we aren't root.
lsp_show_cmd() {
    local owner
    if [ "$(id -u)" -eq 0 ] && owner=$(lsp_show_user) && [ -n "$owner" ] \
            && [ "$owner" != "root" ]; then
        _lsp_as "$owner" "$@"
    else
        "$@"
    fi
}

# This script's PID and every process above it: its caller (a start
# script), runuser/sudo, the login shell. Stop scripts must never kill these:
# a start run as root sits under `sudo env ... SYNCHRONIZED_LIGHTS_HOME=...
# bin/start_...`, whose command line matches the stop scripts' patterns, so
# killing it ended the whole session.
_lsp_ancestors() {
    local pid=$$ out=" "
    while [ -n "$pid" ] && [ "$pid" -gt 1 ] 2>/dev/null; do
        out="$out$pid "
        pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
    done
    echo "$out"
}
LSP_PROTECTED=$(_lsp_ancestors)

# True for the API: `uvicorn api.main:app` (systemd unit), `python -m api.main`
# and bin/start_api.sh's sudo/bash wrapper around it. The wrapper's command
# line holds the repo path and the conda env name (lightshowpi-neo), so the
# stop scripts' `pgrep -f lightshowpi` sweep used to kill it, and sudo passed
# the SIGTERM on to the API. Show stop scripts skip it (stop_lightshow_server
# stops the API on purpose and doesn't).
lsp_is_api() {
    local cmd
    cmd=$(ps -o args= -p "$1" 2>/dev/null) || return 1
    case "$cmd" in *api.main*) return 0 ;; esac
    return 1
}

# True for the button manager run by lightshowpi-buttons.service (its
# cgroup names the unit). It owns the buttons and the audio relay for every
# show, however started, so the show stop scripts leave it running.
lsp_is_button_service() {
    grep -q "lightshowpi-buttons.service" "${LSP_PROC_DIR:-/proc}/$1/cgroup" 2>/dev/null
}

# True for a PID a stop script must not kill (see _lsp_ancestors)
lsp_protected() {
    case "$LSP_PROTECTED" in *" $1 "*) return 0 ;; esac
    return 1
}

# kill that also reaches a leftover root-owned show (from before this change)
# without ever prompting: sudo -n fails instead of asking for a password.
lsp_kill() {
    kill "$@" 2>/dev/null || sudo -n kill "$@" 2>/dev/null
}

# Warn about show processes still running after a stop (e.g. root-owned ones
# that lsp_kill couldn't reach), so a stop never claims success silently.
# Args: PIDs to ignore (the caller and its parent script).
lsp_report_survivors() {
    local pid left tries
    # The show takes a moment to exit on SIGTERM (its exit handler sleeps 1 s)
    for tries in 1 2 3 4 5 6; do
        left=""
        for pid in $(pgrep -f "synchronized_lights.py"); do
            case " $* " in *" $pid "*) continue ;; esac
            lsp_protected "$pid" && continue
            left="$left $pid"
        done
        [ -z "$left" ] && break
        sleep 1
    done
    if [ -n "$left" ]; then
        echo "⚠ synchronized_lights.py still running (PID$left), probably started as root." >&2
        echo "  Stop it with: sudo pkill -f synchronized_lights.py" >&2
        return 1
    fi
    return 0
}

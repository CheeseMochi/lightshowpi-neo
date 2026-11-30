# Sourced by the bin/ start and stop scripts (not run on its own).
#
# The show runs as the user who owns $SYNCHRONIZED_LIGHTS_HOME, never as root.
# The gpio and audio groups give that user the hardware, and every file the
# show writes (.sync caches, logs, state.cfg) stays writable by the API, which
# runs as the same user. Root-owned caches used to crash web-UI shows.

# Owner of $SYNCHRONIZED_LIGHTS_HOME (GNU stat, then BSD stat)
lsp_show_user() {
    stat -c %U "$SYNCHRONIZED_LIGHTS_HOME" 2>/dev/null || stat -f %Su "$SYNCHRONIZED_LIGHTS_HOME"
}

# Started as root (an old root crontab, sudo): re-run this script as the show
# user. Call as: lsp_run_as_show_user "$@"
# Root switching users never prompts. env PATH=... keeps the conda python
# (sudo's secure_path would replace it). LSP_AS_SHOW_USER stops a re-exec loop.
lsp_run_as_show_user() {
    [ "$(id -u)" -eq 0 ] || return 0
    [ -z "${LSP_AS_SHOW_USER:-}" ] || return 0
    local owner
    owner=$(lsp_show_user)
    if [ -z "$owner" ] || [ "$owner" = "root" ]; then
        echo "⚠ $SYNCHRONIZED_LIGHTS_HOME is owned by root; running as root" >&2
        return 0
    fi
    exec sudo -E -H -u "$owner" env PATH="$PATH" \
        SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" LSP_AS_SHOW_USER=1 \
        bash "$0" "$@"
}

# kill that also reaches a leftover root-owned show (from before this change)
# without ever prompting: sudo -n fails instead of asking for a password.
lsp_kill() {
    kill "$@" 2>/dev/null || sudo -n kill "$@" 2>/dev/null
}

# Run one command as the show user: directly when we aren't root, through
# sudo -u (never prompts as root) when we are.
lsp_show_cmd() {
    local owner
    if [ "$(id -u)" -eq 0 ] && owner=$(lsp_show_user) && [ -n "$owner" ] \
            && [ "$owner" != "root" ]; then
        sudo -E -H -u "$owner" env PATH="$PATH" \
            SYNCHRONIZED_LIGHTS_HOME="$SYNCHRONIZED_LIGHTS_HOME" "$@"
    else
        "$@"
    fi
}

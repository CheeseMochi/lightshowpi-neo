#!/bin/bash
#
# Install and start lightshowpi-buttons.service: the button manager
# (py/buttonmanager.py) as its own systemd service, so the physical buttons
# and the audio relay work for every show however it was started (web UI,
# schedule, cron or by hand), and it comes back after a crash or reboot.
#
# Run as the show user (the owner of the repo), with the conda env active:
#   conda activate lightshowpi-neo
#   bin/install_buttons_service.sh            # asks for sudo to install
#   bin/install_buttons_service.sh --print    # only print the unit
#
# LSP_PYTHON overrides the python used (default: the one on PATH).

set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
HOME_DIR="$(dirname "$DIR")"
TEMPLATE="$HOME_DIR/systemd/lightshowpi-buttons.service"
UNIT=lightshowpi-buttons.service
SHOW_USER="$(id -un)"
PY="${LSP_PYTHON:-$(command -v python || true)}"

if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: run this as the show user, not root (it asks for sudo itself)" >&2
    exit 1
fi
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
    echo "ERROR: python not found. Activate the conda env first:" >&2
    echo "  conda activate lightshowpi-neo" >&2
    exit 1
fi
PY_BIN="$(dirname "$PY")"

# The template's /home/pi paths and user, replaced with this install's
render() {
    sed -e "s|/home/pi/miniconda3/envs/lightshowpi-neo/bin/python |$PY |g" \
        -e "s|/home/pi/miniconda3/envs/lightshowpi-neo/bin|$PY_BIN|g" \
        -e "s|/home/pi/lightshowpi|$HOME_DIR|g" \
        -e "s|^User=pi$|User=$SHOW_USER|" \
        "$TEMPLATE"
}

if [ "$1" = "--print" ]; then
    render
    exit 0
fi

# Wrong env (e.g. conda "base"): the service would crash-loop on import
if ! "$PY" -c "import gpiozero, requests" 2>/dev/null; then
    echo "ERROR: $PY can't import gpiozero (wrong python environment)." >&2
    echo "  Activate the show env first: conda activate lightshowpi-neo" >&2
    exit 1
fi

if ! id -nG "$SHOW_USER" | tr ' ' '\n' | grep -qx gpio; then
    echo "⚠ $SHOW_USER is not in the gpio group; the button manager needs it:" >&2
    echo "  sudo usermod -aG gpio $SHOW_USER   (then log out and back in)" >&2
fi

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
render > "$tmp"

# A button manager started by hand or by cron holds the GPIO pins, and the
# service's copy would fail to claim them
if pgrep -f "py/buttonmanager.py" >/dev/null; then
    echo "Stopping the button manager that's already running..."
    pkill -f "py/buttonmanager.py" || true
    sleep 2
fi

echo "Installing /etc/systemd/system/$UNIT (user $SHOW_USER, python $PY)"
sudo install -m 644 "$tmp" "/etc/systemd/system/$UNIT"
sudo systemctl daemon-reload
sudo systemctl enable --now "$UNIT"
sleep 2
systemctl --no-pager --lines=0 status "$UNIT" || true
echo
echo "Logs: journalctl -u $UNIT -f"

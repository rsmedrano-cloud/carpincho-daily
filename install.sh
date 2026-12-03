#!/usr/bin/env bash
# Carpincho Daily installer:
#   curl -fsSL https://raw.githubusercontent.com/rsmedrano-cloud/carpincho-daily/main/install.sh | bash
#
# What it does, in order (nothing needs root):
#   1. checks for git and curl;
#   2. installs uv (Astral's Python manager, into ~/.local/bin) if it's missing, after asking;
#      uv brings its own Python 3.11+ if the system one is older;
#   3. clones the repo into ~/carpincho-daily (or CARPINCHO_DIR), or updates it if it's already there;
#   4. installs the dependencies into the repo's own .venv;
#   5. starts `carpincho iniciar`, the step-by-step setup (config, timer, a first test edition).
set -euo pipefail

REPO="${CARPINCHO_REPO:-https://github.com/rsmedrano-cloud/carpincho-daily.git}"
DIR="${CARPINCHO_DIR:-$HOME/carpincho-daily}"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
ask() {  # ask "question" → 0 for yes (default), 1 for no; reads the terminal even under curl | bash
  local a; read -r -p "$1 [Y/n] " a </dev/tty || a=""
  case "$a" in [nN]*) return 1 ;; *) return 0 ;; esac
}

bold "Carpincho Daily · installer"
[ "$(uname -s)" = Linux ] || fail "Linux only for now (macOS might work by hand; the daily timer uses systemd)."
[ -r /dev/tty ] || fail "needs an interactive terminal."
for c in git curl; do
  command -v "$c" >/dev/null || fail "needs $c: install it with your package manager (apt/dnf/pacman install $c)."
done

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null; then
  echo "uv (a Python package manager from Astral) isn't installed. It goes into ~/.local/bin; no root needed."
  ask "Install uv now?" || fail "install uv yourself (https://docs.astral.sh/uv/) and run this again."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  command -v uv >/dev/null || fail "uv didn't end up in PATH; open a new terminal and run this again."
fi

if [ -d "$DIR/.git" ]; then
  bold "Updating $DIR"
  git -C "$DIR" pull --ff-only
elif [ -e "$DIR" ]; then
  fail "$DIR exists and isn't a clone of the repo. Move it, or set CARPINCHO_DIR=/another/path."
else
  bold "Downloading into $DIR"
  git clone --depth 1 "$REPO" "$DIR"
fi

cd "$DIR"
bold "Installing dependencies"
uv sync --frozen

bold "Setup"
uv run carpincho iniciar </dev/tty

cat <<EOF

Installed in $DIR. Useful commands (from that folder):
  uv run carpincho iniciar                     # run the setup again
  uv run carpincho edicion --prueba "test"     # a test edition into out/
  uv run carpincho lectura                     # what you finished, started, skipped
  git pull && uv sync                          # update
EOF

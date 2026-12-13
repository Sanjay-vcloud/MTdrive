#!/bin/sh
set -eu

case "$(uname -s)" in
    Darwin) echo "Setting up MTDrive for macOS" ;;
    Linux) echo "Setting up MTDrive for Linux" ;;
    *) echo "On Windows, use setup.cmd." >&2; exit 1 ;;
esac

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
uv_bin=$(command -v uv || true)
if [ -z "$uv_bin" ]; then
    uv_bin="${UV_INSTALL_DIR:-$HOME/.local/bin}/uv"
    if [ ! -x "$uv_bin" ]; then
        installer=$(mktemp)
        trap 'rm -f "$installer"' EXIT
        curl -fsSL https://astral.sh/uv/install.sh -o "$installer"
        UV_INSTALL_DIR=$(dirname "$uv_bin") sh "$installer"
    fi
fi
"$uv_bin" tool install --reinstall-package mtdrive --python 3.12 "$root[tui]"
bin_dir=$("$uv_bin" tool dir --bin)
"$bin_dir/mtdrive" configure
"$uv_bin" tool update-shell
echo "Open a new terminal and run: mtdrive -i"

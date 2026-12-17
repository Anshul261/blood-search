#!/bin/sh
set -eu

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir=${PREFIX:-"$HOME/.local"}/bin
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ is required"'
mkdir -p "$install_dir"
install -m 755 "$source_dir/super_search.py" "$install_dir/ssearch"
printf 'Installed %s/ssearch\n' "$install_dir"
printf 'Run ssearch doctor to check Blood and SQLite. Add %s to PATH if needed.\n' "$install_dir"

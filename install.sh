#!/bin/sh
set -eu

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir=${PREFIX:-"$HOME/.local"}/bin
library_dir=${PREFIX:-"$HOME/.local"}/lib/super-search
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ is required"'
mkdir -p "$install_dir" "$library_dir/assets"
install -m 755 "$source_dir/super_search.py" "$library_dir/super_search.py"
install -m 644 "$source_dir/refresh.py" "$source_dir/desktop.py" "$source_dir/commands.py" "$library_dir/"
install -m 644 "$source_dir/assets/"* "$library_dir/assets/"
ln -sf ../lib/super-search/super_search.py "$install_dir/ssearch"
printf 'Installed %s/ssearch\n' "$install_dir"
printf 'Run ssearch doctor to check Blood and SQLite. Add %s to PATH if needed.\n' "$install_dir"

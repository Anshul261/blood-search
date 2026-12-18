#!/bin/sh
set -eu

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir=${PREFIX:-"$HOME/.local"}/bin
library_dir=${PREFIX:-"$HOME/.local"}/lib/super-search
make -C "$source_dir/native"
mkdir -p "$install_dir" "$library_dir/assets"
install -m 755 "$source_dir/build/native/blood-search" "$source_dir/build/native/blood-search-ui" \
    "$source_dir/build/native/blood-search-office" "$library_dir/"
install -m 644 "$source_dir/assets/"* "$library_dir/assets/"
ln -sf ../lib/super-search/blood-search "$install_dir/ssearch"
ln -sf ../lib/super-search/blood-search "$install_dir/blood-search"
printf 'Installed %s/blood-search (ssearch is also available)\n' "$install_dir"
printf 'Run ssearch doctor to check Blood and SQLite. Add %s to PATH if needed.\n' "$install_dir"

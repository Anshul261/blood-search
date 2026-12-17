# Native Linux application

The installed application is compiled C++17. Blood's `bfd` handles filesystem
discovery and live filename matching; Blood's `bgrep` handles content search.
SQLite supplies the optional persistent filename index. GTK renders the launcher.

```sh
sudo apt install build-essential pkg-config libgtk-3-dev libsqlite3-dev libfontconfig1-dev
make -C native
build/native/blood-search doctor
build/native/blood-search live invoice ~/Documents
build/native/blood-search index ~/Documents
build/native/blood-search find invoice
build/native/blood-search app
```

`blood-search` and `blood-search-ui` are separate executables so CLI searches do not
load GTK. The installed application includes neither Python source nor a Python
runtime dependency.

The public Blood compiler is not available yet, so this is a Blood-powered
application rather than an application written entirely in Blood.

The production CLI preserves schema-2 indexes from the Python implementation.
Native refreshes add a small trigram-frequency cache to improve candidate
selection. Existing enabled Python timer units are migrated to the native binary.

For tests and benchmark instructions, see [development](../docs/development.md).
Release builds use GCC 11 for Ubuntu 22.04+/Debian 12+ C++ ABI compatibility.

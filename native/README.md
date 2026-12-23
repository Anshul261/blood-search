# Native Linux build

`make -C native` builds three programs from the Blood sources in
[`blood/`](../blood/) into `build/native`:

- `blood-search`, the command line
- `blood-search-ui`, the launcher, separate so that searches do not load GTK
- `blood-search-office`, which reads Office sensitivity labels

```sh
sudo apt install clang lld make libgtk-3-dev libsqlite3-dev libfontconfig1-dev
make -C native
build/native/blood-search doctor
build/native/blood-search index ~/Documents
build/native/blood-search find invoice
build/native/blood-search app
```

The build also needs the Blood compiler. See [development](../docs/development.md) for
that, tests and packaging, and [architecture](../docs/architecture.md) for how it works
and which parts are not Blood.

Indexes from the C++ and Python versions keep working. Enabled Python timers are
moved to the native program.

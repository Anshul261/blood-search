# Python reference implementation

This is the v0.4 implementation retained for differential testing, reproducible
historical demos and performance comparison.

The production application is now compiled from [`native/`](../../native/).
These Python files are not installed or included in the native Debian package.
The SQLite schema remains compatible in both directions.

To run the reference explicitly:

```sh
python3 reference/python/super_search.py --help
```

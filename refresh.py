"""Per-user scheduled refreshes. No process stays resident between scans."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def unit_name(database):
    key = hashlib.sha256(os.fsencode(database)).hexdigest()[:16]
    return f"super-search-refresh-{key}"


def systemd_arg(value):
    value = str(value)
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Systemd paths cannot contain control characters.")
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + value.replace("%", "%%").replace("$", "$$") + '"'


def unit_contents(database, minutes):
    if not 1 <= minutes <= 1440:
        raise ValueError("--minutes must be between 1 and 1440.")
    script = Path(__file__).resolve().with_name("super_search.py")
    command = " ".join(systemd_arg(arg) for arg in (
        sys.executable, script, "--db", database, "index", "--threads", "2"
    ))
    name = unit_name(database)
    service = (
        "[Unit]\nDescription=Refresh the Blood Search filename index\n\n"
        "[Service]\nType=oneshot\n"
        f"ExecStart={command}\n"
        "Nice=10\nIOSchedulingClass=idle\nUMask=0077\nTimeoutStartSec=infinity\n"
    )
    timer = (
        "[Unit]\nDescription=Refresh Blood Search every "
        f"{minutes} minutes\n\n[Timer]\nOnStartupSec=2min\n"
        f"OnUnitInactiveSec={minutes}min\nUnit={name}.service\n"
        "AccuracySec=15s\nRandomizedDelaySec=15s\n\n[Install]\nWantedBy=timers.target\n"
    )
    return {f"{name}.service": service, f"{name}.timer": timer}


def control(*args, check=True):
    result = subprocess.run(
        ["systemctl", "--user", *args], capture_output=True, text=True, timeout=30
    )
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or "The systemd user session is unavailable.")
    return result


def schedule_status(database):
    result = control(
        "show", unit_name(database) + ".timer",
        "--property=LoadState,ActiveState,UnitFileState,NextElapseUSecMonotonic",
        check=False,
    )
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return {
        "unit": unit_name(database) + ".timer",
        "available": result.returncode == 0,
        "enabled": values.get("UnitFileState") == "enabled",
        "active": values.get("ActiveState") == "active",
        "state": values.get("ActiveState", "unavailable"),
        "error": result.stderr.strip() if result.returncode else None,
    }


def atomic_write(path, content):
    fd, temporary = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def enable(database, minutes=5):
    import contextlib
    import super_search

    # Scheduling must never turn an unconfigured first run into a home-directory scan.
    with contextlib.closing(super_search.open_index(database)):
        pass
    units = unit_contents(database, minutes)
    control("show-environment")
    directory = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, content in units.items():
        atomic_write(directory / name, content)
    control("daemon-reload")
    control("enable", "--now", unit_name(database) + ".timer")
    control("restart", unit_name(database) + ".timer")


def disable(database):
    name = unit_name(database)
    control("disable", "--now", name + ".timer")
    control("stop", name + ".service")
    directory = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    for suffix in (".timer", ".service"):
        (directory / (name + suffix)).unlink(missing_ok=True)
    control("daemon-reload")


def run(args):
    if args.action == "enable":
        enable(args.db, args.minutes)
        print(f"Auto-refresh enabled every {args.minutes} minutes while your user session is running.")
    elif args.action == "disable":
        disable(args.db)
        print("Auto-refresh disabled.")
    else:
        print(json.dumps(schedule_status(args.db), indent=2))
    return 0

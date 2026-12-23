#!/usr/bin/env python3
"""Build a Debian package with checksum-verified Blood binaries."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()

TOOLS = {"bfd": "0.1.2", "bgrep": "0.1.7"}


def fetch(url):
    return subprocess.check_output([
        "curl", "--proto", "=https", "--tlsv1.2", "-fsSL", "--retry", "3",
        "--connect-timeout", "15", "--max-time", "120", url,
    ])


def bundle_tool(name, version, destination):
    archive = f"{name}-{version}-linux-x86_64-baseline.tar.gz"
    base = f"https://blood-lang.org/releases/{name}/v{version}"
    checksums = fetch(f"{base}/SHA256SUMS.txt").decode("ascii")
    expected = next(
        (line.split()[0] for line in checksums.splitlines()
         if len(line.split()) == 2 and line.split()[1].lstrip("*") == archive), None
    )
    if not expected:
        raise RuntimeError(f"No upstream checksum for {archive}")
    data = fetch(f"{base}/{archive}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected.lower():
        raise RuntimeError(f"Checksum mismatch for {archive}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        matches = [entry for entry in tar.getmembers()
                   if entry.isfile() and Path(entry.name).name == name]
        if len(matches) != 1:
            raise RuntimeError(f"Expected exactly one {name} binary in {archive}")
        with tar.extractfile(matches[0]) as binary:
            destination.write_bytes(binary.read())
    destination.chmod(0o755)
    return {"version": version, "archive": archive, "sha256": digest, "url": f"{base}/{archive}"}


def build(output):
    subprocess.run(["make", "-C", str(ROOT / "native"), "-j2"], check=True)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="super-search-deb-") as temporary:
        package = Path(temporary) / "package"
        app = package / "usr/lib/super-search"
        assets = app / "assets"
        assets.mkdir(parents=True)
        for name in ("blood-search", "blood-search-ui", "blood-search-office"):
            shutil.copy2(ROOT / "build/native" / name, app / name)
            (app / name).chmod(0o755)
            if b"GLIBC_ABI_DT_RELR" in (app / name).read_bytes():
                raise RuntimeError(f"{name} needs glibc 2.36. Build it with BLOOD_NO_RELR=1.")
        for name in ("desktop.css", "Geist.ttf", "Geist-OFL.txt"):
            shutil.copy2(ROOT / "assets" / name, assets / name)
        binaries = app / "bin"
        binaries.mkdir()
        manifest = {name: bundle_tool(name, version, binaries / name)
                    for name, version in TOOLS.items()}
        (app / "blood-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        commands = package / "usr/bin"
        commands.mkdir(parents=True)
        (commands / "ssearch").symlink_to("../lib/super-search/blood-search")
        (commands / "blood-search").symlink_to("../lib/super-search/blood-search")
        applications = package / "usr/share/applications"
        applications.mkdir(parents=True)
        shutil.copy2(ROOT / "packaging/super-search.desktop", applications / "blood-search.desktop")
        docs = package / "usr/share/doc/blood-search"
        docs.mkdir(parents=True)
        for source, target in (("LICENSE", "copyright"), ("README.md", "README.md"),
                               ("assets/Geist-OFL.txt", "Geist-OFL.txt"),
                               ("packaging/Blood-LICENSE", "Blood-LICENSE")):
            shutil.copy2(ROOT / source, docs / target)
        control = package / "DEBIAN"
        control.mkdir()
        installed = sum(path.stat().st_size for path in package.rglob("*") if path.is_file())
        (control / "control").write_text(
            f"Package: blood-search\nVersion: {VERSION}\nArchitecture: amd64\n"
            "Conflicts: super-search\nReplaces: super-search\n"
            "Maintainer: Anshul Raj <Anshul261@users.noreply.github.com>\n"
            "Section: utils\nPriority: optional\n"
            f"Installed-Size: {(installed + 1023) // 1024}\n"
            "Depends: libc6 (>= 2.34), libsqlite3-0 (>= 3.34), libfontconfig1, "
            "libgtk-3-0 (>= 3.24) | libgtk-3-0t64 (>= 3.24), "
            "libglib2.0-0 (>= 2.56) | libglib2.0-0t64 (>= 2.56)\n"
            "Recommends: systemd, dbus-user-session\n"
            "Homepage: https://github.com/Anshul261/blood-search\n"
            "Description: Blood Search, local file search with a compact index\n"
            " Native GTK application and CLI written in Blood, using its bfd and bgrep.\n"
            " No Python runtime is required.\n"
            " Includes optional per-user scheduled refreshes. No cloud service.\n"
        )
        target = output / f"blood-search_{VERSION}_amd64.deb"
        subprocess.run([
            "dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(package), str(target)
        ], check=True)
        checksum = hashlib.sha256(target.read_bytes()).hexdigest()
        target.with_suffix(".deb.sha256").write_text(f"{checksum}  {target.name}\n")
        print(json.dumps({"package": str(target), "download_bytes": target.stat().st_size,
                          "installed_payload_bytes": installed, "sha256": checksum}, indent=2))
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    build(parser.parse_args().output.resolve())

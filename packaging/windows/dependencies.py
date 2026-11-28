#!/usr/bin/env python3
"""Verified public build inputs; never execute downloaded code in this helper."""
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import urllib.request
from urllib.parse import urlparse
import zipfile

ROOT = Path(__file__).resolve().parents[2]
LOCK = Path(__file__).with_name("dependencies.lock.json")
BUILD = ROOT / "build/windows"
DOWNLOADS = BUILD / "downloads"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(url: str, sha256: str, destination: Path) -> Path:
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise ValueError("Invalid SHA256")
    if destination.exists():
        if digest(destination) != sha256:
            raise ValueError(f"Cache hash mismatch: {destination.name}; inspect/remove only this file")
        return destination
    if urlparse(url).scheme != "https":
        raise ValueError("HTTPS required")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=90) as response:
            if urlparse(response.url).scheme != "https":
                raise ValueError("HTTPS redirect required")
            with temporary.open("wb") as stream:
                shutil.copyfileobj(response, stream)
        if digest(temporary) != sha256:
            raise ValueError(f"Download hash mismatch: {destination.name}")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def safe_extract(archive: Path, destination: Path, strip_root: bool = False) -> None:
    """Only directories/ordinary files, no links/devices/traversal, bounded size."""
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        if sum(m.size for m in members) > 512 * 1024 * 1024:
            raise ValueError("Archive too large")
        prepared = []
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or "\\" in member.name or ":" in member.name:
                raise ValueError("Unsafe archive path")
            if not (member.isfile() or member.isdir()):
                raise ValueError("Links/devices are not accepted")
            parts = path.parts[1:] if strip_root else path.parts
            if parts:
                target = destination.joinpath(*parts)
                if not target.resolve().is_relative_to(destination.resolve()):
                    raise ValueError("Path leaves destination")
                prepared.append((member, target))
        for member, target in prepared:
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)


def prepare() -> None:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for artifact in lock["artifacts"]:
        fetch(artifact["url"], artifact["sha256"], DOWNLOADS / artifact["name"])
    rnnoise = BUILD / "deps/rnnoise"
    if rnnoise.exists():
        raise ValueError("deps/rnnoise already exists; use a fresh build/windows directory")
    safe_extract(DOWNLOADS / "rnnoise.tar.gz", rnnoise, strip_root=True)
    # Validate archive paths before extraction; autogen must find its model file.
    safe_extract(DOWNLOADS / "rnnoise-model.tar.gz", rnnoise)
    shutil.copy2(DOWNLOADS / "rnnoise-model.tar.gz", rnnoise / "rnnoise_data-0b50c45.tar.gz")
    include = BUILD / "deps/include/nlohmann"
    include.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DOWNLOADS / "json.hpp", include / "json.hpp")
    for package in lock["python_packages"]:
        # PyPI metadata selects URLs only; committed hashes are the trust anchor.
        with urllib.request.urlopen(
            f'https://pypi.org/pypi/{package["name"]}/{package["version"]}/json', timeout=30
        ) as response:
            metadata = json.load(response)
        for field, suffixes in [("wheel_sha256", ("win_amd64.whl", "none-any.whl")),
                                ("source_sha256", (".tar.gz",))]:
            matches = [item for item in metadata["urls"]
                       if item["digests"]["sha256"] == package[field]
                       and item["filename"].endswith(suffixes)]
            if len(matches) != 1:
                raise ValueError(f'Cannot resolve locked {field} for {package["name"]}')
            item = matches[0]
            fetch(item["url"], package[field], DOWNLOADS / item["filename"])


def licenses(stage: Path, python_home: Path, msys: Path) -> None:
    """Retain upstream license files in full, including Tcl/Tk and bootloader."""
    target = stage / "licenses"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", target / "nvclean-GPL-3.0.txt")
    shutil.copy2(BUILD / "deps/rnnoise/COPYING", target / "RNNoise-COPYING.txt")
    shutil.copy2(BUILD / "deps/rnnoise/AUTHORS", target / "RNNoise-AUTHORS.txt")
    shutil.copy2(DOWNLOADS / "json.hpp", target / "nlohmann-json-header-with-MIT.txt")
    py_license = python_home / "LICENSE.txt"
    if not py_license.is_file():
        raise ValueError("CPython LICENSE.txt missing")
    shutil.copy2(py_license, target / "Python-LICENSE.txt")
    archives = list(DOWNLOADS.glob("*.tar.*")) + list(DOWNLOADS.glob("*.whl"))
    for archive in archives:
        out = target / archive.name.replace(".", "_")
        count = 0
        if archive.suffix == ".whl":
            with zipfile.ZipFile(archive) as zip_file:
                entries = [(name, zip_file.read(name)) for name in zip_file.namelist()
                           if not name.endswith("/") and is_license(name)]
        else:
            with tarfile.open(archive) as tar:
                entries = [(m.name, tar.extractfile(m).read()) for m in tar
                           if m.isfile() and is_license(m.name) and m.size < 2_000_000]
        for name, data in entries:
            out.mkdir(parents=True, exist_ok=True)
            # Archive path is used only as label; output names never traverse.
            (out / (str(count) + "-" + PurePosixPath(name).name)).write_bytes(data)
            count += 1
    for name in ("tcl-source_tar_gz", "tk-source_tar_gz", "pyinstaller-6_12_0_tar_gz"):
        if not (target / name).exists():
            raise ValueError(f"Missing required third-party notices: {name}")
    # GCC Runtime Library Exception permits eligible target code. Keep the
    # compiler/runtime notices in full and record exact package versions.
    native_notices = target / "UCRT64"
    found = 0
    for base in (msys / "ucrt64/share/licenses", msys / "usr/share/licenses"):
        if base.is_dir():
            for package in base.iterdir():
                if package.is_dir() and any(s in package.name.lower() for s in ("gcc", "mingw", "winpthread")):
                    shutil.copytree(package, native_notices / package.name, dirs_exist_ok=True)
                    found += 1
    if not found:
        raise ValueError("No native toolchain license notices found")
    shutil.copy2(Path(__file__).with_name("THIRD-PARTY.txt"), target / "README.txt")
    shutil.copy2(Path(__file__).with_name("MODEL-LICENSE.md"), target / "MODEL-LICENSE.md")


def is_license(name: str) -> bool:
    base = PurePosixPath(name).name.lower()
    return base.startswith(("license", "licence", "copying", "copyright"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "licenses"])
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--python-home", type=Path)
    parser.add_argument("--msys", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    else:
        if not all((args.stage, args.python_home, args.msys)):
            parser.error("licenses needs --stage --python-home --msys")
        licenses(args.stage, args.python_home, args.msys)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bundle actual tracked working-tree sources and exact RNNoise/model inputs."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

from dependencies import BUILD, DOWNLOADS, ROOT, LOCK, digest


def create(stage, version):
    source = stage / "SOURCE"
    if source.exists():
        raise ValueError("SOURCE already exists; refusing to mix revisions")
    app = source / "nvclean"
    app.mkdir(parents=True)
    # Include tracked actual working-tree contents: cherry-picked integration
    # sources, not main or a remote URL. No ignored caches, .git or credentials.
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in filter(None, names):
        path = ROOT / name
        if path.is_symlink():
            raise ValueError(f"Symlink in source tree: {name}")
        if path.is_file():
            destination = app / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
    for required in ("windows/engine/CMakeLists.txt", "windows/gui/main.py", "packaging/windows/build.ps1"):
        if not (app / required).is_file():
            raise ValueError(f"Source not tracked/integrated: {required}")
    deps = source / "dependencies"
    deps.mkdir()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for artifact in lock["artifacts"]:
        if artifact["kind"] == "source":
            archive = DOWNLOADS / artifact["name"]
            if digest(archive) != artifact["sha256"]:
                raise ValueError("Source checksum mismatch")
            shutil.copy2(archive, deps / archive.name)
    # Build wheels plus their exact source (PyInstaller bootloader exception,
    # hooks and freeze tooling) accompany the binary for offline rebuilding.
    for package in lock["python_packages"]:
        for field, suffix in (("wheel_sha256", ".whl"), ("source_sha256", ".tar.gz")):
            matches = [p for p in DOWNLOADS.glob("*" + suffix) if digest(p) == package[field]]
            if len(matches) != 1:
                raise ValueError(f'Missing exact build input: {package["name"]} {field}')
            shutil.copy2(matches[0], deps / matches[0].name)
    shutil.copy2(BUILD / "build-manifest.json", source / "build-manifest.json")
    (source / "README.txt").write_text(
        "nvclean exact corresponding source for this installer (GPL-3.0-or-later).\n"
        "Application source: nvclean/. RNNoise/model and header: dependencies/.\n"
        "Original build inputs are hash-locked in nvclean/packaging/windows/.\n"
        "Copy dependencies/* into nvclean/build/windows/downloads/ to seed cache.\n"
        "Build on native Windows x64 using the README instructions and manifest.\n"
        "MSYS2 toolchain/runner packages are rolling; consult build-manifest.json.\n"
        "No bit-identical-build or real-audio-validation claim is made.\n"
        "No VB-CABLE or third-party driver is included.\n", encoding="utf-8")
    files = [p for p in source.rglob("*") if p.is_file()]
    sums = "".join(f"{digest(p)}  {p.relative_to(source).as_posix()}\n" for p in sorted(files))
    (source / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    output = ROOT / "dist" / f"nvclean-{version}-windows-x64-source.zip"
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, "nvclean-source/" + path.relative_to(source).as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    create(args.stage, args.version)

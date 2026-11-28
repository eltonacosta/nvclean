#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve only app-owned MinGW imports; reject accidental MSYS/PATH dependencies."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess

# Windows system components are not redistributed. Unknown DLLs fail closed.
SYSTEM = set("""kernel32.dll user32.dll advapi32.dll ole32.dll oleaut32.dll
shell32.dll shlwapi.dll uuid.dll winmm.dll avrt.dll mmdevapi.dll propsys.dll
comdlg32.dll comctl32.dll gdi32.dll gdi32full.dll ntdll.dll ucrtbase.dll
msvcrt.dll ws2_32.dll bcrypt.dll crypt32.dll secur32.dll rpcrt4.dll version.dll
winspool.drv dwmapi.dll dwrite.dll d2d1.dll dxgi.dll d3d11.dll setupapi.dll
cfgmgr32.dll iphlpapi.dll powrprof.dll psapi.dll imm32.dll usp10.dll wintrust.dll
netapi32.dll userenv.dll normaliz.dll dnsapi.dll wtsapi32.dll hid.dll winhttp.dll
mswsock.dll wininet.dll urlmon.dll mpr.dll authz.dll uxtheme.dll msimg32.dll
""".split())


def imports(binary: Path, objdump: Path) -> list[str]:
    result = subprocess.run([str(objdump), "-p", str(binary)], check=True,
                            capture_output=True, text=True)
    return re.findall(r"DLL Name:\s*(\S+)", result.stdout)


def copy_closure(binary: Path, destination: Path, msys: Path, seen: set) -> None:
    objdump = msys / "ucrt64/bin/objdump.exe"
    key = (binary.resolve(), destination.resolve())
    if key in seen:
        return
    seen.add(key)
    for name in imports(binary, objdump):
        lower = name.lower()
        if lower in SYSTEM or lower.startswith(("api-ms-win-", "ext-ms-win-")):
            continue
        if lower.startswith("msys-") or lower == "cygwin1.dll":
            raise ValueError(f"Non-native MSYS import: {name}")
        if Path(name).name != name or "/" in name or "\\" in name:
            raise ValueError("Invalid DLL import")
        source = msys / "ucrt64/bin" / name
        if not source.is_file():
            raise ValueError(f"Unresolved native dependency: {name} from {binary.name}")
        output = destination / name
        if not output.exists():
            shutil.copy2(source, output)
        copy_closure(output, destination, msys, seen)


def prepare_engine_runtime(prefix: Path, engine_directory: Path, msys: Path) -> Path:
    """Producer/consumer contract: prefix/native to engine-runtime/native.

    Called before CTest, not merely at final packaging. Native imports are
    resolved now, so a runner PATH cannot hide a broken real-DLL fixture.
    """
    source = prefix / 'native/rnnoise.dll'
    if not source.is_file():
        raise ValueError('RNNOISE_ROOT/native/rnnoise.dll is missing')
    engine = engine_directory / 'nvclean-engine.exe'
    if not engine.is_file():
        raise ValueError('Built engine missing before runtime preparation')
    native = engine_directory / 'native'
    native.mkdir(parents=True, exist_ok=True)
    target = native / 'rnnoise.dll'
    shutil.copy2(source, target)
    seen = set()
    copy_closure(engine, engine_directory, msys, seen)
    copy_closure(target, native, msys, seen)
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--engine-directory", type=Path)
    parser.add_argument("--rnnoise-root", type=Path)
    parser.add_argument("--msys", required=True, type=Path)
    args = parser.parse_args()
    if args.engine_directory:
        if not args.rnnoise_root:
            parser.error('--engine-directory needs --rnnoise-root')
        prepare_engine_runtime(args.rnnoise_root, args.engine_directory, args.msys)
        return
    if not args.stage:
        parser.error('--stage or --engine-directory required')
    seen = set()
    copy_closure(args.stage / "nvclean-engine.exe", args.stage, args.msys, seen)
    copy_closure(args.stage / "native/rnnoise.dll", args.stage / "native", args.msys, seen)
    # Keep all native dependencies available in native/ as required by the
    # explicit DLL search directory, and at root when PE loader needs them.
    for dll in args.stage.glob("*.dll"):
        shutil.copy2(dll, args.stage / "native" / dll.name)


if __name__ == "__main__":
    main()

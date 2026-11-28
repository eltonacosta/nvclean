#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
[[ ${MSYSTEM:-} == UCRT64 ]] || { echo 'UCRT64 shell required' >&2; exit 1; }
root=$(cd "$(dirname "$0")/../.." && pwd)
src="$root/build/windows/deps/rnnoise"
prefix="$root/build/windows/rnnoise"
[[ -f "$src/src/rnnoise_data.c" && -f "$src/rnnoise_data-0b50c45.tar.gz" ]] || {
    echo 'Run dependencies.py prepare first (verified model required)' >&2; exit 1;
}
cd "$src"
# download_model.sh sees the hash-verified archive already in place. No network
# fetch occurs here. Disable host-specific instruction sets for x64 portability.
./autogen.sh
./configure --host=x86_64-w64-mingw32 --prefix="$prefix" \
    --enable-shared --disable-static --disable-examples --disable-doc \
    --disable-x86-rtcd CFLAGS='-O2 -fno-fast-math' LDFLAGS='-static-libgcc'
# Building only the library avoids training executables and their dependencies.
make -j2 librnnoise.la
make install-libLTLIBRARIES install-includeHEADERS
mapfile -t dlls < <(find "$prefix/bin" -maxdepth 1 -iname '*rnnoise*.dll' -type f)
[[ ${#dlls[@]} == 1 ]] || { echo 'Expected one RNNoise DLL' >&2; exit 1; }
mkdir -p "$prefix/native"
cp "${dlls[0]}" "$prefix/native/rnnoise.dll"
objdump -p "$prefix/native/rnnoise.dll" > "$prefix/exports.txt"
for name in rnnoise_get_frame_size rnnoise_create rnnoise_destroy rnnoise_process_frame; do
    grep -Eq "[[:space:]]$name$" "$prefix/exports.txt" || {
        echo "Missing RNNoise export: $name" >&2; exit 1;
    }
done
objdump -f "$prefix/native/rnnoise.dll" | grep -q 'pei-x86-64'

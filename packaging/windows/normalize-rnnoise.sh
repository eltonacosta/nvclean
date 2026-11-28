#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Shared producer layout contract: do not expose Libtool's versioned basename.
set -euo pipefail
prefix=${1:?RNNoise prefix required}
mapfile -t dlls < <(find "$prefix/bin" -maxdepth 1 -iname '*rnnoise*.dll' -type f)
[[ ${#dlls[@]} == 1 ]] || { echo 'Expected one Libtool RNNoise DLL' >&2; exit 1; }
mkdir -p "$prefix/native"
cp "${dlls[0]}" "$prefix/native/rnnoise.dll"

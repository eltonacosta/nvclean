# SPDX-License-Identifier: GPL-3.0-or-later
"""Motor falso de teste: não importa APIs de áudio nem abre dispositivos."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import HELLO, response, state


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "normal"
    for raw in sys.stdin.buffer:
        message = json.loads(raw)
        if mode == "hang":
            time.sleep(20)
            return
        if mode == "oversize":
            sys.stdout.buffer.write(b"x" * (64 * 1024 + 1) + b"\n")
            sys.stdout.buffer.flush()
            return
        if mode == "partial":
            sys.stdout.buffer.write(b'{"v":1')
            sys.stdout.buffer.flush()
            return
        method = message["method"]
        if method == "hello":
            result = HELLO
        elif method == "shutdown":
            result = state()
        else:
            result = state()
        sys.stdout.buffer.write(response(message["id"], result))
        sys.stdout.buffer.flush()
        if method == "shutdown":
            return


if __name__ == "__main__":
    main()

"""Windows only, no start/device/audio calls. Run against the real engine EXE.

Protocol framing, safe IDs, state/errors, idle shutdown/EOF and an unread stdout.
The temporary LOCALAPPDATA contains only fictional preferences.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import errno


def close_exited_pipe(pipe):
    """Only after wait/kill+wait: buffered Win32 flush may see a dead pipe."""
    if pipe is None:
        return
    try:
        pipe.close()
    except OSError as error:
        if error.errno not in (errno.EINVAL, errno.EPIPE, errno.EBADF):
            raise


def request(i, method, params=None, v=1):
    return json.dumps(dict(v=v, id=i, method=method, params=params or {})) + "\n"


def run(engine, env, text):
    p = subprocess.run([engine, "serve", "--stdio"], input=text.encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=8)
    lines = p.stdout.splitlines()
    assert all(len(line) <= 65536 for line in lines), "oversized output"
    output = [json.loads(line) for line in lines]
    return p, output


def main(engine):
    with tempfile.TemporaryDirectory(prefix="nvclean-stdio-fixture-") as temp:
        env = dict(os.environ, LOCALAPPDATA=temp)
        p, output = run(engine, env, request(1, "hello") + request(2, "status") + request(3, "shutdown"))
        assert p.returncode == 0, p.stderr
        responses = {x["id"]: x for x in output if "id" in x}
        assert responses[1]["result"]["protocol_version"] == 1
        assert len(responses[1]["result"]["capabilities"]["methods"]) == 13
        for i in (2, 3):
            s = responses[i]["result"]
            assert s["phase"] == "idle" and not s["available"] and not s["effect_requested"] and s["intensity"] == 0
        assert not list(Path(temp).rglob("config.json")), "idle must not write config"
        text = request(1, "hello", v=2) + request(2, "on") + request(3, "intensity", {"value": .6}) + request(4, "off") + request(5, "hello", {"extra": 1}) + request(6, "shutdown")
        p, output = run(engine, env, text)
        responses = {x["id"]: x for x in output if "id" in x}
        assert p.returncode == 0, p.stderr
        for i, code in [(1, "E_PROTOCOL_VERSION"), (2, "E_NOT_RUNNING"), (3, "E_NOT_RUNNING"), (4, "E_NOT_RUNNING"), (5, "E_INVALID_ARGUMENT")]:
            assert not responses[i]["ok"] and responses[i]["error"]["code"] == code
        for bad in ["{bad}\n", request(0, "hello"), request(9007199254740992, "hello"), request(1, "hello") * 2,
                    '{"v":1,"id":1,"id":2,"method":"hello","params":{}}\n',
                    '{"v":1,"id":1,"method":"intensity","params":{"value":NaN}}\n', "x" * 65537 + "\n"]:
            p, output = run(engine, env, bad)
            assert p.returncode == 2, (p.returncode, p.stderr, bad[:80])
            assert all(x.get("id", 1) is not None for x in output)
        p, _ = run(engine, env, "")
        assert p.returncode == 0, p.stderr
        # Keep stdin open and never read stdout. A bounded writer must stop itself;
        # no termination by the test unless it fails its deadline.
        p = subprocess.Popen([engine, "serve", "--stdio"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        start = time.monotonic()
        try:
            for i in range(1, 800):
                try:
                    p.stdin.write(request(i, "status").encode())
                    p.stdin.flush()
                except (BrokenPipeError, OSError):
                    break
                time.sleep(.004)
            p.wait(timeout=6)
            assert time.monotonic() - start < 10
            assert p.returncode != 0, "stdout stall should be explicit"
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            close_exited_pipe(p.stdin)
            close_exited_pipe(p.stdout)
            close_exited_pipe(p.stderr)
        print("stdio/EOF/shutdown/stalled-writer checks passed; no audio started")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Run on Windows x64 with the packaged engine; not a fake audio test")
    main(str(Path(sys.argv[1]).resolve(strict=True)))

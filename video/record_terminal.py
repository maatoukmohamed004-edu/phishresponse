"""Record a GENUINE run of `uv run python agents.py` as an asciicast v2 file (what `asciinema rec` produces).

The command runs in a real pseudo-terminal of fixed size; every output chunk is stored with its real timestamp.
Nothing is edited: the cast is later rendered with agg and only sped up (x4) by ffmpeg.

  python video/record_terminal.py video/out/agents.cast
"""
import fcntl
import json
import os
import pty
import select
import struct
import sys
import termios
import time

COLS, ROWS = 140, 33
# the genuine run; `fold -s` only breaks long lines at spaces for display (no mid-word wraps)
SHOWN = "uv run python agents.py | fold -s -w 138"
CMD = ["bash", "-c", "PYTHONUNBUFFERED=1 uv run python agents.py 2>&1 | fold -s -w 138"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(out_path: str) -> None:
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "TERM": "xterm-256color", "COLUMNS": str(COLS), "LINES": str(ROWS)}
    pid, fd = pty.fork()
    if pid == 0:  # child: the real command, in the project folder
        os.chdir(ROOT)
        os.execvpe(CMD[0], CMD, env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    t0 = time.time()
    events = []
    events.append([0.0, "o", f"\x1b[1;32m$\x1b[0m {SHOWN}\r\n"])
    while True:
        r, _, _ = select.select([fd], [], [], 0.5)
        if fd in r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            events.append([round(time.time() - t0 + 0.3, 4), "o", data.decode("utf-8", "replace")])
        else:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                break
    _, status = os.waitpid(pid, 0) if not events or True else (0, 0)
    elapsed = time.time() - t0
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"version": 2, "width": COLS, "height": ROWS, "timestamp": int(t0),
                            "command": SHOWN, "env": {"TERM": "xterm-256color"}}) + "\n")
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"recorded {len(events)} chunks in {elapsed:.1f} s -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1])

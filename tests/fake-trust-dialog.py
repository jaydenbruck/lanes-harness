"""Draws Claude Code's folder trust dialog the way Claude Code 2.1.353 does (cursor-addressed rows, the selection
opening on "No, exit", only the marker redrawn when it moves) and records what was chosen. Then it waits like an agent
at its prompt, ending its "turn" with a question so a launcher wake can be observed."""
import os
import sys

if os.name == "nt":
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.SetConsoleMode(kernel.GetStdHandle(-10), 0x0200 | 0x0080)
else:
    import tty
    tty.setraw(sys.stdin.fileno())

lane_dir = os.environ.get("LANES_LANE_DIR") or "."
out = lambda s: (sys.stdout.write(s), sys.stdout.flush())
out("\x1b[2J\x1b[3;2HTrust\x1b[1Cthis\x1b[1Cfolder?\x1b[5;2H" + os.getcwd().replace(" ", "\x1b[1C") +
    "\x1b[7;2HFiles\x1b[1Chere\x1b[1Ccan\x1b[1Crun\x1b[1Ccode\x1b[1Cwithout\x1b[1Casking."
    "\x1b[9;2H\u276f\x1b[1CNo,\x1b[1Cexit\x1b[10;4HYes,\x1b[1CI\x1b[1Ctrust\x1b[1Cthis\x1b[1Cfolder"
    "\x1b[12;2Henter\x1b[1Cto\x1b[1Cconfirm\x1b[1C\u00b7\x1b[1Cesc\x1b[1Cto\x1b[1Ccancel")
sel, buf = 0, b""
while True:
    buf += os.read(sys.stdin.fileno(), 16)
    while buf:
        if buf.startswith(b"\x1b[B") or buf.startswith(b"\x1b[A"):
            sel, buf = 1 - sel, buf[3:]
            out(("\x1b[9;2H \x1b[10;2H\u276f" if sel else "\x1b[9;2H\u276f\x1b[10;2H "))
        elif buf[:1] in (b"\r", b"\n"):
            buf = buf[1:]
            with open(os.path.join(lane_dir, "trust-choice.txt"), "w") as f:
                f.write("yes" if sel else "no")
            if not sel:
                out("\x1b[2J\x1b[HClaude Code didn't start because this folder isn't trusted.\r\n")
                sys.exit(1)
            out("\x1b[2J\x1b[HTrusted.\r\nShould I deploy now? (y/n) ")
            buf = b""
            while True:
                os.read(sys.stdin.fileno(), 16)
        elif len(buf) < 3 and buf[:1] == b"\x1b":
            break
        else:
            buf = buf[1:]

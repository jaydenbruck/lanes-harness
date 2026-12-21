"""Wake the Claude Code session that launched a lane, because the lane is waiting on it.

LaneHost runs this when a lane it hosts has waited for input for 2 minutes (a question, a permission or trust
dialog, a prompt, the end of its turn), has stalled, or has exited by itself, and the lane has no parent lane to
type a notification into. That is the case for every lane launched from a Claude Code session that is not a lane
itself, such as the one a person chats with.

  python lane-wake.py --event <laneDir>/wake/<file>.json [--dry-run] [--print]

The event file is written by the host: lane, state, why, label, waitedSec, launcherSession, screen, exit.

Delivery: Claude Code's cross-session messages. The launcher's current name is read from its live session file
(~/.claude/sessions/<pid>.json), then a short headless `claude -p` run, allowed only SendMessage, sends the text to
that name. An idle session receives it as a new turn. Success is read from the SendMessage tool result, never from
the model's words. LANES_WAKE_MODEL picks the model (default claude-haiku-4-5). Every result is appended to
<laneDir>/wake.jsonl. Exit 0 = delivered.
"""
import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

BOX = re.compile(r"[\u2500-\u259F]+")
SESSIONS_DIR = Path(os.environ.get("LANES_CLAUDE_SESSIONS_DIR", str(Path.home() / ".claude" / "sessions")))
MODEL = os.environ.get("LANES_WAKE_MODEL", "claude-haiku-4-5")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def clean(text, limit=500):
    text = BOX.sub(" ", text or "")
    parts = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"[\n|]", text)]
    text = " | ".join(p for p in parts if p)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def minutes(sec):
    sec = int(sec or 0)
    return f"{sec // 60} min" if sec >= 60 else f"{sec} s"


def compose(ev):
    """One short message: what the lane waits on, its words, the command that answers it."""
    n = ev.get("lane", "?")
    state, why = ev.get("state", ""), ev.get("why", "")
    label = clean(ev.get("label")) or clean(ev.get("screen"))
    screen = clean(ev.get("screen"), 300)
    waited = minutes(ev.get("waitedSec"))
    trust = "trust this folder" in (label + " " + screen).lower()
    read = f"lane read {n} --tail 30"
    if state == "needs-input" and why == "question":
        head = f"asks a question (waiting {waited})"
        answer = f'lane send {n} --key enter (first option), --key down,enter (second), or lane send {n} "your answer"'
    elif state == "needs-input" and why == "permission":
        head = f"waits on a permission dialog (waiting {waited})"
        answer = f"lane send {n} --key enter to allow, lane send {n} --key esc to deny"
    elif state == "needs-input" and why in ("turn-complete", "idle"):
        head = f"ended its turn and waits for you (waiting {waited})"
        answer = f'lane send {n} "next instruction", or lane kill {n} if it is done'
    elif state == "needs-input" and trust:
        head = f"waits on the folder trust dialog (waiting {waited})"
        answer = (f"the dialog opens on 'No, exit'. Check {read}; if No is selected: "
                  f"lane send {n} --key down, then lane send {n} --key enter")
    elif state == "needs-input":
        head = f"waits at a prompt (waiting {waited})"
        answer = f'{read}, then lane send {n} --key enter or lane send {n} "text"'
    elif state == "stalled":
        head = f"printed nothing for {why.replace('no-output-', '')}"
        answer = f'{read}; lane send {n} "status?"; lane restart {n} if it hangs'
        label = screen or label
    elif state == "died":
        head = f"died ({why})"
        answer = f"lane restart {n}"
        label = screen or label
    elif state == "finished":
        head = "exited"
        answer = f"lane read {n} --messages 1"
    else:
        head = f"is {state} ({why})"
        answer = read
    lines = [f"[LANES] lane {n} {head}."]
    if label:
        lines.append(f"It says: {label}")
    lines.append(f"Answer: {answer}")
    if read not in answer:
        lines.append(f"Screen: {read}")
    return "\n".join(lines)


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259


def session_name(session_id):
    """The live session's current name, or '' if it is not running."""
    if not SESSIONS_DIR.is_dir():
        return ""
    for f in SESSIONS_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("sessionId") == session_id and d.get("name") and _pid_alive(d.get("pid")):
            return d["name"]
    return ""


def send(text, name, timeout=180):
    """(ok, detail): one SendMessage from a headless claude run, judged by the tool result."""
    claude = os.environ.get("LANES_CLAUDE") or shutil.which("claude") or "claude"
    prompt = "\n".join([
        "Deliver one message with the SendMessage tool, then stop.",
        f'Send it to the session named exactly "{name}" (that exact string as the "to" value).',
        "The message text, verbatim, between the markers:", "<<<MSG", text, "MSG>>>",
        "Do not change the text. Do not call any other tool. Reply with only the name you sent it to.",
    ])
    cwd = tempfile.mkdtemp(prefix="lane_wake_")   # no project CLAUDE.md or hooks
    env = {k: v for k, v in os.environ.items() if not k.startswith("LANES_LANE")}
    args = [claude, "-p", prompt, "--allowedTools", "SendMessage,ListAgents,ToolSearch",
            "--permission-mode", "dontAsk", "--output-format", "stream-json", "--verbose", "--model", MODEL,
            "--no-session-persistence"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           cwd=cwd, env=env, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}: {e}"
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    sends = {}
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        for c in (ev.get("message") or {}).get("content") or []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use" and c.get("name") == "SendMessage":
                sends[c.get("id")] = (c.get("input") or {}).get("to", "")
            if c.get("type") == "tool_result" and c.get("tool_use_id") in sends and not c.get("is_error"):
                body = c.get("content")
                body = body if isinstance(body, str) else "".join(p.get("text", "") for p in body or [] if isinstance(p, dict))
                try:
                    if json.loads(body).get("success") is True and sends[c["tool_use_id"]].startswith(name):
                        return True, name
                except (ValueError, AttributeError):
                    pass
    return False, f"not delivered (rc={r.returncode}, stderr={r.stderr.strip()[:200]!r})"


def log(lane_dir, row):
    try:
        with open(Path(lane_dir) / "wake.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(ts=datetime.now(timezone.utc).isoformat(), **row), ensure_ascii=False) + "\n")
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True)
    ap.add_argument("--dry-run", action="store_true", help="resolve the session, send nothing")
    ap.add_argument("--print", action="store_true", help="only print the message")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ev = json.loads(Path(a.event).read_text(encoding="utf-8"))
    text = compose(ev)
    if a.print:
        print(text)
        return 0
    lane_dir = ev.get("laneDir") or str(Path(a.event).parent.parent)
    sid = ev.get("launcherSession") or ""
    name = session_name(sid) if sid else ""
    if not name:
        ok, who = False, f"no live session {sid[:8]}" if sid else "no launcher session"
    elif a.dry_run:
        ok, who = True, f"dry-run:{name}"
    else:
        ok, who = send(text, name)
    log(lane_dir, {"event": "wake-delivered" if ok else "wake-failed", "to": who, "state": ev.get("state"),
                   "why": ev.get("why"), "file": a.event, "text": text})
    print(("delivered to " if ok else "FAILED: ") + str(who))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

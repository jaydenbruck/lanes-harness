"""A wake command for tests: copies the host's event file to <laneDir>\woken.jsonl instead of messaging a session."""
import json
import sys
from pathlib import Path

ev = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
with open(Path(ev["laneDir"]) / "woken.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(ev) + "\n")

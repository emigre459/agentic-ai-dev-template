"""A stand-in for a vendor's headless reviewer CLI (test_harness_review.py).

``echo`` answers with one finding whose body is the request it read on stdin.
``hang`` starts a child that keeps stdout open and outlives it, as a CLI whose
launcher starts the real program does, then waits for it.
"""

import json
import subprocess
import sys

request = sys.stdin.read()
if sys.argv[1] == "echo":
    finding = {"severity": "nit", "path": "a.py", "line": 1, "title": "t"}
    print(json.dumps([{**finding, "body": request}]))
else:
    # Blocks until it is killed: it reads a pipe nobody writes to.
    child = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE
    )
    print(child.pid, file=sys.stderr, flush=True)
    child.wait()

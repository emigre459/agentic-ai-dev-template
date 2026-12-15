"""A stand-in for a vendor's headless reviewer CLI (test_harness_review.py).

``echo`` answers with one finding whose body is the request it read on stdin.
``hang <fifo>`` starts a child that outlives it, as a CLI whose launcher starts the
real program does, then waits for it. The child holds the fifo open for writing, so
its reader sees the end of the file only once the child is gone too.
"""

import json
import os
import subprocess
import sys

request = sys.stdin.read()
if sys.argv[1] == "echo":
    finding = {"severity": "nit", "path": "a.py", "line": 1, "title": "t"}
    print(json.dumps([{**finding, "body": request}]))
else:
    fifo = os.open(sys.argv[2], os.O_WRONLY)
    child = subprocess.Popen(
        [sys.executable, "-c", "import signal; signal.pause()"], pass_fds=(fifo,)
    )
    os.write(fifo, str(child.pid).encode())
    child.wait()

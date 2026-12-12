"""Process cleanup: neither a stop nor a finished child may hang on output pipes held by processes it started."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from desk import procs
from desk.store import pid_alive

# The child starts a grandchild that inherits its output pipes and outlives it, like an agent CLI that
# leaves a helper process behind. argv: seconds the child stays alive, file for the grandchild's pid.
SPAWN = ("import subprocess, sys, time\n"
         "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], stdout=sys.stdout, stderr=sys.stderr)\n"
         "open(sys.argv[2], 'w').write(str(g.pid))\n"
         "print('ok', flush=True)\n"
         "time.sleep(float(sys.argv[1]))\n")


def gone(pid: int, within: float = 10) -> bool:
    until = time.monotonic() + within
    while time.monotonic() < until:
        if not pid_alive(pid):
            return True
        time.sleep(.2)
    return False


class ProcsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pidfile = self.tmp / "grandchild.pid"

    def grandchild(self) -> int:
        until = time.monotonic() + 20
        while time.monotonic() < until and not (self.pidfile.exists() and self.pidfile.read_text()):
            time.sleep(.1)
        return int(self.pidfile.read_text())

    def test_stop_ends_call_and_kills_what_the_child_started(self):
        owner = "test/stop"
        self.addCleanup(procs.resume, owner)
        done = {}

        def call():
            try:
                procs.run([sys.executable, "-c", SPAWN, "60", str(self.pidfile)], owner=owner, timeout=120)
            except procs.Stopped:
                done["stopped"] = time.monotonic()

        thread = threading.Thread(target=call)
        thread.start()
        pid = self.grandchild()
        asked = time.monotonic()
        procs.stop(owner)
        thread.join(30)
        self.assertFalse(thread.is_alive(), "procs.run still waiting after the stop")
        self.assertLess(done["stopped"] - asked, 15)
        self.assertTrue(gone(pid), "the grandchild survived the stop")
        self.assertNotIn(owner, procs.owners())

    def test_finished_child_does_not_wait_for_leftovers(self):
        started = time.monotonic()
        result = procs.run([sys.executable, "-c", SPAWN, "0", str(self.pidfile)], owner="test/done", timeout=120)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, b"ok"))
        self.assertTrue(gone(self.grandchild()), "the leftover grandchild was not removed")


if __name__ == "__main__":
    unittest.main()

"""Shared bits for the tests: the package on sys.path, a throwaway state
folder, the default settings. Every name and message in the tests is made up."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dhanvantari import config  # noqa: E402


class StateCase(unittest.TestCase):
    """Each test gets its own empty XDG_STATE_HOME and no config file."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dhv-test-")
        self._env = {k: os.environ.get(k) for k in ("XDG_STATE_HOME", "DHANVANTARI_CONFIG", "DHANVANTARI_DEMO",
                                                    "XDG_CONFIG_HOME")}
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp, "state")
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp, "config")
        os.environ["DHANVANTARI_CONFIG"] = os.path.join(self.tmp, "none.toml")
        os.environ.pop("DHANVANTARI_DEMO", None)
        self.cfg = config.load()

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)


class FakeRun:
    """A command runner for the checks: {first words: (code, stdout)}; the
    longest matching prefix wins; calls are recorded."""

    def __init__(self, table):
        self.table = table
        self.calls = []

    def __call__(self, args, timeout=60, env=None):
        self.calls.append(list(args))
        best = None
        for key, val in self.table.items():
            k = key.split()
            if args[:len(k)] == k and (best is None or len(k) > len(best[0])):
                best = (k, val)
        return best[1] if best else (127, "")

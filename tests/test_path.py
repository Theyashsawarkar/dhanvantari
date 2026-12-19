import os
import tempfile
import unittest
from unittest import mock

from dhanvantari import cli


class UserPath(unittest.TestCase):
    def test_adds_local_bin_to_a_bare_path(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, ".local", "bin"))
            with mock.patch.dict(os.environ, {"HOME": home, "PATH": "/usr/bin"}):
                cli.user_path()
                self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], os.path.join(home, ".local", "bin"))
                self.assertIn("/usr/bin", os.environ["PATH"].split(os.pathsep))

    def test_leaves_a_path_that_already_has_it(self):
        with tempfile.TemporaryDirectory() as home:
            local = os.path.join(home, ".local", "bin")
            os.makedirs(local)
            path = os.pathsep.join([local, "/usr/local/bin", "/usr/bin"])
            with mock.patch.dict(os.environ, {"HOME": home, "PATH": path}):
                cli.user_path()
                self.assertEqual(os.environ["PATH"], path)


if __name__ == "__main__":
    unittest.main()

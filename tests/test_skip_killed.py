# SPDX-License-Identifier: AGPL-3.0-or-later
"""With OPENTHIEVIUS_SKIP_KILLED=1 a test whose subprocess was killed by SIGKILL (returncode -9), or whose just-built binary vanished,
is skipped instead of failed: endpoint security tools (CrowdStrike) kill and delete freshly built native test programs on some Macs.

unittest discovery imports every test module before running any, so importing this one patches subprocess.run for the whole run.
Off by default: a real SIGKILL then still fails.

    OPENTHIEVIUS_SKIP_KILLED=1 python3 -m unittest discover -s tests
"""
import os
import signal
import subprocess
import unittest

_real_run = subprocess.run


def _run_skipping_killed(*args, **kwargs):
    try:
        result = _real_run(*args, **kwargs)
    except FileNotFoundError as error:
        command = args[0] if args else kwargs.get("args")
        if isinstance(command, (list, tuple)) and command and os.sep in str(command[0]):  # a path, not a tool missing from PATH
            raise unittest.SkipTest("binary vanished before it ran (killed by endpoint security?): %s" % error)
        raise
    if result.returncode == -signal.SIGKILL:
        raise unittest.SkipTest("subprocess killed by SIGKILL (endpoint security?)")
    return result


if os.environ.get("OPENTHIEVIUS_SKIP_KILLED") == "1":
    subprocess.run = _run_skipping_killed


class SkipKilledTest(unittest.TestCase):
    def test_off_unless_asked(self):
        enabled = os.environ.get("OPENTHIEVIUS_SKIP_KILLED") == "1"
        self.assertEqual(subprocess.run is _run_skipping_killed, enabled)

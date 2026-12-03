"""Regression tests for native-tool decoding in the shared harness.

``icacls`` and ``whoami`` write the Windows ANSI code page even when the
interpreter runs in UTF-8 mode. The harness must name that decoder
explicitly instead of relying on the process-wide text default; otherwise
Python 3.12's ``_readerthread`` raises ``UnicodeDecodeError`` on localized
output and silently loses the subprocess stdout.
"""
from __future__ import annotations

import locale
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from tests import harness

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows ACL path")
class RevokeFolderAccessEncodingTest(unittest.TestCase):
    def test_all_native_tool_calls_name_the_ansi_code_page(self) -> None:
        calls: list[tuple[list[str], dict]] = []

        def fake_run(args, **kwargs):
            calls.append((list(args), kwargs))
            stdout = '"DOMAIN\\user","S-1-5-21-1"' if args[0] == "whoami" else ""
            return subprocess.CompletedProcess(args, 0, stdout, "")

        with mock.patch.object(harness.subprocess, "run", side_effect=fake_run), \
                mock.patch.object(harness, "_enumeration_blocked", return_value=True):
            restore = harness.revoke_folder_access(Path(r"C:\tmp\项目"))
            self.assertIsNotNone(restore)
            self.assertEqual(len(calls), 2)  # whoami + icacls /deny
            for _args, kwargs in calls:
                self.assertTrue(kwargs["text"])
                self.assertEqual(kwargs["encoding"], locale.getencoding())
            assert restore is not None
            restore()  # icacls /reset
            self.assertEqual(calls[2][1]["encoding"], locale.getencoding())

    def test_revoke_round_trips_a_non_ascii_path_under_utf8_and_ansi_modes(self) -> None:
        # The real failure reproduced only in UTF-8 mode: the reader thread
        # decoded localized icacls output as UTF-8 and raised. Run the same
        # round trip in both interpreter modes and require an empty stderr
        # and a zero exit code from each.
        script = textwrap.dedent(
            """
            import sys
            import tempfile
            from pathlib import Path
            from tests.harness import revoke_folder_access

            with tempfile.TemporaryDirectory(prefix="dpb-acl-编码-") as raw:
                folder = Path(raw) / "项目"
                folder.mkdir()
                restore = revoke_folder_access(folder)
                if restore is None:
                    print("SKIP")
                    sys.exit(0)
                restore()
                print("OK")
            """
        )
        for mode in ("utf8", "utf8=0"):
            with self.subTest(mode=mode):
                completed = subprocess.run(
                    [sys.executable, "-X", mode, "-B", "-c", script],
                    cwd=str(_PACKAGE_ROOT),
                    capture_output=True,
                    timeout=120,
                    check=False,
                )
                stderr = completed.stderr.decode(
                    locale.getencoding(), errors="replace"
                )
                stdout = completed.stdout.decode(
                    locale.getencoding(), errors="replace"
                )
                self.assertEqual(completed.returncode, 0, stderr)
                self.assertEqual(stderr.strip(), "", stderr)
                self.assertNotIn("UnicodeDecodeError", stderr)
                self.assertNotIn("Traceback", stderr)
                self.assertIn("OK", stdout)

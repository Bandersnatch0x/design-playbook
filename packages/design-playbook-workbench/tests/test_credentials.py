#!/usr/bin/env python3
"""R01: the credential record's privacy rules.

The private-record decision is a security boundary, so the negative faces
are pinned directly: a missing user identity is a hard failure, a failing
icacls is a hard failure, and an absent, inherited, or foreign ACE never
counts as private. The ACE list itself is stubbed where Windows calls
icacls, so the decision logic is tested without depending on host ACLs.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from design_playbook_workbench import credentials
from design_playbook_workbench.credentials import (
    current_user_principal,
    is_private,
    restrict_to_current_user,
)
from design_playbook_workbench.errors import INTERNAL_ERROR, WorkbenchError


class CurrentUserPrincipalTest(unittest.TestCase):
    def test_a_missing_user_name_is_an_internal_error(self) -> None:
        with self.assertRaises(WorkbenchError) as caught:
            current_user_principal({})
        self.assertEqual(caught.exception.code, INTERNAL_ERROR)

    def test_a_bare_user_name_needs_no_domain(self) -> None:
        self.assertEqual(current_user_principal({"USER": "maintainer"}), "maintainer")

    def test_a_domain_is_prefixed_when_present(self) -> None:
        self.assertEqual(
            current_user_principal({"USERNAME": "maintainer", "USERDOMAIN": "DEV"}),
            "DEV\\maintainer",
        )


class IsPrivateTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()

    def test_a_path_that_does_not_exist_is_not_private(self) -> None:
        self.assertFalse(is_private(self.base / "missing.json"))

    @unittest.skipUnless(os.name == "nt", "the ACE list is a Windows rule")
    def test_an_empty_ace_list_is_not_private(self) -> None:
        target = self.base / "record.json"
        target.write_text("{}", encoding="utf-8")
        with patch.object(credentials, "_aces_for", return_value=[]):
            self.assertFalse(is_private(target))

    @unittest.skipUnless(os.name == "nt", "the ACE list is a Windows rule")
    def test_an_inherited_ace_is_not_private(self) -> None:
        target = self.base / "record.json"
        target.write_text("{}", encoding="utf-8")
        principal = current_user_principal()
        aces = [(principal, "(I)(F)")]
        with patch.object(credentials, "_aces_for", return_value=aces):
            self.assertFalse(is_private(target))

    @unittest.skipUnless(os.name == "nt", "the ACE list is a Windows rule")
    def test_a_foreign_principal_is_not_private(self) -> None:
        target = self.base / "record.json"
        target.write_text("{}", encoding="utf-8")
        aces = [("BUILTIN\\Users", "(F)")]
        with patch.object(credentials, "_aces_for", return_value=aces):
            self.assertFalse(is_private(target))

    @unittest.skipUnless(os.name == "nt", "the ACE list is a Windows rule")
    def test_the_current_user_alone_is_private(self) -> None:
        target = self.base / "record.json"
        target.write_text("{}", encoding="utf-8")
        principal = current_user_principal()
        aces = [(principal, "(F)")]
        with patch.object(credentials, "_aces_for", return_value=aces):
            self.assertTrue(is_private(target))


class RestrictToCurrentUserTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()

    @unittest.skipUnless(os.name == "nt", "icacls is the Windows mechanism")
    def test_a_failing_icacls_is_a_hard_failure(self) -> None:
        target = self.base / "record.json"
        target.write_text("{}", encoding="utf-8")
        completed = SimpleNamespace(returncode=1, stdout="")
        with patch.object(credentials.subprocess, "run", return_value=completed):
            with self.assertRaises(WorkbenchError) as caught:
                restrict_to_current_user(target)
        self.assertEqual(caught.exception.code, INTERNAL_ERROR)


if __name__ == "__main__":
    unittest.main()
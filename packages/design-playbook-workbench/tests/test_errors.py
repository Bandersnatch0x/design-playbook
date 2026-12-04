#!/usr/bin/env python3
"""WorkbenchError: one typed rejection per known code, never an invented one."""
from __future__ import annotations

import unittest

from design_playbook_workbench.errors import WorkbenchError


class WorkbenchErrorTest(unittest.TestCase):
    def test_an_unknown_code_is_a_programming_error(self) -> None:
        with self.assertRaises(ValueError):
            WorkbenchError("not-a-workbench-code")

    def test_a_known_code_carries_its_message(self) -> None:
        error = WorkbenchError("invalid-input", detail="detail")
        self.assertEqual(error.code, "invalid-input")
        self.assertEqual(error.detail, "detail")
        self.assertIn("detail", str(error))


if __name__ == "__main__":
    unittest.main()
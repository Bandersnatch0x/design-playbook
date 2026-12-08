#!/usr/bin/env python3
"""验证顶层测试清单必须被 CI 或具名覆盖步骤登记。

支持范围：只解析 ci.yml 的命令行 token（含 `\\` 续行拼接）；step 级 `if:`、
`env:` 注入等 YAML 语义不解析，视为未支持写法——门禁按保守方向处理，
宁可假红也不据此放行。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ci_inventory_validator", ROOT / "scripts" / "validate.py",
)
validator = importlib.util.module_from_spec(SPEC)
PATH_BEFORE = sys.path[:]
try:
    SPEC.loader.exec_module(validator)
finally:
    sys.path[:] = PATH_BEFORE


class TestCiTestInventory(unittest.TestCase):
    def run_inventory(self, root: Path, exemptions: dict[str, str]) -> list[str]:
        with (
            patch.object(validator, "ROOT", root),
            patch.object(validator, "TEST_INVENTORY_EXEMPT", exemptions),
            patch.object(validator, "failures", []),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            validator.validate_test_inventory()
            return list(validator.failures)

    def make_fixture(
        self, root: Path, ci_text: str, filename: str = "test_sample.py",
        content: str = "",
    ) -> None:
        (root / "tests").mkdir()
        (root / "tests" / filename).write_text(content, encoding="utf-8")
        workflow = root / ".github" / "workflows" / "ci.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text(ci_text, encoding="utf-8")

    def test_current_inventory_is_covered(self) -> None:
        self.assertEqual(self.run_inventory(ROOT, validator.TEST_INVENTORY_EXEMPT), [])

    def test_removing_ci_line_reports_filename_and_both_repairs(self) -> None:
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        removed = "          python3 tests/test_agent_run_state_rules.py\n"
        self.assertEqual(ci_text.count(removed), 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root, ci_text.replace(removed, ""), "test_agent_run_state_rules.py",
            )
            failures = self.run_inventory(root, {})
        message = "\n".join(failures)
        self.assertIn("test_agent_run_state_rules.py", message)
        self.assertIn("ci.yml", message)
        self.assertIn("TEST_INVENTORY_EXEMPT", message)

    def test_unregistered_new_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(root, "- name: 单元测试\n")
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_named_covering_step_allows_exemption(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(root, "- name: 顶层目录测试\n  run: python3 -m pytest tests\n")
            self.assertEqual(
                self.run_inventory(root, {"test_sample.py": "顶层目录测试"}), [],
            )

    def test_exemption_requires_nonempty_reason_even_when_file_is_listed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: python3 tests/test_sample.py\n",
                content='if __name__ == "__main__":\n    pass\n',
            )
            for reason in ("", " \t"):
                with self.subTest(reason=reason):
                    failures = self.run_inventory(root, {"test_sample.py": reason})
                    self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_exemption_must_reference_existing_step(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(root, "- name: 单元测试\n")
            failures = self.run_inventory(root, {"test_sample.py": "不存在的覆盖步骤"})
        self.assertTrue(any("不存在的覆盖步骤" in item for item in failures), failures)

    def test_same_basename_in_another_directory_does_not_count(self) -> None:
        # The repo really has tests/test_user_strings.py and a workbench file of
        # the same name; the workbench command must not vouch for the top-level one.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 顶层目录测试\n  run: |\n"
                "    python3 packages/design-playbook-workbench/tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_commented_out_command_does_not_count_as_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: |\n"
                "    # python3 tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_ignored_path_does_not_count_as_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 顶层目录测试\n  run: |\n"
                "    python3 -m pytest tests --ignore=tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_suffix_variants_do_not_count_as_coverage(self) -> None:
        # A token match, not a prefix: test_sample.py-bak / ~ / + name other
        # files that pytest cannot run.
        for suffix in ("-bak", "~", "+"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.make_fixture(
                    root,
                    f"- name: 单元测试\n  run: python3 tests/test_sample.py{suffix}\n",
                )
                failures = self.run_inventory(root, {})
                self.assertTrue(
                    any("test_sample.py" in item for item in failures), failures,
                )

    def test_dot_slash_prefix_counts_as_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: python3 -m pytest ./tests/test_sample.py -q\n",
            )
            self.assertEqual(self.run_inventory(root, {}), [])

    def test_empty_tests_directory_with_git_inventory_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            workflow = root / ".github" / "workflows" / "ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("- name: 单元测试\n", encoding="utf-8")
            with patch.object(
                validator._checks,
                "git_tracked_python_files",
                lambda _root: ("tests/test_sample.py",),
            ):
                failures = self.run_inventory(root, {})
        self.assertTrue(any("test_*.py" in item for item in failures), failures)

    def test_exemption_step_must_run_pytest_over_tests_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 无关步骤\n  run: python3 scripts/validate.py\n",
            )
            failures = self.run_inventory(root, {"test_sample.py": "无关步骤"})
        self.assertTrue(
            any("无关步骤" in item and "test_sample.py" in item for item in failures),
            failures,
        )

    def test_selection_flags_do_not_count_as_coverage(self) -> None:
        # Each spelling narrows, excludes, or only lists collection, so the
        # explicit path alone must not vouch for the file.
        commands = (
            'python3 -m pytest tests/test_sample.py -k "not slow"',
            "python3 -m pytest tests/test_sample.py --deselect tests/test_sample.py",
            "python3 -m pytest tests/test_sample.py --ignore tests/test_sample.py",
            "python3 -m pytest tests/test_sample.py --collect-only",
            'python3 -m pytest tests/test_sample.py -m "not browser"',
        )
        for command in commands:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.make_fixture(root, f"- name: 单元测试\n  run: {command}\n")
                failures = self.run_inventory(root, {})
                self.assertTrue(
                    any("test_sample.py" in item for item in failures), failures,
                )

    def test_selection_flag_on_continuation_line_does_not_count(self) -> None:
        # A wrapped --ignore belongs to the same command, so coverage must be
        # judged on the joined line, not the first physical line.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: |\n"
                "    python3 -m pytest tests/test_sample.py \\\n"
                "      --ignore=tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_exemption_step_continuation_selection_flag_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 顶层目录测试\n  run: |\n"
                "    python3 -m pytest tests \\\n"
                "      --ignore=tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {"test_sample.py": "顶层目录测试"})
        self.assertTrue(
            any("顶层目录测试" in item and "test_sample.py" in item for item in failures),
            failures,
        )

    def test_comment_mentions_do_not_count_as_coverage(self) -> None:
        # The file is named only in comments: a whole comment line and an
        # inline comment after a different command. The inline case pins the
        # comment strip (a bare `# ...` line is already rejected by the
        # interpreter-first guard).
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 静态检查\n  run: |\n"
                "    # python3 tests/test_sample.py\n"
                "    python3 scripts/validate.py  # tests/test_sample.py\n",
            )
            failures = self.run_inventory(root, {})
        self.assertTrue(any("test_sample.py" in item for item in failures), failures)

    def test_script_style_call_of_pytest_module_reports_missing_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: python3 tests/test_sample.py\n",
                content="def test_one():\n    assert True\n",
            )
            failures = self.run_inventory(root, {})
        message = "\n".join(failures)
        self.assertIn("if __name__", message)
        self.assertIn("python3 -m pytest", message)
        self.assertIn("test_sample.py", message)

    def test_script_style_call_with_main_entry_passes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_fixture(
                root,
                "- name: 单元测试\n  run: python3 tests/test_sample.py\n",
                content='if __name__ == "__main__":\n    pass\n',
            )
            self.assertEqual(self.run_inventory(root, {}), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

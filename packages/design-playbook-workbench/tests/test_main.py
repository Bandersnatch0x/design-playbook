#!/usr/bin/env python3
"""``python -m design_playbook_workbench``: the process-level wiring.

The service itself is covered elsewhere; these tests pin the command's own
faces: the UTF-8 output fallback, the explicit failure codes for a busy
port and an invalid argument, and the start/stop body around a successful
launch (with the runtime seam replaced, so no service is started here).
"""
from __future__ import annotations

import io
import signal
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from design_playbook_workbench import __main__ as main_module
from design_playbook_workbench.__main__ import _write_stdout, main


class OutputFallbackTest(unittest.TestCase):
    def test_a_stream_without_a_buffer_still_gets_utf8_lines(self) -> None:
        stream = io.StringIO()
        with patch.object(main_module.sys, "stdout", stream):
            _write_stdout("会话有效")
        self.assertEqual(stream.getvalue(), "会话有效\n")


class MainArgumentTest(unittest.TestCase):
    def test_version_exits_without_starting_a_service(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            main(["--version"])
        self.assertEqual(caught.exception.code, 0)

    def test_an_unknown_bind_host_is_refused_by_the_parser(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            main(["--bind-host", "0.0.0.0"])
        self.assertEqual(caught.exception.code, 2)

    def test_a_bind_failure_returns_the_bind_failure_code(self) -> None:
        # The real bind conflict is exercised at the launcher boundary
        # (test_http_api); this pins the command's own reporting of it.
        with tempfile.TemporaryDirectory() as raw:
            def failing_start(**kwargs: object) -> None:
                raise OSError(10048, "address already in use")

            with patch.object(main_module, "start_runtime", failing_start):
                with patch.object(main_module.sys, "stdout", io.StringIO()) as output:
                    code = main(
                        [
                            "--data-dir",
                            str(Path(raw) / "data"),
                            "--bind-host",
                            "127.0.0.1",
                            "--port",
                            "0",
                        ]
                    )
            self.assertEqual(code, 2)
            self.assertIn("cannot bind", output.getvalue())


class MainLifecycleTest(unittest.TestCase):
    class FakeEvent:
        def __init__(self) -> None:
            self.set_called = False

        def set(self) -> None:
            self.set_called = True

        def wait(self) -> None:
            return None

    def test_an_explicit_ttl_reaches_the_runtime_and_stop_runs(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stopped: list[bool] = []
            session = SimpleNamespace(
                boot_id="boot_test", expires_at_iso="2026-01-01T00:00:00Z"
            )
            runtime = SimpleNamespace(
                origin="http://127.0.0.1:1234",
                preview_origin="http://127.0.0.1:1235",
                session=session,
                bootstrap_url="http://127.0.0.1:1234/#bootstrap=secret",
                data_dir=SimpleNamespace(root=root),
                record_path=root / "session.json",
                stop=lambda: stopped.append(True),
            )
            received: dict = {}

            def fake_start(**kwargs: object) -> SimpleNamespace:
                received.update(kwargs)
                return runtime

            installed = {
                name: signal.getsignal(getattr(signal, name))
                for name in ("SIGINT", "SIGTERM", "SIGBREAK")
                if hasattr(signal, name)
            }
            self.addCleanup(
                lambda: [
                    signal.signal(getattr(signal, name), handler)
                    for name, handler in installed.items()
                ]
            )
            events: list[MainLifecycleTest.FakeEvent] = []

            def fake_event() -> "MainLifecycleTest.FakeEvent":
                event = MainLifecycleTest.FakeEvent()
                events.append(event)
                return event

            with patch.object(main_module, "start_runtime", fake_start):
                with patch.object(
                    main_module,
                    "threading",
                    SimpleNamespace(Event=fake_event),
                ):
                    with patch.object(main_module.sys, "stdout", io.StringIO()):
                        code = main(
                            [
                                "--data-dir",
                                str(root / "data"),
                                "--session-ttl-seconds",
                                "900",
                                "--port",
                                "0",
                            ]
                        )
            self.assertEqual(code, 0)
            self.assertEqual(received["ttl_seconds"], 900)
            self.assertEqual(received["bind_host"], "127.0.0.1")
            self.assertEqual(stopped, [True])
            self.assertTrue(events and events[0].set_called is False)


if __name__ == "__main__":
    unittest.main()
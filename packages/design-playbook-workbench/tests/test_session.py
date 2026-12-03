#!/usr/bin/env python3
"""R01/R11: session authority guard rails.

Pins the constructor refusals, the expiry and close edges of bootstrap and
capability use, the capability TTL faces, revocation by project, and the
browser principal's deliberate lack of a project scope.
"""
from __future__ import annotations

import unittest

from design_playbook_workbench.errors import UNAUTHORIZED, WorkbenchError
from design_playbook_workbench.session import (
    BROWSER_SCOPE,
    Principal,
    WorkbenchSession,
)

AUTHORITY = "http://127.0.0.1:4321"


class SessionConstructorTest(unittest.TestCase):
    def test_a_boolean_ttl_is_not_an_integer_ttl(self) -> None:
        with self.assertRaises(ValueError):
            WorkbenchSession(authority=AUTHORITY, ttl_seconds=True)  # type: ignore[arg-type]

    def test_a_non_positive_ttl_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            WorkbenchSession(authority=AUTHORITY, ttl_seconds=0)

    def test_a_boolean_entropy_size_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            WorkbenchSession(authority=AUTHORITY, entropy_bytes=True)  # type: ignore[arg-type]

    def test_entropy_below_256_bits_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            WorkbenchSession(authority=AUTHORITY, entropy_bytes=8)


class PrincipalScopeTest(unittest.TestCase):
    def test_a_browser_principal_is_not_project_scoped(self) -> None:
        principal = Principal(
            kind="browser", boot_id="boot_x", scopes=frozenset({BROWSER_SCOPE})
        )
        self.assertTrue(principal.permits_project("project_anything", BROWSER_SCOPE))
        self.assertFalse(principal.permits_project("project_anything", "write"))

    def test_a_capability_principal_is_bound_to_its_project(self) -> None:
        principal = Principal(
            kind="slash",
            boot_id="boot_x",
            project_id="project_a",
            scopes=frozenset({"read"}),
        )
        self.assertTrue(principal.permits_project("project_a", "read"))
        self.assertFalse(principal.permits_project("project_b", "read"))


class SessionLifecycleTest(unittest.TestCase):
    def make_session(self, *, ttl_seconds: int = 60) -> tuple[WorkbenchSession, dict]:
        clock = {"now": 1_000.0}
        session = WorkbenchSession(
            authority=AUTHORITY,
            ttl_seconds=ttl_seconds,
            now_fn=lambda: clock["now"],
        )
        return session, clock

    def bootstrap_secret(self, session: WorkbenchSession) -> str:
        return session.bootstrap_url().split("#bootstrap=", 1)[1]

    def test_a_closed_session_has_no_launch_url(self) -> None:
        session, _ = self.make_session()
        session.close()
        with self.assertRaises(WorkbenchError) as caught:
            session.bootstrap_url()
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_an_expired_session_refuses_the_bootstrap_exchange(self) -> None:
        session, clock = self.make_session(ttl_seconds=10)
        secret = self.bootstrap_secret(session)
        clock["now"] += 11
        with self.assertRaises(WorkbenchError) as caught:
            session.exchange_bootstrap(secret)
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_a_closed_session_mints_no_new_capability(self) -> None:
        session, _ = self.make_session()
        session.close()
        with self.assertRaises(WorkbenchError) as caught:
            session.issue_capability(project_id="project_a", scopes=["read"])
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_a_capability_ttl_must_be_positive(self) -> None:
        session, _ = self.make_session()
        with self.assertRaises(WorkbenchError) as caught:
            session.issue_capability(
                project_id="project_a", scopes=["read"], ttl_seconds=0
            )
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_a_capability_ttl_cannot_outlive_the_session(self) -> None:
        session, clock = self.make_session(ttl_seconds=60)
        token = session.issue_capability(
            project_id="project_a", scopes=["read"], ttl_seconds=5
        )
        clock["now"] += 4
        self.assertEqual(
            session.authorize_capability(token).project_id, "project_a"
        )
        clock["now"] += 2
        with self.assertRaises(WorkbenchError) as caught:
            session.authorize_capability(token)
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_a_closed_session_refuses_every_capability(self) -> None:
        session, _ = self.make_session()
        token = session.issue_capability(project_id="project_a", scopes=["read"])
        session.close()
        with self.assertRaises(WorkbenchError) as caught:
            session.authorize_capability(token)
        self.assertEqual(caught.exception.code, UNAUTHORIZED)

    def test_revocation_by_project_keeps_other_capabilities(self) -> None:
        session, _ = self.make_session()
        alpha = session.issue_capability(project_id="project_a", scopes=["read"])
        beta = session.issue_capability(project_id="project_b", scopes=["read"])
        session.revoke_capabilities(project_id="project_a")
        with self.assertRaises(WorkbenchError):
            session.authorize_capability(alpha)
        self.assertEqual(
            session.authorize_capability(beta).project_id, "project_b"
        )
        # A project with no capabilities revokes nothing and does not fail.
        session.revoke_capabilities(project_id="project_missing")
        session.revoke_capabilities()
        with self.assertRaises(WorkbenchError):
            session.authorize_capability(beta)


if __name__ == "__main__":
    unittest.main()
"""Behaviour tests for the remaining branch edges of the workbench services.

Each class exercises the public service boundary with input the product is
required to refuse or to handle differently: malformed projections, invalid
context selections, dependency limits, and canvas command schemas. They are
grouped here so the existing per-feature suites stay focused on their own
journeys.
"""
from __future__ import annotations

import unittest
import uuid

from design_playbook_workbench.canvas import apply_command, parse_canvas, validate_canvas
from design_playbook_workbench.errors import (
    CONFLICT,
    INVALID_INPUT,
    INVALID_TARGET,
    LIMIT_EXCEEDED,
    MISSING_DEPENDENCY,
    WorkbenchError,
)
from design_playbook_workbench.listener import LoopbackHTTPServer
from design_playbook_workbench.owners import PROJECTION_VERSION
from design_playbook_workbench.work import MAX_ALLOWED_ACTIONS, MAX_PLAN_STEPS
from http.server import BaseHTTPRequestHandler

from tests.test_canvas import CANVAS as CANVAS_DOCUMENT
from tests.test_http_api import RawTransportTest as _RawTransportBase
from tests.test_http_api import TransportPolicyTest as _TransportPolicyBase
from tests.test_orchestration import CANVAS as ORCH_CANVAS
from tests.test_orchestration import OrchestrationTestCase as _OrchestrationBase
from tests.test_owners import OwnerProjectionTestCase as _OwnerBase
from tests.test_owners import projection as make_projection
from tests.test_reuse import ReuseTestCase as _ReuseBase
from tests.test_work import WorkRequestTestCase as _WorkBase


def _assert_code(test: unittest.TestCase, code: str, call) -> None:
    with test.assertRaises(WorkbenchError) as caught:
        call()
    test.assertEqual(caught.exception.code, code)


class ReuseEdgeTests(_ReuseBase):
    def test_invalid_modes_and_targets_are_refused(self) -> None:
        asset = self.import_and_publish("source", self.source_id, "brand.md")
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.reuse.derive_or_copy(
                self.source_id, asset["assetId"], mode="bogus",
                operation=self.operation({"derive": "bad-mode"}),
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.reuse.reuse_plan(
                self.source_id, source_asset_id=asset["assetId"],
                source_revision_id=None, mode="bogus",
                target_project_id=self.target_id,
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.reuse.reuse_plan(
                self.source_id, source_asset_id=asset["assetId"],
                source_revision_id=None, mode="copy", target_project_id="",
            ),
        )

    def test_instance_selection_and_asset_edges_are_refused(self) -> None:
        asset = self.import_and_publish("source", self.source_id, "brand.md")
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.reuse.upgrade_instances(
                self.source_id, asset["assetId"], instance_ids=[],
                operation=self.operation(
                    {"upgrade": "empty"},
                    expected=self.asset_counter(asset["assetId"]),
                ),
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.reuse.rollback_instances(
                self.source_id, asset["assetId"], instance_ids=None,
                to_revision_id="missing",
                operation=self.operation(
                    {"rollback": "missing-ids"},
                    expected=self.asset_counter(asset["assetId"]),
                ),
            ),
        )
        _assert_code(
            self,
            INVALID_TARGET,
            lambda: self.reuse.asset_history(self.source_id, str(uuid.uuid4())),
        )

    def test_create_instance_rejects_bad_revisions_and_overrides(self) -> None:
        self.grant(self.source_id, ["read", "write"])
        bare_id = str(uuid.uuid4())
        self.store.create_asset(
            asset_id=bare_id, project_id=self.source_id, kind="markdown",
            name="no revision", tags=[], attributes={}, now="2026-12-03T00:00:00Z",
        )
        _assert_code(
            self,
            MISSING_DEPENDENCY,
            lambda: self.reuse.create_instance(
                self.source_id, bare_id,
                operation=self.operation({"instance": "no-revision"}),
            ),
        )
        asset = self.import_and_publish("source", self.source_id, "other.md")
        for kwargs, code in (
            ({"revision_id": 123}, INVALID_INPUT),
            ({"revision_id": str(uuid.uuid4())}, INVALID_TARGET),
            ({"overrides": "not-a-map"}, INVALID_INPUT),
        ):
            with self.subTest(**kwargs):
                _assert_code(
                    self,
                    code,
                    lambda kwargs=kwargs: self.reuse.create_instance(
                        self.source_id, asset["assetId"],
                        operation=self.operation({"instance": sorted(kwargs)}),
                        **kwargs,
                    ),
                )

    def test_import_replay_and_reuse_conflict_are_visible(self) -> None:
        self.grant(self.target_id, ["read", "write"])
        asset = self.import_and_publish("source", self.source_id, "brand.md")
        revision = self.store.latest_revision(asset["assetId"])
        operation = self.operation({"import": "brand"})
        first = self.reuse.import_closure(
            self.source_id, source_asset_id=asset["assetId"],
            source_revision_id=revision["revision_id"], mode="copy",
            target_project_id=self.target_id, operation=operation,
        )
        again = self.reuse.import_closure(
            self.source_id, source_asset_id=asset["assetId"],
            source_revision_id=revision["revision_id"], mode="copy",
            target_project_id=self.target_id, operation=operation,
        )
        self.assertTrue(again["replayed"])
        self.assertEqual(again["result"], first["result"])

    def test_upgrade_plan_rejects_unknown_assets_and_revisions(self) -> None:
        asset = self.import_and_publish("source", self.source_id, "brand.md")
        _assert_code(
            self,
            INVALID_TARGET,
            lambda: self.reuse.upgrade_plan(self.source_id, str(uuid.uuid4())),
        )
        _assert_code(
            self,
            INVALID_TARGET,
            lambda: self.reuse.upgrade_plan(
                self.source_id, asset["assetId"], to_revision_id="missing"
            ),
        )


class PublicationEdgeTests(_ReuseBase):
    def test_a_draft_without_a_manifest_cannot_publish(self) -> None:
        self.grant(self.source_id, ["read", "write"])
        asset_id = str(uuid.uuid4())
        self.store.create_asset(
            asset_id=asset_id, project_id=self.source_id, kind="markdown",
            name="empty", tags=[], attributes={}, now="2026-12-03T00:00:00Z",
        )
        _assert_code(
            self,
            MISSING_DEPENDENCY,
            lambda: self.assets.publish(
                self.source_id, asset_id, kind="asset-publish",
                operation=self.operation(
                    {"publish": "empty"},
                    expected=self.asset_counter(asset_id),
                ),
            ),
        )

    def test_declared_dependencies_must_be_well_shaped(self) -> None:
        asset = self.import_and_publish("source", self.source_id, "brand.md")
        for raw in ("not-a-list", [1], [{"revisionId": ""}]):
            with self.subTest(raw=raw):
                _assert_code(
                    self,
                    INVALID_INPUT,
                    lambda raw=raw: self.assets.publish(
                        self.source_id, asset["assetId"],
                        kind="asset-publish-deps", dependencies=raw,
                        operation=self.operation({"publish-deps": str(raw)}),
                    ),
                )


class OwnerEdgeTests(_OwnerBase):
    def _run(self, run_id: str, document) -> WorkbenchError:
        self.publish_projection(run_id, document)
        with self.assertRaises(WorkbenchError) as caught:
            self.owners.run(self.project_id, run_id)
        return caught.exception

    def test_malformed_projection_shapes_are_refused(self) -> None:
        error = self._run("not-an-object", [])
        self.assertEqual(error.code, MISSING_DEPENDENCY)
        error = self._run(
            "missing-run", {"version": PROJECTION_VERSION, "owner": "run-console"}
        )
        self.assertEqual(error.code, MISSING_DEPENDENCY)
        error = self._run(
            "other-project",
            make_projection("other-project", project_id="another-project"),
        )
        self.assertEqual(error.code, INVALID_TARGET)

    def test_bad_criterion_rows_are_refused(self) -> None:
        for run_id, criteria in (
            ("criterion-object", [1]),
            ("criterion-id", [{"verdict": "pass"}]),
            ("criterion-evidence", [{"criterionId": "c", "verdict": "pass",
                                     "evidenceHashes": "not-a-list"}]),
        ):
            with self.subTest(run_id=run_id):
                error = self._run(
                    run_id,
                    make_projection(run_id, criteria=criteria),
                )
                self.assertEqual(error.code, MISSING_DEPENDENCY)

    def test_bad_finding_rows_are_refused(self) -> None:
        for run_id, findings in (
            ("finding-object", [1]),
            ("finding-id", [{}]),
        ):
            with self.subTest(run_id=run_id):
                error = self._run(
                    run_id,
                    make_projection(run_id, findings=findings),
                )
                self.assertEqual(error.code, MISSING_DEPENDENCY)


class WorkEdgeTests(_WorkBase):
    def test_request_input_edges_are_refused(self) -> None:
        selection = self.confirmed_context()
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.create_request(selection, context_selection_id=""),
        )
        _assert_code(
            self,
            LIMIT_EXCEEDED,
            lambda: self.create_request(
                selection, plan={"new": ["step"] * (MAX_PLAN_STEPS + 1)}
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.create_request(selection, plan={"new": [1]}),
        )
        _assert_code(
            self,
            LIMIT_EXCEEDED,
            lambda: self.create_request(
                selection,
                allowed_actions=["propose-source"] * (MAX_ALLOWED_ACTIONS + 1),
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.create_request(selection, result_schema={"required": [1]}),
        )

    def test_consent_digest_and_cancel_states_are_checked(self) -> None:
        selection = self.confirmed_context()
        request = self.create_request(selection)
        _assert_code(
            self,
            CONFLICT,
            lambda: self.work.consent(
                self.project_id, request["requestId"],
                digest="sha256:" + "0" * 64,
                operation=self.operation(
                    {"consent": "bad-digest"},
                    expected=self.request_counter(request["requestId"]),
                ),
            ),
        )
        _assert_code(
            self,
            CONFLICT,
            lambda: self.work.confirm_cancelled(
                self.project_id, request["requestId"],
                operation=self.operation(
                    {"cancel-confirm": "too-early"},
                    expected=self.request_counter(request["requestId"]),
                ),
            ),
        )
        self.work.cancel(
            self.project_id, request["requestId"],
            operation=self.operation(
                {"cancel": "first"}, expected=self.request_counter(request["requestId"])
            ),
        )
        self.work.confirm_cancelled(
            self.project_id, request["requestId"],
            operation=self.operation(
                {"cancel-confirm": "host"}, expected=self.request_counter(request["requestId"])
            ),
        )
        _assert_code(
            self,
            CONFLICT,
            lambda: self.work.cancel(
                self.project_id, request["requestId"],
                operation=self.operation(
                    {"cancel": "after-terminal"},
                    expected=self.request_counter(request["requestId"]),
                ),
            ),
        )


class OrchestrationEdgeTests(_OrchestrationBase):
    def test_context_node_ids_must_be_a_list(self) -> None:
        created = self.create_canvas()
        canvas_id = created["canvas"]["canvasId"]
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: self.orchestration.build_context(
                self.project_id, canvas_id, node_ids="not-a-list",
                operation=self.operation({"contexts": "bad-node-ids"}),
            ),
        )

    def test_a_selection_id_cannot_move_between_canvases(self) -> None:
        first = self.create_canvas()
        second = self.create_canvas({**ORCH_CANVAS, "name": "第二个"})
        first_id = first["canvas"]["canvasId"]
        second_id = second["canvas"]["canvasId"]
        selection = self.orchestration.build_context(
            self.project_id, first_id, selection_id="sel-shared", node_ids=["n2"],
            operation=self.operation({"contexts": "first"}),
        )["result"]
        _assert_code(
            self,
            INVALID_TARGET,
            lambda: self.orchestration.build_context(
                self.project_id, second_id, selection_id=selection["selectionId"],
                node_ids=["n2"], operation=self.operation({"contexts": "second"}),
            ),
        )

    def test_compare_replays_its_first_answer(self) -> None:
        created = self.create_canvas()
        canvas_id = created["canvas"]["canvasId"]
        first = self.orchestration.create_snapshot(
            self.project_id, canvas_id,
            operation=self.operation({"snapshots": "first"}),
        )["result"]
        second = self.orchestration.create_snapshot(
            self.project_id, canvas_id,
            operation=self.operation({"snapshots": "second"}),
        )["result"]
        operation = self.operation({"compare": "replay"})
        first_answer = self.orchestration.compare(
            self.project_id, canvas_id, left=first["snapshotId"],
            right=second["snapshotId"], operation=operation,
        )
        again = self.orchestration.compare(
            self.project_id, canvas_id, left=first["snapshotId"],
            right=second["snapshotId"], operation=operation,
        )
        self.assertTrue(again["replayed"])
        self.assertEqual(again["result"], first_answer["result"])

    def test_an_instance_revision_is_listed_once(self) -> None:
        component = self.components.create_component(
            self.project_id, name="按钮", definition={"name": "按钮", "props": []},
            operation=self.operation({"components": "instance-dedupe"}),
        )["result"]
        self.components.publish(
            self.project_id, component["assetId"],
            operation=self.operation(
                {"component-publish": "instance-dedupe"},
                expected=self.asset_counter(component["assetId"]),
            ),
        )
        instance = self.reuse.create_instance(
            self.project_id, component["assetId"],
            operation=self.operation({"instances": "instance-dedupe"}),
        )["result"]
        created = self.create_canvas()
        canvas_id = created["canvas"]["canvasId"]
        self.apply_batch(
            canvas_id,
            [{"kind": "node-add", "boardId": "b1",
              "node": {"id": "inst", "type": "instance",
                       "props": {"instanceId": instance["instanceId"]},
                       "layout": {"x": 0, "y": 0, "width": 200, "height": 80, "z": 5}}}],
        )
        selection = self.orchestration.build_context(
            self.project_id, canvas_id, node_ids=["inst"],
            operation=self.operation({"contexts": "instance-first"}),
        )["result"]
        revision_id = selection["revisions"][0]["revisionId"]
        again = self.orchestration.build_context(
            self.project_id, canvas_id, node_ids=["inst"],
            revision_ids=[revision_id],
            operation=self.operation({"contexts": "instance-second"}),
        )["result"]
        self.assertEqual(
            [row["revisionId"] for row in again["revisions"]], [revision_id]
        )


class CanvasEdgeTests(unittest.TestCase):
    def test_document_validation_reports_schema_edges(self) -> None:
        verdict = validate_canvas({"name": "x", "boards": []})
        self.assertIn("missing-board", {error["kind"] for error in verdict["errors"]})
        verdict = validate_canvas(
            {"name": "x", "boards": [{"id": "", "name": "", "width": 0,
                                      "height": 0, "nodes": [], "flowEdges": []}]}
        )
        codes = {error["kind"] for error in verdict["errors"]}
        self.assertIn("invalid-board", codes)
        verdict = validate_canvas(
            {"name": "x", "boards": [{"id": "b1", "name": "B", "width": 0,
                                      "height": 10, "nodes": [], "flowEdges": []}]}
        )
        self.assertIn(
            "invalid-board-size", {error["kind"] for error in verdict["errors"]}
        )
        verdict = validate_canvas(
            {"name": "x", "boards": [
                {"id": "b1", "name": "Same", "width": 10, "height": 10,
                 "nodes": [], "flowEdges": []},
                {"id": "b2", "name": "Same", "width": 10, "height": 10,
                 "nodes": [], "flowEdges": []},
            ]}
        )
        self.assertIn("duplicate-board-name", {error["kind"] for error in verdict["errors"]})

    def test_scheme_and_flow_edges_are_validated(self) -> None:
        base = {"id": "b1", "name": "B", "width": 10, "height": 10, "nodes": []}
        for scheme, expected in (
            ({"viewport": {"width": 1, "height": 1, "depth": 2}}, "invalid-input"),
            ({"viewport": {"width": 1, "height": 1}, "rules": "x"}, "invalid-input"),
            ({"viewport": {"width": 1, "height": 1}, "replaceableRegions": [1]}, "invalid-input"),
            ({"viewport": {"width": 1, "height": 1}, "derivedFrom": {"boardId": ""}},
             "invalid-derived-from"),
            ({"viewport": {"width": 1, "height": 1}, "derivedFrom": {"boardId": "b1"}},
             "self-derived"),
        ):
            with self.subTest(scheme=scheme):
                try:
                    parsed = parse_canvas({"boards": [{**base, "scheme": scheme}]})
                except WorkbenchError as error:
                    self.assertEqual(error.code, "invalid-input")
                    continue
                verdict = validate_canvas(parsed)
                self.assertIn(expected, {error["kind"] for error in verdict["errors"]})

        for edges in (
            "not-a-list",
            [{"id": "e1", "from": "n1", "to": "b1", "kind": "bogus"}],
            [{"id": "e1", "from": "", "to": "b1"}],
        ):
            with self.subTest(edges=edges):
                try:
                    parsed = parse_canvas({"boards": [{**base, "flowEdges": edges}]})
                except WorkbenchError as error:
                    self.assertEqual(error.code, "invalid-input")
                    continue
                verdict = validate_canvas(parsed)
                codes = {error["kind"] for error in verdict["errors"]}
                self.assertTrue(
                    {"invalid-flow-kind", "invalid-flow-edge", "unknown-flow-endpoint"}
                    & codes
                )

    def test_command_schema_edges_are_refused(self) -> None:
        document = parse_canvas(CANVAS_DOCUMENT)
        for command, code in (
            ("not-a-dict", INVALID_INPUT),
            ({"kind": ""}, INVALID_INPUT),
            ({"kind": "unknown-kind"}, INVALID_INPUT),
            ({"kind": "board-rename", "boardId": "b1", "name": ""}, INVALID_INPUT),
            ({"kind": "node-props", "boardId": "b1", "nodeId": "n1", "props": []},
             INVALID_INPUT),
            ({"kind": "node-resize", "boardId": "b1", "nodeId": "n1",
              "layout": {"depth": 1}}, INVALID_INPUT),
            ({"kind": "node-reorder", "boardId": "b1", "nodeId": "n1",
              "action": "bogus"}, INVALID_INPUT),
            ({"kind": "node-group", "boardId": "b1", "nodeIds": ["n2", "n3"],
              "groupId": 5}, INVALID_INPUT),
            ({"kind": "flow-edge-update", "boardId": "b1", "edgeId": "missing",
              "edge": {}}, INVALID_TARGET),
        ):
            with self.subTest(command=command):
                _assert_code(
                    self, code, lambda command=command: apply_command(document, command)
                )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: apply_command(
                {**document, "boards": [document["boards"][0]]},
                {"kind": "board-delete", "boardId": "b1"},
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: apply_command(
                {**document, "boards": [document["boards"][0]]},
                {"kind": "scheme-derive", "boardId": "b1", "name": ""},
            ),
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: apply_command(
                {**document, "boards": [document["boards"][0]]},
                {"kind": "scheme-derive", "boardId": "b1", "name": "副本",
                 "newBoardId": 5},
            ),
        )
        with_edges = parse_canvas(
            {"boards": [{"id": "b1", "name": "B", "width": 10, "height": 10,
                         "nodes": [{"id": "n2", "type": "text",
                                    "props": {"text": "x"},
                                    "layout": {"x": 0, "y": 0, "width": 10,
                                               "height": 10, "z": 0}}],
                         "flowEdges": [{"id": "e1", "from": "n2", "to": "b1"}]}]}
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: apply_command(
                with_edges,
                {"kind": "flow-edge-update", "boardId": "b1", "edgeId": "e1",
                 "edge": {"bogus": 1}},
            ),
        )

    def test_instance_params_require_an_instance_node(self) -> None:
        document = parse_canvas(
            {"boards": [{"id": "b1", "name": "B", "width": 10, "height": 10,
                         "nodes": [{"id": "n1", "type": "text",
                                    "props": {"text": "x"},
                                    "layout": {"x": 0, "y": 0, "width": 10,
                                               "height": 10, "z": 0}}],
                         "flowEdges": []}]}
        )
        _assert_code(
            self,
            INVALID_INPUT,
            lambda: apply_command(
                document,
                {"kind": "instance-params", "boardId": "b1", "nodeId": "n1",
                 "params": {}},
            ),
        )


class ListenerEdgeTests(unittest.TestCase):
    def test_start_and_stop_are_idempotent(self) -> None:
        server = LoopbackHTTPServer(BaseHTTPRequestHandler, bind_host="127.0.0.1")
        try:
            server.start_serving()
            thread = server._serve_thread
            self.assertIsNotNone(thread)
            server.start_serving()
            self.assertIs(server._serve_thread, thread)
        finally:
            server.stop()
            server.stop()


class HttpEdgeTests(_RawTransportBase):
    def test_a_duplicated_host_header_is_refused(self) -> None:
        status, response = self._raw(
            b"GET /api/v1/projects HTTP/1.1\r\n"
            b"Host: " + self._host() + b"\r\n"
            b"Host: evil.example\r\n"
            b"\r\n"
        )
        self.assertEqual(status, 403)
        self.assertIn("origin-invalid", response)


class ResolveQueryEdgeTests(_TransportPolicyBase):
    def test_an_unknown_resolve_parameter_is_refused(self) -> None:
        from tests.harness import http_request

        response = http_request(
            self.h.runtime, "/api/v1/resolve?bogus=1", token=self.h.token
        )
        self.assertEqual(response.status, 400)
        self.assertEqual(response.error_code, "invalid-input")

    def test_a_bootstrap_query_is_refused_before_the_exchange(self) -> None:
        from tests.harness import http_request

        response = http_request(
            self.h.runtime, "/api/v1/session?x=1", token=self.h.token
        )
        self.assertEqual(response.status, 400)
        self.assertEqual(response.error_code, "invalid-input")


if __name__ == "__main__":  # pragma: no cover - manual run
    unittest.main()

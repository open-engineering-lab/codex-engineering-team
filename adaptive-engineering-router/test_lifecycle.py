import concurrent.futures
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid

import router


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(temp) / "router"
        self.base.mkdir()
        agents = self.base.parent / "agents"
        agents.mkdir()
        for role in ("structural_engineer", "independent_auditor"):
            (agents / f"{role}.toml").touch()
        self.parent = str(uuid.uuid4())
        self.clock = self.enterContext(patch.object(router, "now_ms", return_value=100_000))
        self.enterContext(patch.object(router, "BASE", self.base))
        self.enterContext(patch.object(router, "inventory", return_value={
            "quota_used_percent": 10, "models": {"m": {"efforts": ["high"]}}}))

    def route(self, stage, **kwargs):
        return router.execute("route", {
            "stage": stage, "agent": "structural_engineer", "parent": self.parent,
            "minimum_fit": 4, "candidates": [dict(model="m", effort="high", fit=5, cost=2)],
            **kwargs})

    def authorize(self, route_id, parent=None):
        return router.execute("authorize_launch", {"id": route_id, "parent": parent or self.parent})

    def test_reservation_expiry_and_reuse(self):
        route = self.route("expiry")
        self.assertEqual(route["action"], "reserved")
        self.clock.return_value = route["expires_ms"]
        self.assertFalse(self.authorize(route["id"])["updated"])
        self.assertEqual(self.route("expiry")["action"], "reserved")
        self.assertIn("expired", [x["state"] for x in router.execute("slots", {})["history"]])

    def test_launch_survives_parent_loss_and_missing_telemetry(self):
        route = self.route("interruption", critical=True)
        self.assertFalse(self.authorize(route["id"], str(uuid.uuid4()))["updated"])
        self.assertEqual(self.authorize(route["id"])["action"], "spawn")
        self.assertFalse(self.authorize(route["id"])["updated"])
        self.clock.return_value = route["expires_ms"] + 1
        self.assertEqual(router.execute("slots", {})["pending"][0]["phase"], "launching")
        self.assertFalse(router.execute("confirm_launch", {
            "id": route["id"], "parent": self.parent, "thread": str(uuid.uuid4())})["updated"])
        for status in ("verified", "cancelled"):
            self.assertFalse(router.execute("finish", {"id": route["id"], "status": status})["updated"])

    def test_parallel_locks_and_audit_slot(self):
        main = self.route("main", critical=True)
        self.authorize(main["id"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda i: self.route(f"peer{i}", parent=str(uuid.uuid4())), range(5)))
        self.assertEqual(sum(item["action"] == "reserved" for item in outcomes), 2)
        audit = self.route("audit", agent="independent_auditor", audit_for=main["id"])
        self.assertEqual(audit["action"], "reserved")

    def test_explicit_release_of_legacy_row_and_history(self):
        with closing(sqlite3.connect(self.base / "routes.sqlite3")) as db, db:
            router.init(db)
            db.execute("INSERT INTO routes(id,stage,agent,model,effort,reason,mode,status,stamp)"
                       " VALUES('old','stage','agent','m','high','fixture','adaptive','pending',0)")
        self.assertEqual(router.execute("slots", {})["pending"][0]["phase"], "legacy")
        with self.assertRaises(ValueError):
            router.execute("release_lost", {"id": "old"})
        self.assertTrue(router.execute("release_lost", {
            "id": "old", "confirm": "old", "reason": "Test fixture intentionally has no native launch"
        })["updated"])
        with closing(sqlite3.connect(self.base / "routes.sqlite3")) as db, db:
            self.assertEqual(db.execute("SELECT status FROM routes WHERE id='old'").fetchone()[0],
                             "cancelled")
            self.assertEqual(db.execute("SELECT count(*) FROM route_events").fetchone()[0], 2)

    def test_bound_child_is_never_administratively_released(self):
        route = self.route("active")
        self.authorize(route["id"])
        # Seed a SQLite state directly to test the release guard. No runtime evidence is written.
        with closing(sqlite3.connect(self.base / "routes.sqlite3")) as db, db:
            db.execute("UPDATE routes SET phase='running',child=? WHERE id=?",
                       (str(uuid.uuid4()), route["id"]))
        self.assertFalse(router.execute("release_lost", {
            "id": route["id"], "confirm": route["id"], "reason": "Even explicit release must be blocked"
        })["updated"])


class RecoveryTests(unittest.TestCase):
    setUp = LifecycleTests.setUp
    route = LifecycleTests.route
    authorize = LifecycleTests.authorize

    def begin(self, *, confirm=True, critical=False, role="structural_engineer"):
        self.rid = self.route("run", critical=critical)["id"]
        self.child = str(uuid.uuid4())
        self.role = role
        self.root = str(uuid.uuid4())
        self.turn = str(uuid.uuid4())
        self.folder = self.base.parent / "sessions/2026/12/29"
        self.folder.mkdir(parents=True)
        self.authorize(self.rid)
        self.write(self.parent, "session_meta", id=self.parent)
        self.write(self.parent, type="task_started", turn_id=self.root)
        self.write(self.child, "session_meta", id=self.child, agent_role=role,
                   timestamp="1970-01-01T00:01:41Z",
                   source={"subagent": {"thread_spawn": {"parent_thread_id": self.parent}}})
        self.write(self.child, type="task_started", turn_id=self.turn, root_turn_id=self.root)
        self.write(self.child, "turn_context", model="m", effort="high")
        if confirm:
            self.assertTrue(router.execute("confirm_launch", self.params())["updated"])

    def params(self):
        return dict(id=self.rid, parent=self.parent, thread=self.child)

    def path(self, uid):
        return self.folder / f"rollout-test-{uid}.jsonl"

    def write(self, uid, kind="event_msg", **data):
        import json
        stamp = "1970-01-01T00:01:39Z" if uid == self.parent and data.get("type") == "task_started" else "1970-01-01T00:01:42Z"
        with self.path(uid).open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(timestamp=stamp, type=kind, payload=data)) + "\n")

    def done(self, parent=False, limit=False):
        self.write(self.parent if parent else self.child, type="task_complete",
                   turn_id=self.root if parent else self.turn,
                   error={"codex_error_info": "usage_limit_exceeded"} if limit else None)

    def slots(self):
        return router.execute("slots", {})

    def test_limit_error_cannot_pass_and_next_route_recovers(self):
        self.begin()
        self.done(limit=True)
        self.assertFalse(router.execute("finish", dict(**self.params(), status="verified"))["updated"])
        self.assertEqual(self.route("run", capacity=1)["action"], "reserved")
        for _ in range(2):
            hist = [e for e in self.slots()["history"] if e["route_id"] == self.rid]
            self.assertEqual((len(hist), hist[0]["state"], hist[0]["reason"]),
                             (4, "cancelled", "usage_limit_exceeded"))

    def test_review_then_parent_limit(self):
        self.begin(critical=True)
        self.done()
        self.assertEqual(len(self.slots()["pending"]), 1)
        self.assertEqual(router.execute("finish", dict(**self.params(), status="verified"))["reason"],
                         "independent_audit_required")
        self.done(parent=True, limit=True)
        self.assertFalse(self.slots()["pending"])
        self.assertEqual(self.slots()["history"][0]["state"], "unverified")
        self.assertEqual(self.route("run", critical=True)["reason"], "unverified")

    def test_normal_finish_works(self):
        self.begin()
        self.done()
        self.assertTrue(self.slots()["pending"])
        self.assertTrue(router.execute("finish", dict(**self.params(), status="verified"))["updated"])
        self.assertFalse(self.slots()["pending"])
        self.assertEqual(self.slots()["history"][0]["state"], "verified")

    def test_child_live_despite_parent_error_and_age(self):
        self.begin()
        self.done(parent=True, limit=True)
        self.clock.return_value += 86400000
        self.assertEqual(self.route("peer", capacity=1)["reason"], "parallel_limit")
        self.write(self.child, type="turn_aborted", turn_id=self.turn)
        self.assertFalse(self.slots()["pending"])

    def test_unconfirmed_after_interrupted_launch(self):
        self.begin(confirm=False)
        self.write(self.parent, type="item_completed",
                   item=dict(type="SubAgentActivity", kind="started", agent_thread_id=self.child))
        self.done(parent=True, limit=True)
        self.assertTrue(self.slots()["pending"])
        self.done(limit=True)
        self.assertFalse(self.slots()["pending"])

    def test_no_duplicate_after_uncertain_spawn(self):
        self.begin(confirm=False)
        self.write(self.parent, "response_item", type="function_call", name="spawn_agent")
        self.done(parent=True, limit=True)
        self.clock.return_value += 86400000
        self.assertTrue(self.slots()["pending"])

    def test_limit_before_spawn(self):
        self.begin(confirm=False)
        self.path(self.child).unlink()
        self.done(parent=True, limit=True)
        self.assertTrue(self.slots()["pending"])
        self.clock.return_value += 130000
        self.assertFalse(self.slots()["pending"])

    def test_new_child_turn_invalidates_old_end(self):
        self.begin()
        self.done(limit=True)
        self.write(self.child, type="task_started", turn_id=str(uuid.uuid4()), root_turn_id=self.root)
        self.assertTrue(self.slots()["pending"])

    def test_wrong_role_partial_and_missing_files(self):
        self.begin()
        self.done(limit=True)
        f = self.path(self.child)
        contents = f.read_bytes()
        for data in (contents.replace(b"structural_engineer", b"other"),
                     contents.replace(self.parent.encode(), str(uuid.uuid4()).encode()),
                     contents + b'{"type":', b""):
            f.write_bytes(data)
            self.assertTrue(self.slots()["pending"])
        f.unlink()
        self.assertTrue(self.slots()["pending"])

    def native_index(self, updated):
        with closing(sqlite3.connect(self.base.parent / "state_5.sqlite")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, updated_at_ms INTEGER)")
            db.execute("INSERT OR REPLACE INTO threads VALUES (?,?)", (self.child, updated))

    def test_crashed_owner_requires_grace_period_and_no_new_activity(self):
        self.begin()
        restart = self.path(self.child).stat().st_mtime_ns // 1_000_000 + 1000
        with patch.object(router, "owner_replaced", return_value=restart):
            self.native_index(restart - 1000)
            self.clock.return_value = restart + 100
            self.assertTrue(self.slots()["pending"])
            self.clock.return_value += 130000
            self.assertFalse(self.slots()["pending"])
            self.assertEqual(self.slots()["history"][0]["reason"], "app_server_interrupted")

    def test_restarted_application_active_child(self):
        self.begin()
        self.clock.return_value += 86400000
        self.native_index(100000)
        with patch.object(router, "owner_replaced", return_value=101000):
            self.assertTrue(self.slots()["pending"])

    def test_following_parent_turn(self):
        self.begin()
        self.done()
        self.write(self.parent, type="task_started", turn_id=str(uuid.uuid4()))
        self.assertFalse(self.slots()["pending"])
        self.assertEqual(self.slots()["history"][0]["state"], "unverified")

    def test_delayed_log_with_new_native_activity(self):
        self.begin()
        restart = self.path(self.child).stat().st_mtime_ns // 1_000_000 + 1000
        self.clock.return_value = restart + 200000
        with patch.object(router, "owner_replaced", return_value=restart):
            self.assertTrue(self.slots()["pending"])  # missing index
            self.native_index(restart + 1)
            self.assertTrue(self.slots()["pending"])  # active in index only

    def test_subscription_limit_is_still_enforced_after_cleanup(self):
        self.begin()
        self.done(limit=True)
        router.inventory.return_value["quota_used_percent"] = 100
        self.assertEqual(self.route("retry")["reason"], "subscription_window_exhausted")
        self.assertFalse(self.slots()["pending"])
        router.inventory.return_value["quota_used_percent"] = 10
        self.assertEqual(self.route("retry")["action"], "reserved")

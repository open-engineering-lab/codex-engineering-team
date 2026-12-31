import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import metrics


class MetricsTests(unittest.TestCase):
    def test_inventory_does_not_export_settings_values(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "AGENTS.md").write_text("test", encoding="utf-8")
            (home / "config.toml").write_text('[mcp_servers.test]\nsecret="sensitive"\n', encoding="utf-8")
            result = metrics.inventory(home)
            self.assertEqual(result["agents_md"]["bytes"], 4)
            self.assertEqual(result["mcp"], ["test"])
            self.assertNotIn("sensitive", json.dumps(result))

    def test_capture_is_incremental_and_skips_partial_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            native = home / "sessions/2026/12/17"
            native.mkdir(parents=True)
            state = home / "state"
            thread = "00000000-0000-0000-0000-000000000001"
            log = native / f"rollout-test-{thread}.jsonl"
            log.write_text(json.dumps({"type": "session_meta", "payload": {"id": thread}}) +
                           '\n{"type":"event_msg","payload":{"type":"task_complete"}}',
                           encoding="utf-8")
            with patch.object(metrics, "router_call", return_value={"recorded": True}) as call:
                self.assertEqual(metrics.collect(home, state)["recorded"], 0)
                with log.open("ab") as stream:
                    stream.write(b"\n")
                self.assertEqual(metrics.collect(home, state)["recorded"], 1)
                self.assertEqual(metrics.collect(home, state)["scanned"], 0)
                call.assert_called_once_with(home, "record_root", {"thread": thread})

    def test_cached_share_requires_coverage(self):
        values = {key: {"total": 10, "observed": 2} for key in
                  ("input_tokens", "cached_input_tokens", "uncached_input_tokens", "output_tokens",
                   "reasoning_tokens")}
        values["cached_input_tokens"]["observed"] = 1
        data = {"roots_by_completion": {"count": 2, **values}, "routes_by_reservation": {},
                "since": "begin", "until": "end"}
        with patch.object(metrics, "router_call", return_value=data):
            report = metrics.report(Path("."), "all")
        self.assertIsNone(report["roots_by_completion"]["cached_share"])
        self.assertIn("н/д", metrics.markdown(report))


if __name__ == "__main__":
    unittest.main()

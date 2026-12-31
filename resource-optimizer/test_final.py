import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ledger
import metrics
import practical
import profiles


class FinalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.state = self.home / "state"
        thread = "00000000-0000-0000-0000-000000000001"
        folder = self.home / "sessions/2026/12/17"
        folder.mkdir(parents=True)
        self.log = folder / f"rollout-test-{thread}.jsonl"
        self.event("session_meta", "17", id=thread)

    def event(self, category, day, **payload):
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"timestamp": f"2026-12-{day}T12:00:00+00:00","type":category,"payload":payload})+"\n")

    def usage(self, day, total, last):
        def counters(n):
            return dict(input_tokens=n,cached_input_tokens=0,output_tokens=0,reasoning_output_tokens=0)
        self.event("event_msg",day,type="token_count",
                   info={"total_token_usage":counters(total),"last_token_usage":counters(last)})

    def window(self, day, end):
        return ledger.summary(self.state, ledger.stamp(f"2026-12-{day}T00:00:00+00:00"),
                              ledger.stamp(f"2026-12-{end}T00:00:00+00:00"))

    def test_continuation_dedup_and_reset(self):
        self.usage("17",100,100)
        metrics.collect(self.home,self.state,now=0)
        self.usage("18",150,50)
        self.usage("18",150,50)
        self.usage("19",20,20)
        metrics.collect(self.home,self.state,now=0)
        self.assertEqual(0,metrics.collect(self.home,self.state,now=0)["scanned"])
        self.assertEqual(100,self.window("17","18")[0]["input_tokens"])
        self.assertEqual(50,self.window("18","19")[0]["input_tokens"])
        self.assertEqual(20,self.window("19","20")[0]["input_tokens"])
        self.assertEqual(1,self.window("19","20")[0]["discontinuities"])

    def test_retry_unchanged_rollout(self):
        self.event("event_msg","17",type="task_complete")
        with patch.object(metrics,"router_call",side_effect=[{"recorded":False},{"recorded":True}]) as call:
            self.assertEqual({"pending":1},metrics.collect(self.home,self.state,now=0)["queue"])
            self.assertEqual(0,metrics.collect(self.home,self.state,now=30)["recorded"])
            ready = metrics.collect(self.home,self.state,now=61)
            self.assertEqual(0,ready["scanned"])
            self.assertEqual(1,ready["recorded"])
            self.assertEqual({},ready["queue"])
            self.assertEqual(2,call.call_count)

    def test_retry_limit(self):
        self.event("event_msg","17",type="task_complete")
        with patch.object(metrics,"router_call",return_value={"recorded":False}) as call:
            for now in (0,61,182,423,1000):
                r=metrics.collect(self.home,self.state,now=now)
            self.assertEqual({"unavailable":1},r["queue"])
            self.assertEqual(4,call.call_count)

    def test_schema_gap_and_bad_event(self):
        self.event("event_msg","17",type="token_count",info={"unexpected":{}})
        self.usage("18",150,50)
        r=metrics.collect(self.home,self.state,now=0)
        self.assertEqual(1,r["malformed"])
        self.assertEqual(50,self.window("18","19")[0]["input_tokens"])

    def test_profiles_reversible(self):
        folder=self.home/"agents"
        folder.mkdir()
        common="## MCP и локальные приложения\n\nRead rules.\n\n"
        for role in profiles.ROLES:
            data=json.dumps(f"## Rules\n{role}\n{common}### Специализация\nAudit.\n",ensure_ascii=False)
            (folder/(role+".toml")).write_text(f'name="{role}"\ndeveloper_instructions={data}',encoding="utf-8")
        edits, guide = profiles.plan(self.home,self.state,True)
        self.assertEqual(common,guide)
        self.assertEqual(15,len(edits))
        p=self.state/"guides/profile-mcp.md"
        p.parent.mkdir(parents=True)
        p.write_text(guide,encoding="utf-8")
        for path,_,changed in edits:
            path.write_bytes(changed)
        reverted,_=profiles.plan(self.home,self.state,False)
        self.assertEqual({p:before for p,before,_ in edits},{p:after for p,_,after in reverted})

    def test_units_guard_dimensions(self):
        self.assertEqual("1250.00", practical.convert("1.25","kN","N"))
        with self.assertRaises(ValueError):
            practical.convert("1","kN","MPa")

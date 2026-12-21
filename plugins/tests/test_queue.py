"""Synthetic handoff failures and resumption. No network or real dispatch."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "skills/verify-citations/scripts"))
import native_queue as q
import verifier as v


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.draft = self.root / "draft.json"
        self.claim = self.root / "manuscript.txt"
        self.claim.write_text("Example.")
        q.save_new(self.root / "source.json", dict(tier="abstract_only", text="Example."))
        q.save_new(self.draft, [dict(id=i, sentence="Example.", source_file="source.json",
                                    relation="silent", quote=None) for i in ("1","2")])

    def request(self, stage="first", ident="1"):
        self.path = self.root / (ident + stage + ".json")
        args = q.prepare(self.draft, stage, self.path, [ident], None, None, True)["spawn_arguments"]
        name = "/root/" + args["task_name"]
        self.spawn = {"task_name": name}
        row = dict(id=ident, relation="supports", quote="Example.", reason="Test.", uncertain=False)
        self.snapshot = {"agents": [dict(agent_name=name, agent_status={"completed":json.dumps({"rows":[row]})})]}
        self.record = self.path.with_suffix(".record.json")

    def blocked(self):
        with self.assertRaisesRegex(ValueError,"Finish recording"):
            q.prepare(self.draft, "second", self.root / "blocked.json", ["1"], None, None, True)

    def finish(self):
        out = self.path.with_suffix(".out.json")
        q.commit(self.draft, self.path, self.record, out)
        self.draft = out

    def test_four_handoffs_resume_from_disk(self):
        for ident in ("1","2"):
            for stage in ("first","second"):
                self.request(stage, ident)
                self.blocked()
                q.capture(self.path, self.spawn, self.snapshot, self.record)
                self.snapshot.clear()
                self.blocked()
                self.finish()
        v.finalize(self.draft, self.claim, self.root / "report")
        result = v.check_export(self.root / "report.json", require_complete=True)
        self.assertEqual((result["executions_checked"],result["complete_pairs"]),(4,2))

    def test_bad_or_extra_capture_cannot_release(self):
        self.request()
        for bad in ([], self.snapshot["agents"]*2, [dict(agent_name=self.spawn["task_name"],agent_status="running")]):
            with self.assertRaises(ValueError):
                q.capture(self.path,self.spawn,{"agents":bad},self.record)
            self.assertFalse(self.record.exists())
            self.blocked()
        with self.assertRaises(ValueError):
            q.abandon(self.root / "wrong.json","unavailable")
        result = q.abandon(self.path,"lost test snapshot")
        self.assertEqual(q.read(result["saved"])["status"],"unverified")
        self.assertTrue(self.path.exists())
        self.request("second")

    def test_import_failure_retains_completed_capture(self):
        self.request()
        q.capture(self.path,self.spawn,self.snapshot,self.record)
        with self.assertRaises(FileExistsError):
            q.capture(self.path,self.spawn,self.snapshot,self.record)
        source = self.root / "source.json"
        before = source.read_bytes()
        source.write_text('{"tier":"abstract_only","text":"changed"}')
        with self.assertRaises(ValueError):
            self.finish()
        self.blocked()
        source.write_bytes(before)
        self.finish()

    def test_pending_second_only_is_not_disagreement(self):
        self.request("second")
        q.capture(self.path,self.spawn,self.snapshot,self.record)
        self.finish()
        rows = v.finalize(self.draft, self.claim, self.root / "report")
        for row in rows:
            self.assertEqual(row["review_categories"],["review_execution_pending"])
        report = self.root / "report.json"
        self.assertEqual(v.check_export(report)["pending_pairs"],2)
        with self.assertRaisesRegex(ValueError,"incomplete"):
            v.check_export(report, require_complete=True)

    def test_recover_after_write_without_extra_execution(self):
        self.request()
        q.capture(self.path, self.spawn, self.snapshot, self.record)
        out = self.path.with_suffix(".out.json")
        q.review.import_native(self.draft, self.path, self.record, out)
        before = out.read_bytes()
        self.blocked()
        changed = q.read(out)
        changed[0]["human_notes"] = "New note"
        out.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, "differs"):
            self.finish()
        self.blocked()
        out.write_bytes(before)
        self.finish()
        self.assertEqual(out.read_bytes(), before)
        self.assertEqual(len(list((self.root / "model_runs").iterdir())), 1)
        self.request("second")

    def test_crosscheck_detects_one_changed_reason(self):
        self.request()
        answer = self.root / "answer.json"
        result = json.loads(self.snapshot["agents"][0]["agent_status"]["completed"])
        result["rows"][0]["reason"] = "Different."
        q.save_new(answer, result)
        with self.assertRaisesRegex(ValueError, "differs"):
            q.capture(self.path, self.spawn, self.snapshot, self.record, answer)
        self.blocked()
        self.assertFalse(self.record.exists())

    def test_failed_preparation_allows_retry(self):
        with self.assertRaisesRegex(ValueError, "present"):
            self.request("first","missing")
        self.request()

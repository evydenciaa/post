import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import date, datetime, timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
def load(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/"tools"/file)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
q=load("evy_queue","publish_queue.py")
cal=load("evy_calendar","campaign_calendar.py")

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=q.connect(Path(self.tmp.name)/"test.sqlite3")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)
        self.plan={"workspace_scope":"test-workspace","items":[{"integration_id":"test","format":"carousel","caption":"example","scheduled_at":"2030-12-20T18:00:00-03:00","settings":{},"media":[{"sha256":"a"*64,"path":"workspace/inbox/test.jpg"}]}]}
        self.plan["approval_digest"]=q.fingerprint(self.plan)
    def reserve(self):
        with patch.object(q.post,"validate"):
            return q.reserve(self.db,self.plan,0)
    def test_duplicate_and_persistence(self):
        job=self.reserve()
        with self.assertRaises(q.sqlite3.IntegrityError): self.reserve()
        db2=q.connect(Path(self.tmp.name)/"test.sqlite3")
        try: self.assertEqual(db2.execute("SELECT state FROM jobs WHERE key=?",(job,)).fetchone()[0],"RESERVED")
        finally: db2.close()
    def test_mutated_approval(self):
        self.plan["items"][0]["caption"]="changed"
        with self.assertRaises(ValueError): self.reserve()
    def test_unknown_blocks_retry(self):
        job=self.reserve(); q.mark(self.db,job,"UNKNOWN")
        with self.assertRaises(q.sqlite3.IntegrityError): self.reserve()
        with self.assertRaises(ValueError): q.mark(self.db,job,"QUEUE")
        q.mark(self.db,job,"QUEUE","remote1")
        q.mark(self.db,job,"PUBLISHED","remote1")
    def test_media_reuse_other_slot(self):
        self.reserve()
        self.plan["items"][0]["scheduled_at"]="2030-12-21T18:00:00-03:00"
        self.plan["approval_digest"]=q.fingerprint(self.plan)
        with self.assertRaises(q.sqlite3.IntegrityError): self.reserve()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],1)
    def test_upload_and_payload(self):
        with patch.object(q.post,"validate"):
            self.assertEqual(q.claim_upload(self.db,self.plan,0,0)["action"],"upload")
            with self.assertRaises(ValueError): q.claim_upload(self.db,self.plan,0,0)
            q.confirm_upload(self.db,"test-workspace","a"*64,"media1","https://example.test/asset.jpg")
            self.assertEqual(q.claim_upload(self.db,self.plan,0,0)["action"],"reuse")
            with self.assertRaises(ValueError): q.payload(self.db,self.plan,0)
            self.reserve()
            data=q.payload(self.db,self.plan,0)
            self.assertEqual(data["posts"][0]["value"][0]["image"][0]["id"],"media1")
            self.assertEqual(data["date"],"2030-12-20T21:00:00Z")
    def test_calendar_conflict(self):
        config={"minimum_gap_minutes":240,"default_max_feed_posts_per_profile_day":2}
        rows=[{"local":"2026-12-14T11:45:00-03:00","utc":"2026-12-14T14:45:00+00:00","goal":"test"}]
        existing={"posts":[{"integrationId":"test","publishDate":"2026-12-14T15:00:00","state":"QUEUE"}]}
        self.assertEqual(cal.assign(config,rows,{"primary":"test"},existing),[])
    def test_calendar(self):
        config={"phases":[{"start":"2026-12-14","end":"2026-12-14","candidate_times":["11:45"],"goal":"test"}]}
        rows=cal.candidates(config,date(2026,12,14),date(2026,12,14),datetime(2026,12,13,tzinfo=timezone.utc))
        self.assertEqual(rows[0]["utc"],"2026-12-14T14:45:00+00:00")
if __name__=="__main__": unittest.main()

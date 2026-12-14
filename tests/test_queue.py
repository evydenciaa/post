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
q=load("evy_queue","queue.py")
cal=load("evy_calendar","campaign_calendar.py")

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=q.connect(Path(self.tmp.name)/"test.sqlite3")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)
        self.plan={"items":[{"integration_id":"test","format":"carousel","caption":"example","scheduled_at":"2030-12-20T18:00:00-03:00","settings":{},"media":[{"sha256":"a"*64}]}]}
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
    def test_calendar(self):
        config={"phases":[{"start":"2026-12-14","end":"2026-12-14","candidate_times":["11:45"],"goal":"test"}]}
        rows=cal.candidates(config,date(2026,12,14),date(2026,12,14),datetime(2026,12,13,tzinfo=timezone.utc))
        self.assertEqual(rows[0]["utc"],"2026-12-14T14:45:00+00:00")
if __name__=="__main__": unittest.main()

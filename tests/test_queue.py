import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import date, datetime, timedelta, timezone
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
        self.assertEqual(job, q.post.item_key(self.plan["items"][0]))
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
    def test_reexport_of_same_source_is_blocked_for_same_profile(self):
        item = self.plan["items"][0]
        item["media"][0]["source_sha256"] = "b" * 64
        self.plan["approval_digest"] = q.fingerprint(self.plan)
        self.reserve()
        item["media"][0]["sha256"] = "c" * 64
        item["scheduled_at"] = "2030-12-21T18:00:00-03:00"
        self.plan["approval_digest"] = q.fingerprint(self.plan)
        with patch.object(q.post, "validate"), self.assertRaisesRegex(ValueError, "already reserved"):
            q.claim_upload(self.db, self.plan, 0, 0)
        with self.assertRaises(q.sqlite3.IntegrityError):
            self.reserve()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
        item["integration_id"] = "another-profile"
        self.plan["approval_digest"] = q.fingerprint(self.plan)
        self.reserve()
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

    def test_campaign_cadence_and_stagger(self):
        config = json.loads((ROOT / "config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
        rows = cal.assign_profiles(config, date(2026, 12, 20), date(2026, 12, 21), {"ig": "1", "fb": "2"},
                                   {"posts": []}, [{"id": "1", "platform": "instagram", "disabled": False},
                                                   {"id": "2", "platform": "facebook", "disabled": False}],
                                   now=datetime(2026, 12, 20, tzinfo=timezone.utc))
        ig = [datetime.fromisoformat(r["local"]) for r in rows if r["profile_alias"] == "ig"]
        self.assertEqual(len(ig), 20)
        self.assertEqual(len(rows), 32)
        self.assertEqual(len({r["utc"] for r in rows}), 32)
        self.assertTrue(all(b - a >= timedelta(minutes=30) for a, b in zip(ig, ig[1:])))
        self.assertEqual({r["local"][:10] for r in rows},{"2026-12-20","2026-12-21"})

    def test_measured_window_and_stricter_limits_after_default_times(self):
        config = json.loads((ROOT / "config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
        day = date(2026, 12, 14)
        preferences = {"ig": {"max_posts_per_day": 3, "minimum_gap_minutes": 60, "windows": {str(day): [
            {"start": "20:45", "end": "23:00", "source": "instagram_insights"}
        ]}}}
        existing = {"posts": [{"integrationId": "1", "publishDate": "2026-12-14T23:00:00Z", "state": "QUEUE"}]}
        rows = cal.assign_profiles(config, day, day, {"ig": "1"}, existing,
                                   [{"id": "1", "platform": "instagram", "disabled": False}], preferences,
                                   now=datetime(2026, 12, 14, 23, 40, tzinfo=timezone.utc))
        self.assertEqual([row["utc"] for row in rows], ["2026-12-15T00:00:00+00:00", "2026-12-15T01:00:00+00:00"])
        self.assertTrue(all(row["timing_source"] == "instagram_insights" for row in rows))
        rows_lead = cal.assign_profiles(config, day, day, {"ig": "1"}, existing,
                                        [{"id": "1", "platform": "instagram", "disabled": False}], preferences,
                                        now=datetime(2026, 12, 14, 23, 40, tzinfo=timezone.utc), lead_minutes=30)
        self.assertEqual([row["utc"] for row in rows_lead], ["2026-12-15T00:15:00+00:00", "2026-12-15T01:15:00+00:00"])
        rows_late = cal.assign_profiles(config, day, day, {"ig": "1"}, existing,
                                        [{"id": "1", "platform": "instagram", "disabled": False}], preferences,
                                        now=datetime(2026, 12, 14, 23, 40, tzinfo=timezone.utc), lead_minutes=120)
        self.assertEqual([row["utc"] for row in rows_late], ["2026-12-15T01:45:00+00:00"])

    def test_queue_busy_blocks_reserved_slot(self):
        config = json.loads((ROOT / "config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
        db_path = Path(self.tmp.name) / "busy.sqlite3"
        db = q.connect(db_path)
        try:
            plan = {
                "workspace_scope": "test-workspace",
                "items": [{
                    "integration_id": "1", "platform": "instagram", "format": "photo", "caption": "Natal",
                    "scheduled_at": "2026-12-20T10:45:00-03:00", "settings": {"post_type": "post"},
                    "media": [{"sha256": "d" * 64, "path": "workspace/inbox/a.jpg", "consent_confirmed": True}],
                }],
            }
            plan["approval_digest"] = q.fingerprint(plan)
            with patch.object(q.post, "validate"):
                q.reserve(db, plan, 0)
        finally:
            db.close()
        busy = cal.queue_busy(db_path, cal.local_zone(config))
        rows = cal.assign_profiles(
            config, date(2026, 12, 20), date(2026, 12, 20), {"ig": "1"}, {"posts": []},
            [{"id": "1", "platform": "instagram", "disabled": False}],
            now=datetime(2026, 12, 20, tzinfo=timezone.utc), busy_extra=busy,
        )
        reserved_dt = datetime.fromisoformat("2026-12-20T10:45:00-03:00")
        self.assertTrue(all(abs(datetime.fromisoformat(r["local"]) - reserved_dt) >= timedelta(minutes=30) for r in rows))
        self.assertGreaterEqual(len(rows), 8)
        self.assertLessEqual(len(rows), 10)
    def test_full_13_profile_capacity(self):
        cfg=json.loads((ROOT/"config/campaigns/natal-2026.json").read_text())
        integrations=[]
        accounts={}
        for platform,count in (("instagram",6),("facebook",5),("tiktok",1),("pinterest",1)):
            for i in range(count):
                key=f"{platform}-{i}"
                accounts[key]=key
                integrations.append({"id":key,"platform":platform,"disabled":False})
        day=date(2026,12,15)
        rows=cal.assign_profiles(cfg,day,day,accounts,{"posts":[]},integrations,now=datetime(2026,12,15,3,tzinfo=timezone.utc))
        self.assertEqual(len(rows),99)
        self.assertEqual(len({r["profile_alias"] for r in rows}),13)
    def test_session_claim_blocks_different_photo(self):
        self.plan["session_id"]="session-test"
        self.plan["approval_digest"]=q.fingerprint(self.plan)
        self.reserve()
        self.plan["items"][0]["media"][0]["sha256"]="c"*64
        self.plan["items"][0]["scheduled_at"]="2030-12-21T18:00:00-03:00"
        self.plan["approval_digest"]=q.fingerprint(self.plan)
        with self.assertRaises(q.sqlite3.IntegrityError):
            self.reserve()
    def test_dedup_remote_local_occupancy(self):
        cfg={"minimum_gap_minutes":0,"default_max_feed_posts_per_profile_day":2}
        dt=datetime.fromisoformat("2026-12-14T10:00:00-03:00")
        rows=[{"local":"2026-12-14T12:00:00-03:00","utc":"2026-12-14T15:00:00+00:00"}]
        existing={"posts":[{"integrationId":"1","publishDate":"2026-12-14T13:00:00Z"}]}
        self.assertEqual(len(cal.assign(cfg,rows,{"ig":"1"},existing,{"1":[dt]})),1)
if __name__=="__main__": unittest.main()

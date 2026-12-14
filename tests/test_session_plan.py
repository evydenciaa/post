import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageCms

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import import_session as imp
import post
import publish_queue as pq
import session_plan as sp
import visual_history as vh


class SessionPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        self.accounts = {
            "estudio-ig": "ig-1",
            "estudio-fb": "fb-1",
            "estudio-pin": "pin-1",
            "estudio-tt": "tt-1",
        }
        self.integrations = [
            {"id": "ig-1", "platform": "instagram", "disabled": False},
            {"id": "fb-1", "platform": "facebook", "disabled": False},
            {"id": "pin-1", "platform": "pinterest", "disabled": False},
            {"id": "tt-1", "platform": "tiktok", "disabled": False},
        ]
        self.defaults = {
            "workspace_scope": "test-org",
            "pinterest": {"board": "123456"},
            "tiktok": {"autoAddMusic": "no"},
            "lead_minutes": 30,
        }

    def make_folder(self, name, files):
        folder = self.root / "source" / name / "BAIXA" / "post"
        folder.mkdir(parents=True)
        for fname, color in files:
            Image.new("RGB", (250, 178), color).save(folder / fname, icc_profile=self.profile)
        return folder

    def test_multi_folder_separate_plans_x_cover_and_ai_off(self):
        f1 = self.make_folder("FamA", [("0a.jpg", (10, 20, 30)), ("0b.jpg", (40, 50, 60)), ("xCover.jpg", (70, 80, 90))])
        f2 = self.make_folder("FamB", [("0c.jpg", (11, 22, 33)), ("Xdestaque.jpg", (44, 55, 66))])
        f3 = self.make_folder("FamC", [("0d.jpg", (12, 23, 34)), ("0e.jpg", (45, 56, 67))])
        captions = {
            "0": {
                "estudio-ig": {"caption": "Sessao 1 IG", "media_ids": ["F02", "F01"]},
                "estudio-fb": {"caption": "Sessao 1 FB"},
                "estudio-pin": {"caption": "Sessao 1 Pin", "title": "Pin 1"},
                "estudio-tt": {"caption": "Sessao 1 TT", "title": "TT 1"},
            },
            "1": {
                "estudio-ig": {"caption": "Sessao 2 IG"},
                "estudio-fb": {"caption": "Sessao 2 FB"},
                "estudio-pin": {"caption": "Sessao 2 Pin", "title": "Pin 2"},
                "estudio-tt": {"caption": "Sessao 2 TT", "title": "TT 2"},
            },
            "2": {
                "estudio-ig": {"caption": "Sessao 3 IG"},
                "estudio-fb": {"caption": "Sessao 3 FB"},
                "estudio-pin": {"caption": "Sessao 3 Pin", "title": "Pin 3"},
                "estudio-tt": {"caption": "Sessao 3 TT", "title": "TT 3"},
            },
        }
        results = sp.build_session_plans(
            [f1, f2, f3],
            date(2026, 12, 14),
            date(2026, 12, 16),
            self.accounts,
            {"posts": []},
            self.integrations,
            self.defaults,
            captions=captions,
            root=self.root,
            now=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(len(results), 3)
        self.assertEqual([r["cover_image_id"] for r in results], ["F01", "F01", None])
        self.assertTrue(all(r["lint_ok"] and r["coverage_ok"] for r in results))

        # Session 1 and 2 must keep X cover first across all profiles even when custom media_ids put F02 first.
        for idx in (0, 1):
            plan = json.loads((self.root / results[idx]["plan_path"]).read_text(encoding="utf-8"))
            manifest = json.loads((self.root / "workspace" / "state" / "sessions" / f"{plan['session_id']}.json").read_text(encoding="utf-8"))
            cover_sha = manifest["items"][0]["sha256"]
            self.assertTrue(manifest["items"][0]["highlight_hint"])
            for item in plan["items"]:
                self.assertEqual(item["media"][0]["sha256"], cover_sha)
                self.assertTrue(all(m["consent_confirmed"] for m in item["media"]))
                if item["platform"] in ("instagram", "facebook"):
                    self.assertIs(item["settings"]["made_with_ai"], False)

        # Check multi-day rollover: IG fits 3 posts on 2026-12-14, FB/Pin/TT roll session 3 onto 2026-12-15.
        plan3 = json.loads((self.root / results[2]["plan_path"]).read_text(encoding="utf-8"))
        by_alias = {item["profile_alias"]: item["scheduled_at"] for item in plan3["items"]}
        self.assertTrue(by_alias["estudio-ig"].startswith("2026-12-14"))
        self.assertTrue(by_alias["estudio-fb"].startswith("2026-12-14"))
        self.assertTrue(by_alias["estudio-pin"].startswith("2026-12-14"))
        self.assertTrue(by_alias["estudio-tt"].startswith("2026-12-14"))

    def test_detects_queue_media_conflict(self):
        f1 = self.make_folder("FamDup", [("x1.jpg", (90, 91, 92)), ("02.jpg", (93, 94, 95))])
        prep = imp.prepare(f1, root=self.root)
        manifest = json.loads((self.root / prep["manifest"]).read_text(encoding="utf-8"))
        db_path = self.root / "workspace" / "state" / "queue.sqlite3"
        db = pq.connect(db_path)
        try:
            plan = {
                "workspace_scope": "test-org",
                "items": [{
                    "integration_id": "ig-1", "platform": "instagram", "format": "photo", "caption": "Old",
                    "scheduled_at": "2026-12-14T18:00:00-03:00", "settings": {"post_type": "post", "made_with_ai": False},
                    "media": [{"path": manifest["items"][0]["path"], "sha256": manifest["items"][0]["sha256"], "source_sha256": manifest["items"][0]["source_sha256"], "consent_confirmed": True}],
                }],
            }
            plan["approval_digest"] = pq.fingerprint(plan)
            with patch.object(pq.post, "validate"):
                pq.reserve(db, plan, 0)
        finally:
            db.close()

        res = sp.build_session_plans(
            [f1],
            date(2026, 12, 14),
            date(2026, 12, 15),
            self.accounts,
            {"posts": []},
            self.integrations,
            self.defaults,
            queue_path=db_path,
            root=self.root,
            now=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(len(res[0]["queue_conflicts"]), 1)
        self.assertEqual(res[0]["queue_conflicts"][0]["profile_alias"], "estudio-ig")


    def test_repeated_folder_returns_existing_plan(self):
        folder=self.make_folder("Repeated",[("X1.jpg",(2,4,6))])
        kwargs=dict(root=self.root,now=datetime(2026,12,14,12,tzinfo=timezone.utc))
        args=([folder],date(2026,12,14),date(2026,12,15),self.accounts,{"posts":[]},self.integrations,self.defaults)
        first=sp.build_session_plans(*args,**kwargs)
        plan=self.root/first[0]["plan_path"]
        before=plan.read_bytes()
        second=sp.build_session_plans(*args,**kwargs)
        self.assertEqual(second[0]["status"],"ALREADY_PLANNED")
        self.assertEqual(plan.read_bytes(),before)
        self.assertFalse(first[0]["lint_ok"]) # missing captions are not publishable

    def test_duplicate_input_and_backlog(self):
        first=self.make_folder("One",[("X1.jpg",(2,4,6))])
        second=self.make_folder("Two",[("X1.jpg",(3,5,7))])
        prefs={alias:{"max_posts_per_day":1} for alias in self.accounts}
        results=sp.build_session_plans([first,first,second],date(2026,12,14),date(2026,12,14),self.accounts,{"posts":[]},self.integrations,self.defaults,preferences=prefs,root=self.root,now=datetime(2026,12,14,12,tzinfo=timezone.utc))
        self.assertEqual(results[1]["status"],"DUPLICATE_INPUT")
        self.assertEqual(results[2]["status"],"BACKLOG")
        self.assertEqual(len(results[2]["backlog"]),4)
    def test_choose_video_and_photo(self):
        manifest={"cover_image_id":"F01","items":[{"image_id":"F01","media_type":"photo","highlight_hint":True},{"image_id":"F02","media_type":"photo"},{"image_id":"F03","media_type":"video"}]}
        self.assertEqual(sp.choose_media(manifest,"instagram",{})[0],"carousel")
        self.assertEqual(sp.choose_media(manifest,"instagram",{"format":"video"})[0],"reel")
        fmt,items=sp.choose_media(manifest,"pinterest",{"format":"video"})
        self.assertEqual((fmt,[x["image_id"] for x in items]),("video",["F03","F01"]))

    def test_ten_photo_carousel_and_session_without_x_cover(self):
        files = [(f"foto_{i:02d}.jpg", (20 + i * 15, 40 + i * 10, 60 + i * 8)) for i in range(1, 11)]
        folder = self.make_folder("DezSemX", files)
        captions = {
            "0": {
                "estudio-ig": {"caption": "Carrossel completo com 10 fotos sem X escolhendo F04 como capa.", "cover_image_id": "F04"},
                "estudio-fb": {"caption": "Facebook 10 fotos capa F04.", "cover_image_id": "F04"},
                "estudio-tt": {"caption": "TikTok 10 fotos capa F04.", "title": "Natal", "cover_image_id": "F04"},
                "estudio-pin": {"caption": "Pin capa F04.", "title": "Natal Pin", "cover_image_id": "F04"},
            }
        }
        results = sp.build_session_plans(
            [folder],
            date(2026, 12, 14),
            date(2026, 12, 16),
            self.accounts,
            {"posts": []},
            self.integrations,
            self.defaults,
            captions=captions,
            root=self.root,
            now=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
        )
        self.assertTrue(results[0]["lint_ok"])
        self.assertIsNone(results[0]["cover_image_id"])
        plan = json.loads((self.root / results[0]["plan_path"]).read_text(encoding="utf-8"))
        manifest = json.loads((self.root / "workspace/state/sessions" / f"{plan['session_id']}.json").read_text(encoding="utf-8"))
        f04_sha = manifest["items"][3]["sha256"]
        by_plat = {item["platform"]: item for item in plan["items"]}
        for plat in ("instagram", "facebook", "tiktok"):
            self.assertEqual(by_plat[plat]["format"], "carousel")
            self.assertEqual(len(by_plat[plat]["media"]), 10)
            self.assertEqual(by_plat[plat]["media"][0]["sha256"], f04_sha)
        self.assertEqual(by_plat["pinterest"]["format"], "photo")
        self.assertEqual(len(by_plat["pinterest"]["media"]), 1)
        self.assertEqual(by_plat["pinterest"]["media"][0]["sha256"], f04_sha)

    def test_partial_audit_draft_blocked_before_scheduling(self):
        folder = self.make_folder("Parcial", [("01.jpg", (50, 60, 70)), ("02.jpg", (80, 90, 100))])
        now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        prep = imp.prepare(folder, root=self.root)
        manifest = json.loads((self.root / prep["manifest"]).read_text(encoding="utf-8"))
        sig = vh.session_signature(manifest)
        vdb = vh.connect(self.root / "workspace/state/visual-index.sqlite3")
        with vdb:
            vdb.execute("INSERT INTO history_scans VALUES(?,?,?,?,?,?)", ("test-org", "ig-1", now.isoformat(), now.isoformat(), now.isoformat(), 0))
            vdb.execute("INSERT INTO audit_results VALUES(?,?,?,?,?,?,?)", ("test-org", "ig-1", manifest["session_id"], sig, "NOT_FOUND_PARTIAL_SCAN", now.isoformat(), "[]"))
        vdb.close()

        blocked = sp.build_session_plans(
            [folder], date(2026, 12, 14), date(2026, 12, 15),
            self.accounts, {"posts": []}, self.integrations, self.defaults,
            root=self.root, now=now, require_visual_audit=True, allow_partial_draft=False,
        )
        self.assertEqual(blocked[0]["status"], "BACKLOG")

        drafted = sp.build_session_plans(
            [folder], date(2026, 12, 14), date(2026, 12, 15),
            self.accounts, {"posts": []}, self.integrations, self.defaults,
            captions={"0": {"estudio-ig": {"caption": "Rascunho parcial esperando auditoria."}}},
            root=self.root, now=now, require_visual_audit=True, allow_partial_draft=True,
        )
        self.assertEqual(drafted[0]["status"], "DRAFT_AUDIT_PENDING")
        self.assertFalse(drafted[0]["schedulable"])
        plan = json.loads((self.root / drafted[0]["plan_path"]).read_text(encoding="utf-8"))
        plan["approved_by"] = "tester"
        plan["approved_at"] = now.isoformat()
        plan["approval_digest"] = pq.fingerprint(plan)
        with self.assertRaisesRegex(ValueError, "visual audit"):
            post.validate(plan, now=now)
        qdb = pq.connect(self.root / "workspace/state/queue.sqlite3")
        try:
            with patch.object(pq.post, "validate"), self.assertRaisesRegex(ValueError, "visual audit"):
                pq.reserve(qdb, plan, 0)
        finally:
            qdb.close()

if __name__ == "__main__":
    unittest.main()

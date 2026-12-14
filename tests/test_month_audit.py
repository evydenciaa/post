import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageCms, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import audit_month as am
import discover_sessions as ds
import history_import as hi
import import_session as imp
import post
import publish_queue as pq
import visual_history as vh
import visual_match as vm


def _textured_scene(seed, size=(700, 500), center_variant=None):
    """Build a deterministic rich-texture synthetic image whose layout varies per seed."""
    rng = np.random.default_rng(seed)
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    fx = 11.0 + (seed % 19) * 1.7
    fy = 13.0 + (seed % 23) * 1.9
    phase = (seed % 37) * 0.4
    base_r = 120 + 55 * np.sin(xx / fx + phase) + 45 * np.cos(yy / fy) + rng.integers(-18, 19, size=(h, w))
    base_g = 90 + 50 * np.cos((xx + seed * 3) / (fy + 3.0) + yy / (fx + 5.0)) + rng.integers(-18, 19, size=(h, w))
    base_b = 110 + 60 * np.sin((xx - yy) / (15.0 + (seed % 17))) + rng.integers(-18, 19, size=(h, w))
    arr = np.clip(np.stack([base_r, base_g, base_b], axis=-1), 0, 255).astype(np.uint8)
    im = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(im)
    ox = int(rng.integers(10, 45))
    oy = int(rng.integers(10, 45))
    for i in range(6):
        x0 = (ox + i * (95 + (seed % 29))) % (w - 80)
        y0 = (oy + i * (41 + (seed % 31))) % max(60, h // 2 - 40)
        r = 18 + ((seed + i * 7) % 24)
        col = (int((60 + seed * 17 + i * 31) % 255), int((140 + seed * 11) % 255), int((70 + i * 43) % 255))
        if (seed + i) % 2 == 0:
            draw.ellipse((x0, y0, x0 + 2 * r, y0 + 2 * r), outline=col, width=4)
        else:
            draw.polygon([(x0, y0 + 2 * r), (x0 + r, y0), (x0 + 2 * r, y0 + 2 * r)], fill=col)
    cx, cy = w // 2, h // 2
    if center_variant == 0:
        draw.rectangle((cx - 110, cy - 90, cx + 110, cy + 90), fill=(195, 45, 50), outline=(255, 255, 255), width=5)
        for k in range(5):
            draw.line((cx - 95 + k * 42, cy - 75, cx - 75 + k * 42, cy + 75), fill=(245, 230, 140), width=6)
    elif center_variant == 1:
        draw.ellipse((cx - 115, cy - 95, cx + 115, cy + 95), fill=(40, 95, 195), outline=(255, 220, 80), width=6)
        draw.chord((cx - 80, cy - 60, cx + 80, cy + 60), 20, 300, fill=(240, 240, 240))
    else:
        for idx in range(7):
            x1 = int(rng.integers(20, w - 120))
            y1 = int(rng.integers(20, h - 120))
            rw = int(rng.integers(40, 120))
            rh = int(rng.integers(35, 110))
            c = tuple(int(v) for v in rng.integers(30, 240, size=3))
            if (seed + idx) % 2 == 0:
                draw.rectangle((x1, y1, x1 + rw, y1 + rh), outline=c, width=5)
            else:
                draw.ellipse((x1, y1, x1 + rw, y1 + rh), fill=c)
    return im


def _jpeg_bytes(im, quality=92, icc_profile=None):
    buf = io.BytesIO()
    kw = {"format": "JPEG", "quality": quality}
    if icc_profile:
        kw["icc_profile"] = icc_profile
    im.save(buf, **kw)
    return buf.getvalue()


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    def test_only_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            month = Path(tmp) / "DEZEMBRO"
            day = month / "11 12 2026"
            for name in ("a", "b", "c"):
                (day / name / "BAIXA").mkdir(parents=True)
            (day / "a" / "BAIXA" / "post").mkdir()
            (day / "a" / "BAIXA" / "post" / "X.jpg").write_bytes(b"example")
            (day / "b" / "BAIXA" / "post").mkdir()
            (day / "c" / "raw.jpg").write_bytes(b"not authorized")
            result = ds.discover(month)
            self.assertEqual((result["sessions_found"], result["without_post"], result["empty_post"]), (1, 1, 1))
            self.assertEqual((result["days_found"], result["total_client_folders"], result["photos_total"]), (1, 3, 1))

    def test_visual_candidate_not_automatic(self):
        im = _textured_scene(11)
        original = _jpeg_bytes(im, 95)
        a, _ = vh.fingerprint(original)
        b, _ = vh.fingerprint(original)
        self.assertEqual(vh.compare(a, b), "EXACT")
        resized = _jpeg_bytes(im.resize((350, 250)), 78)
        c, _ = vh.fingerprint(resized)
        detail = vm.compare_detail(a, c, img_a=original, img_b=resized)
        self.assertEqual(detail["match"], "POSSIBLE")
        self.assertNotEqual(vh.compare(a, c), "EXACT")

    def test_recompressed_resized_and_cropped_screenshot_sift_orb_ransac(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "11 12 2026" / "Sessao-5392" / "BAIXA" / "post"
            day.mkdir(parents=True)
            im = _textured_scene(42, size=(800, 572), center_variant=0)
            orig = _jpeg_bytes(im, 95, self.profile)
            (day / "01.jpg").write_bytes(orig)

            # Square cropped screenshot (aspect ratio shifted cleanly from 1.40 to 1.00) + lower quality.
            crop_box = (120, 40, 660, 540)
            cropped_im = im.crop(crop_box).resize((440, 440), Image.Resampling.LANCZOS)
            export_dir = root / "browser_audit"
            export_dir.mkdir()
            (export_dir / "ig_crop.jpg").write_bytes(_jpeg_bytes(cropped_im, 76))

            now = datetime.now(timezone.utc)
            prep = imp.prepare(day, root=root)
            manifest = json.loads((root / prep["manifest"]).read_text(encoding="utf-8"))
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            try:
                hi_manifest = {
                    "scope": "org-1",
                    "account": "ig-estudio",
                    "platform": "instagram",
                    "verified_by": "browser",
                    "source": "chrome-devtools-mcp",
                    "since": (now - timedelta(hours=2)).isoformat(),
                    "through": now.isoformat(),
                    "complete": True,
                    "all_children_reviewed": True,
                    "video_coverage_verified": True,
                    "items": [
                        {
                            "post_id": "p_crop",
                            "child_id": "c_1",
                            "permalink": "https://www.instagram.com/p/CropTest/",
                            "published": (now - timedelta(hours=1)).isoformat(),
                            "path": "ig_crop.jpg",
                        }
                    ],
                }
                hi.run(db, hi_manifest, export_dir, root=root)
                res = vh.audit(db, "org-1", "ig-estudio", manifest, root, now=now)
                self.assertEqual(res["state"], "POSSIBLE_MATCH")
                self.assertIn("GEOMETRIC_", res["evidence"][0]["method"])
                self.assertGreaterEqual(res["evidence"][0]["metrics"]["geometric"]["inliers"], 10)
                vh.confirm(db, "org-1", "ig-estudio", res["session_id"], res["signature"], "p_crop", "c_1", "F01")
                self.assertEqual(vh.state(db, "org-1", "ig-estudio", res["session_id"], res["signature"], now), "PUBLISHED_MATCHED")
            finally:
                db.close()

    def test_different_photos_same_studio_never_exact_and_rejectable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "11 12 2026" / "Sessao-5006" / "BAIXA" / "post"
            day.mkdir(parents=True)
            im_a = _textured_scene(77, size=(700, 500), center_variant=0)
            im_b = _textured_scene(77, size=(700, 500), center_variant=1)
            (day / "01.jpg").write_bytes(_jpeg_bytes(im_a, 95, self.profile))
            exp = root / "export"
            exp.mkdir()
            (exp / "other_pose.jpg").write_bytes(_jpeg_bytes(im_b, 92))

            fp_a, _ = vh.fingerprint(_jpeg_bytes(im_a, 95, self.profile))
            fp_b, _ = vh.fingerprint(_jpeg_bytes(im_b, 92))
            self.assertNotEqual(vm.compare(fp_a, fp_b), "EXACT")

            now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
            prep = imp.prepare(day, root=root)
            manifest = json.loads((root / prep["manifest"]).read_text(encoding="utf-8"))
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            try:
                hi.run(
                    db,
                    {
                        "scope": "org-1",
                        "account": "ig-estudio",
                        "platform": "instagram",
                        "verified_by": "op",
                        "source": "browser",
                        "since": "2026-12-11T03:00:00Z",
                        "through": now.isoformat(),
                        "complete": True,
                        "all_children_reviewed": True,
                        "video_coverage_verified": True,
                        "items": [
                            {
                                "post_id": "p_same_set",
                                "child_id": "c_1",
                                "permalink": "https://www.instagram.com/p/SameSet/",
                                "published": "2026-12-12T15:00:00Z",
                                "path": "other_pose.jpg",
                            }
                        ],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                res = vh.audit(db, "org-1", "ig-estudio", manifest, root, now=now)
                self.assertNotEqual(res["state"], "PUBLISHED_MATCHED")
                if res["state"] == "POSSIBLE_MATCH":
                    ev = res["evidence"][0]
                    vh.confirm(db, "org-1", "ig-estudio", res["session_id"], res["signature"], ev["post_id"], ev["child_id"], ev["image_id"], reject=True)
                    rerun = vh.audit(db, "org-1", "ig-estudio", manifest, root, now=now + timedelta(seconds=1))
                    self.assertEqual(rerun["state"], "NOT_FOUND_RELEVANT_SCAN")
            finally:
                db.close()

    def test_carousel_second_or_third_photo_blocks_entire_session_on_that_ig_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "11 12 2026" / "Sessao-5344" / "BAIXA" / "post"
            day.mkdir(parents=True)
            im1 = _textured_scene(101, center_variant=0)
            im2 = _textured_scene(102, center_variant=1)
            (day / "01.jpg").write_bytes(_jpeg_bytes(im1, 95, self.profile))
            (day / "02.jpg").write_bytes(_jpeg_bytes(im2, 95, self.profile))
            exp = root / "export"
            exp.mkdir()
            (exp / "child1.jpg").write_bytes(_jpeg_bytes(_textured_scene(199), 95, self.profile))
            # Exact 2nd carousel image uploaded cleanly without exif stripping changes
            (exp / "child2.jpg").write_bytes((day / "02.jpg").read_bytes())

            now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
            prep = imp.prepare(day, root=root)
            manifest = json.loads((root / prep["manifest"]).read_text(encoding="utf-8"))
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            try:
                base_meta = {
                    "scope": "org-1",
                    "platform": "instagram",
                    "verified_by": "op",
                    "source": "browser",
                    "since": "2026-12-11T03:00:00Z",
                    "through": now.isoformat(),
                    "complete": True,
                    "all_children_reviewed": True,
                    "video_coverage_verified": True,
                }
                hi.run(
                    db,
                    {
                        **base_meta,
                        "account": "ig-1",
                        "items": [
                            {"post_id": "car1", "child_id": "c1", "permalink": "https://www.instagram.com/p/Car1/", "published": "2026-12-12T10:00:00Z", "path": "child1.jpg"},
                            {"post_id": "car1", "child_id": "c2", "permalink": "https://www.instagram.com/p/Car1/", "published": "2026-12-12T10:00:00Z", "path": "child2.jpg"},
                        ],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                # ig-2 scanned clean with only unrelated image -> must allow ig-2 while blocking ig-1
                hi.run(
                    db,
                    {
                        **base_meta,
                        "account": "ig-2",
                        "items": [
                            {"post_id": "other", "child_id": "c1", "permalink": "https://www.instagram.com/p/Other/", "published": "2026-12-12T11:00:00Z", "path": "child1.jpg"}
                        ],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                r1 = vh.audit(db, "org-1", "ig-1", manifest, root, now=now)
                r2 = vh.audit(db, "org-1", "ig-2", manifest, root, now=now)
                self.assertEqual(r1["state"], "PUBLISHED_MATCHED")
                self.assertEqual(r1["evidence"][0]["image_id"], "F02")
                self.assertEqual(r2["state"], "NOT_FOUND_RELEVANT_SCAN")
            finally:
                db.close()

    def test_pinned_old_post_and_unrelated_old_reel_do_not_block_recent_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "11 12 2026" / "Sessao-5359" / "BAIXA" / "post"
            day.mkdir(parents=True)
            (day / "01.jpg").write_bytes(_jpeg_bytes(_textured_scene(201), 95, self.profile))
            exp = root / "export"
            exp.mkdir()
            (exp / "pinned.jpg").write_bytes(_jpeg_bytes(_textured_scene(299), 95, self.profile))
            (exp / "recent.jpg").write_bytes(_jpeg_bytes(_textured_scene(300), 95, self.profile))

            now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
            prep = imp.prepare(day, root=root)
            manifest = json.loads((root / prep["manifest"]).read_text(encoding="utf-8"))
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            try:
                hi.run(
                    db,
                    {
                        "scope": "org-1",
                        "account": "ig-1",
                        "platform": "instagram",
                        "verified_by": "op",
                        "source": "browser",
                        "since": "2026-12-11T03:00:00Z",
                        "through": now.isoformat(),
                        "complete": True,
                        "all_children_reviewed": True,
                        "video_coverage_verified": True,
                        "items": [
                            {"post_id": "pin1", "child_id": "c1", "pinned": True, "permalink": "https://www.instagram.com/p/PinOld/", "published": "2025-12-01T12:00:00Z", "path": "pinned.jpg"},
                            {"post_id": "rec1", "child_id": "c1", "pinned": False, "permalink": "https://www.instagram.com/p/Rec/", "published": "2026-12-12T12:00:00Z", "path": "recent.jpg"},
                        ],
                        "video_reviews": [
                            {"post_id": "reel_nov", "permalink": "https://www.instagram.com/reel/OldNov/", "published": "2026-11-20T15:00:00Z", "status": "UNREVIEWED", "frames_reviewed": 0}
                        ],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                res = vh.audit(db, "org-1", "ig-1", manifest, root, now=now)
                self.assertEqual(res["state"], "NOT_FOUND_RELEVANT_SCAN")

                # Unreviewed Reel *within* session window must block negative clearance cleanly.
                vh.put_history(
                    db,
                    "org-1",
                    "ig-1",
                    [],
                    "2026-12-11T03:00:00Z",
                    now.isoformat(),
                    now.isoformat(),
                    True,
                    video_reviews=[
                        {"post_id": "reel_dec12", "permalink": "https://www.instagram.com/reel/Dec12/", "published": "2026-12-12T18:00:00Z", "status": "UNREVIEWED", "frames_reviewed": 0}
                    ],
                )
                blocked = vh.audit(db, "org-1", "ig-1", manifest, root, now=now + timedelta(seconds=1))
                self.assertEqual(blocked["state"], "NOT_FOUND_PARTIAL_SCAN")
            finally:
                db.close()

    def test_interrupted_checkpoint_resumes_and_generates_html_csv_json_without_meta_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "11 12 2026" / "Client Name - 5392" / "BAIXA" / "post"
            day.mkdir(parents=True)
            (day / "01.jpg").write_bytes(_jpeg_bytes(_textured_scene(333), 95, self.profile))
            exp = root / "export"
            exp.mkdir()
            (exp / "a.jpg").write_bytes(_jpeg_bytes(_textured_scene(334), 95, self.profile))
            (exp / "b.jpg").write_bytes(_jpeg_bytes(_textured_scene(335), 95, self.profile))

            now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            try:
                # Part 1: interrupted scan preserves partial data and prevents NOT_FOUND_RELEVANT_SCAN.
                r_int = hi.run(
                    db,
                    {
                        "scope": "org-1",
                        "account": "ig-1",
                        "platform": "instagram",
                        "verified_by": "op",
                        "source": "browser",
                        "since": "2026-12-11T03:00:00Z",
                        "through": "2026-12-14T13:00:00Z",
                        "complete": False,
                        "all_children_reviewed": False,
                        "video_coverage_verified": True,
                        "checkpoint_state": "INTERRUPTED",
                        "gaps": ["carousel_cut_at_page_2"],
                        "items": [{"post_id": "p1", "child_id": "c1", "permalink": "https://www.instagram.com/p/One/", "published": "2026-12-12T12:00:00Z", "path": "a.jpg"}],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                self.assertEqual(r_int["checkpoint_state"], "INTERRUPTED")
                self.assertFalse(r_int["complete"])

                integrations = [{"id": "ig-1", "name": "Estudio", "display": "estudioevydenciaa", "platform": "instagram", "disabled": False}]
                with patch.dict(os.environ, {}, clear=True):
                    report_int = am.run(root / "DEZEMBRO", integrations, "org-1", root=root, now=now)
                self.assertEqual(report_int["sessions"][0]["states"][0]["status"], "NOT_FOUND_PARTIAL_SCAN")

                # Part 2: resume seamlessly without losing p1 -> becomes COMPLETE / NOT_FOUND_RELEVANT_SCAN.
                r_res = hi.run(
                    db,
                    {
                        "scope": "org-1",
                        "account": "ig-1",
                        "platform": "instagram",
                        "verified_by": "op",
                        "source": "browser",
                        "since": "2026-12-11T03:00:00Z",
                        "through": now.isoformat(),
                        "complete": True,
                        "all_children_reviewed": True,
                        "video_coverage_verified": True,
                        "checkpoint_state": "COMPLETE",
                        "items": [{"post_id": "p2", "child_id": "c1", "permalink": "https://www.instagram.com/p/Two/", "published": "2026-12-14T14:00:00Z", "path": "b.jpg"}],
                    },
                    exp,
                    root=root,
                    now=now,
                )
                self.assertTrue(r_res["complete"])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM history_images WHERE scope='org-1' AND account='ig-1'").fetchone()[0], 2)
            finally:
                db.close()

            with patch.dict(os.environ, {}, clear=True):
                report_ok = am.run(root / "DEZEMBRO", integrations, "org-1", root=root, now=now)
            self.assertEqual(report_ok["sessions"][0]["states"][0]["status"], "NOT_FOUND_RELEVANT_SCAN")
            html_path = root / "workspace/reports/monthly-audit.html"
            csv_path = root / "workspace/reports/monthly-audit.csv"
            am.write_html(report_ok, html_path)
            am.write_matrix(report_ok, csv_path)
            html_body = html_path.read_text(encoding="utf-8")
            self.assertIn("NOT_FOUND_RELEVANT_SCAN", html_body)
            self.assertIn("thumbs/", html_body)
            self.assertNotIn("Client Name", html_body)

    def test_account_isolation_and_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = vh.connect(Path(tmp) / "v.sqlite")
            now = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO audit_results VALUES(?,?,?,?,?,?,?)", ("s", "ig1", "session", "hash", "PUBLISHED_MATCHED", now, "[]"))
            db.commit()
            self.assertEqual(vh.state(db, "s", "ig1", "session", "new"), "PUBLISHED_MATCHED")
            self.assertEqual(vh.state(db, "s", "ig2", "session", "hash"), "AUDIT_INCOMPLETE")
            db.close()

    def test_history_partial_export_not_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "export"
            folder.mkdir()
            Image.new("RGB", (50, 50), "red").save(folder / "one.jpg")
            db = vh.connect(root / "v.sqlite")
            manifest = {
                "scope": "s",
                "account": "a",
                "verified_by": "operator",
                "source": "test",
                "platform": "tiktok",
                "since": "2026-10-01T03:00:00Z",
                "through": datetime.now(timezone.utc).isoformat(),
                "complete": True,
                "all_children_reviewed": True,
                "video_coverage_verified": False,
                "items": [{"post_id": "p", "child_id": "c", "published": "2026-12-01T10:00:00Z", "permalink": "https://www.tiktok.com/@test/video/1", "path": "one.jpg"}],
            }
            self.assertFalse(hi.run(db, manifest, folder, root)["complete"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history_images").fetchone()[0], 1)
            db.close()

    def test_5092_draft_plan_status_and_duplicate_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "DEZEMBRO" / "12 12 2026" / "Cliente Teste - 5092" / "BAIXA" / "post"
            day.mkdir(parents=True)
            (day / "X1.jpg").write_bytes(_jpeg_bytes(_textured_scene(5092), 95, self.profile))
            prep = imp.prepare(day, root=root)
            manifest = json.loads((root / prep["manifest"]).read_text(encoding="utf-8"))
            sig = vh.session_signature(manifest)
            draft_path = root / "workspace/plans" / f"lote-{manifest['session_id']}-deadbeef00000001.json"
            draft_path.parent.mkdir(parents=True, exist_ok=True)
            draft_path.write_text(
                json.dumps(
                    {
                        "session_id": manifest["session_id"],
                        "session_signature": sig,
                        "workspace_scope": "org-1",
                        "approved_by": "",
                        "approved_at": "",
                        "approval_digest": "",
                        "items": [{"integration_id": "ig-1", "platform": "instagram"}],
                    }
                ),
                encoding="utf-8",
            )
            integrations = [{"id": "ig-1", "name": "Estudio", "display": "estudioevydenciaa", "platform": "instagram", "disabled": False}]
            report = am.run(root / "DEZEMBRO", integrations, "org-1", root=root)
            self.assertEqual(report["sessions"][0]["states"][0]["status"], "DRAFT_PLAN")

            # Blocking reserve against PUBLISHED_MATCHED / AUDIT_INCOMPLETE / POSSIBLE_MATCH
            db = vh.connect(root / "workspace/state/visual-index.sqlite3")
            db.execute("INSERT OR REPLACE INTO audit_results VALUES(?,?,?,?,?,?,?)", ("org-1", "ig-1", manifest["session_id"], sig, "POSSIBLE_MATCH", datetime.now(timezone.utc).isoformat(), "[]"))
            db.commit()
            db.close()
            qdb = pq.connect(root / "workspace/state/queue.sqlite3")
            plan = {
                "workspace_scope": "org-1",
                "session_id": manifest["session_id"],
                "session_signature": sig,
                "items": [
                    {
                        "integration_id": "ig-1",
                        "platform": "instagram",
                        "format": "photo",
                        "caption": "Natal",
                        "scheduled_at": "2030-12-20T18:00:00-03:00",
                        "require_visual_audit": True,
                        "settings": {"post_type": "post", "made_with_ai": False},
                        "media": [{"path": manifest["items"][0]["path"], "sha256": manifest["items"][0]["sha256"], "source_sha256": manifest["items"][0]["source_sha256"], "consent_confirmed": True}],
                    }
                ],
            }
            plan["approval_digest"] = pq.fingerprint(plan)
            with patch.object(pq.post, "validate"), patch.object(vh.post, "WORK", root / "workspace"):
                with self.assertRaisesRegex(ValueError, "POSSIBLE_MATCH"):
                    pq.reserve(qdb, plan, 0)
            qdb.close()


if __name__ == "__main__":
    unittest.main()

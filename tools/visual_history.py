"""Local visual evidence, temporal audit states and incremental per-account checkpoints."""
import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import post
import visual_match as vm

MAX_AGE = timedelta(hours=6)
START = datetime(2026, 10, 1, 3, tzinfo=timezone.utc)
BRT = ZoneInfo("America/Sao_Paulo")
PHOTO = vm.PHOTO
COS = vm.COS
STATES = (
    "PUBLISHED_MATCHED",
    "SCHEDULED",
    "DRAFT_PLAN",
    "NOT_FOUND_RELEVANT_SCAN",
    "NOT_FOUND_PARTIAL_SCAN",
    "POSSIBLE_MATCH",
    "AUDIT_INCOMPLETE",
    "ERROR",
)

fingerprint = vm.fingerprint
compare = vm.compare
compare_detail = vm.compare_detail


def session_signature(manifest):
    """Return canonical content signature across source media hashes in a manifest."""
    return hashlib.sha256(post.canonical(sorted({m["source_sha256"] for m in manifest["items"]})).encode()).hexdigest()


def effective_temporal_bounds(manifest):
    """Determine relevant search lower bound from real session date, widening on anomalies."""
    raw_date = manifest.get("session_date")
    if not raw_date:
        return START, "widened_unknown_date"
    try:
        parsed = date.fromisoformat(raw_date)
    except ValueError:
        return START, "widened_invalid_date"
    base = datetime.combine(parsed, time.min, BRT).astimezone(timezone.utc)
    if manifest.get("temporal_anomaly"):
        earliest_raw = manifest.get("mtime_earliest_utc")
        widened = base - timedelta(days=14)
        if earliest_raw:
            try:
                widened = min(widened, post.aware(earliest_raw) - timedelta(days=2))
            except ValueError:
                pass
        return max(START, widened), "widened_anomaly"
    return max(START, base), "session_date"


def connect(path=None):
    """Open or initialize visual-index.sqlite3 without dropping existing V6 tables."""
    path = Path(path or post.WORK / "state" / "visual-index.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS history_scans(
            scope TEXT, account TEXT, started TEXT, finished TEXT, since TEXT, complete INTEGER,
            PRIMARY KEY(scope, account)
        );
        CREATE TABLE IF NOT EXISTS profile_checkpoints(
            scope TEXT NOT NULL, account TEXT NOT NULL, platform TEXT,
            covered_since TEXT, covered_through TEXT, latest_post_id TEXT, latest_permalink TEXT,
            posts_checked INTEGER NOT NULL DEFAULT 0,
            videos_checked INTEGER NOT NULL DEFAULT 0,
            carousels_checked INTEGER NOT NULL DEFAULT 0,
            formats_reviewed TEXT NOT NULL DEFAULT '[]',
            gaps TEXT NOT NULL DEFAULT '[]',
            last_reviewed_at TEXT,
            state TEXT NOT NULL DEFAULT 'PARTIAL',
            PRIMARY KEY(scope, account)
        );
        CREATE TABLE IF NOT EXISTS history_posts(
            scope TEXT NOT NULL, account TEXT NOT NULL, post_id TEXT NOT NULL,
            permalink TEXT NOT NULL, published TEXT NOT NULL,
            format TEXT NOT NULL DEFAULT 'photo', pinned INTEGER NOT NULL DEFAULT 0,
            children_total INTEGER NOT NULL DEFAULT 1, children_checked INTEGER NOT NULL DEFAULT 0,
            source TEXT, reviewed_at TEXT,
            PRIMARY KEY(scope, account, post_id)
        );
        CREATE TABLE IF NOT EXISTS history_images(
            scope TEXT, account TEXT, post_id TEXT, child_id TEXT, permalink TEXT,
            published TEXT, fp TEXT, preview TEXT,
            PRIMARY KEY(scope, account, post_id, child_id)
        );
        CREATE TABLE IF NOT EXISTS video_reviews(
            scope TEXT NOT NULL, account TEXT NOT NULL, post_id TEXT NOT NULL,
            permalink TEXT NOT NULL, published TEXT NOT NULL, duration REAL,
            frames_reviewed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL, session_id TEXT, notes TEXT, reviewed_at TEXT NOT NULL,
            PRIMARY KEY(scope, account, post_id)
        );
        CREATE TABLE IF NOT EXISTS rejected_candidates(
            scope TEXT, account TEXT, session_id TEXT, signature TEXT,
            post_id TEXT, child_id TEXT, image_id TEXT,
            PRIMARY KEY(scope, account, session_id, signature, post_id, child_id, image_id)
        );
        CREATE TABLE IF NOT EXISTS audit_results(
            scope TEXT, account TEXT, session_id TEXT, signature TEXT,
            state TEXT, checked TEXT, evidence TEXT,
            PRIMARY KEY(scope, account, session_id, signature)
        );
        CREATE TABLE IF NOT EXISTS local_fingerprint_cache(
            sha256 TEXT PRIMARY KEY, fp TEXT NOT NULL, updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS geometric_cache(
            local_sha256 TEXT NOT NULL, remote_sha256 TEXT NOT NULL, result TEXT NOT NULL,
            PRIMARY KEY(local_sha256, remote_sha256)
        );
        """
    )
    return db


def _merge_checkpoint_interval(prev_row, since, finished, complete, checkpoint_state, gaps):
    since_dt = post.aware(since)
    fin_dt = post.aware(finished)
    if fin_dt < since_dt:
        raise ValueError("checkpoint covered_through precedes covered_since")
    new_gaps = [str(g) for g in (gaps or []) if g]
    desired_state = checkpoint_state or ("COMPLETE" if complete and not new_gaps else "PARTIAL")
    if prev_row is None:
        return since_dt.isoformat(), fin_dt.isoformat(), new_gaps, desired_state
    prev_since_raw, prev_through_raw, prev_gaps_raw, prev_state = prev_row
    prev_since = post.aware(prev_since_raw) if prev_since_raw else None
    prev_through = post.aware(prev_through_raw) if prev_through_raw else None
    merged_gaps = list(dict.fromkeys((json.loads(prev_gaps_raw) if prev_gaps_raw else []) + new_gaps))
    # Merge contiguous/overlapping coverage cleanly; record explicit gap if disjoint.
    if prev_since and prev_through and desired_state == "COMPLETE":
        if since_dt <= prev_through + timedelta(minutes=5) and fin_dt >= prev_since - timedelta(minutes=5):
            cov_since = min(since_dt, prev_since).isoformat()
            cov_through = max(fin_dt, prev_through).isoformat()
            return cov_since, cov_through, new_gaps, "COMPLETE" if not new_gaps else "PARTIAL"
        if since_dt > prev_through + timedelta(minutes=5):
            merged_gaps.append(f"unscanned_gap:{prev_through.isoformat()}..{since_dt.isoformat()}")
            return since_dt.isoformat(), fin_dt.isoformat(), merged_gaps, "PARTIAL"
    cov_since = min(since_dt, prev_since).isoformat() if prev_since else since_dt.isoformat()
    cov_through = max(fin_dt, prev_through).isoformat() if prev_through else fin_dt.isoformat()
    return cov_since, cov_through, merged_gaps if desired_state != "COMPLETE" else new_gaps, desired_state


def _synthesize_posts(rows, existing_posts, finished):
    by_post = {}
    for item in existing_posts or []:
        pid = str(item["post_id"])
        by_post[pid] = {
            "post_id": pid,
            "permalink": item["permalink"],
            "published": item["published"],
            "format": item.get("format", "photo"),
            "pinned": bool(item.get("pinned", False)),
            "children_total": int(item.get("children_total", 1)),
            "children_checked": int(item.get("children_checked", 1)),
            "source": item.get("source"),
            "reviewed_at": item.get("reviewed_at", finished),
        }
    grouped = {}
    for row in rows:
        pid = str(row["post_id"])
        grouped.setdefault(pid, []).append(row)
    for pid, children in grouped.items():
        if pid not in by_post:
            fmt = "carousel" if len(children) > 1 else "photo"
            by_post[pid] = {
                "post_id": pid,
                "permalink": children[0]["permalink"],
                "published": children[0]["published"],
                "format": fmt,
                "pinned": bool(children[0].get("pinned", False)),
                "children_total": len(children),
                "children_checked": len(children),
                "source": "history_import",
                "reviewed_at": finished,
            }
        elif by_post[pid]["children_checked"] < len(children):
            by_post[pid]["children_checked"] = len(children)
    return list(by_post.values())


def put_history(
    db,
    scope,
    account,
    rows,
    since,
    started,
    finished,
    complete,
    *,
    platform=None,
    posts=None,
    video_reviews=None,
    gaps=None,
    checkpoint_state=None,
    formats_reviewed=None,
    replace_all=False,
):
    """Persist verified visual history incrementally with profile checkpoints and videos."""
    post_records = _synthesize_posts(rows, posts, finished)
    with db:
        if replace_all and complete:
            db.execute("DELETE FROM history_images WHERE scope=? AND account=?", (scope, account))
            db.execute("DELETE FROM history_posts WHERE scope=? AND account=?", (scope, account))
        for r in rows:
            db.execute(
                "INSERT OR REPLACE INTO history_images VALUES(?,?,?,?,?,?,?,?)",
                (scope, account, str(r["post_id"]), str(r["child_id"]), r["permalink"], r["published"], json.dumps(r["fp"]), r["preview"]),
            )
        for p in post_records:
            db.execute(
                "INSERT OR REPLACE INTO history_posts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    account,
                    p["post_id"],
                    p["permalink"],
                    p["published"],
                    p["format"],
                    int(bool(p["pinned"])),
                    p["children_total"],
                    p["children_checked"],
                    p.get("source"),
                    p.get("reviewed_at") or finished,
                ),
            )
        for v in video_reviews or []:
            db.execute(
                "INSERT OR REPLACE INTO video_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    account,
                    str(v["post_id"]),
                    v["permalink"],
                    v["published"],
                    v.get("duration"),
                    int(v.get("frames_reviewed", 0)),
                    v["status"],
                    v.get("session_id"),
                    v.get("notes"),
                    v.get("reviewed_at") or finished,
                ),
            )
        db.execute(
            "INSERT OR REPLACE INTO history_scans VALUES(?,?,?,?,?,?)",
            (scope, account, started, finished, since, int(bool(complete))),
        )
        prev = db.execute(
            "SELECT covered_since, covered_through, gaps, state FROM profile_checkpoints WHERE scope=? AND account=?",
            (scope, account),
        ).fetchone()
        cov_since, cov_through, merged_gaps, cp_state = _merge_checkpoint_interval(
            prev, since, finished, complete, checkpoint_state, gaps
        )
        # Compute latest non-pinned post observed to anchor incremental tracking cleanly.
        latest_row = db.execute(
            "SELECT post_id, permalink, published FROM history_posts WHERE scope=? AND account=? AND pinned=0 ORDER BY published DESC LIMIT 1",
            (scope, account),
        ).fetchone()
        if not latest_row:
            latest_row = db.execute(
                "SELECT post_id, permalink, published FROM history_posts WHERE scope=? AND account=? ORDER BY published DESC LIMIT 1",
                (scope, account),
            ).fetchone()
        posts_checked = db.execute(
            "SELECT COUNT(*) FROM history_posts WHERE scope=? AND account=?", (scope, account)
        ).fetchone()[0]
        videos_checked = db.execute(
            "SELECT COUNT(*) FROM video_reviews WHERE scope=? AND account=?", (scope, account)
        ).fetchone()[0]
        carousels_checked = db.execute(
            "SELECT COUNT(*) FROM history_posts WHERE scope=? AND account=? AND format='carousel'",
            (scope, account),
        ).fetchone()[0]
        old_formats = db.execute(
            "SELECT formats_reviewed, platform FROM profile_checkpoints WHERE scope=? AND account=?",
            (scope, account),
        ).fetchone()
        prior_fmts = json.loads(old_formats[0]) if old_formats and old_formats[0] else []
        inferred_fmts = list(formats_reviewed) if formats_reviewed is not None else (["photo", "carousel"] if complete else prior_fmts or ["photo"])
        merged_fmts = sorted(set(prior_fmts) | set(inferred_fmts))
        eff_platform = platform or (old_formats[1] if old_formats else None)
        db.execute(
            "INSERT OR REPLACE INTO profile_checkpoints VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                scope,
                account,
                eff_platform,
                cov_since,
                cov_through,
                latest_row[0] if latest_row else None,
                latest_row[1] if latest_row else None,
                posts_checked,
                videos_checked,
                carousels_checked,
                json.dumps(merged_fmts),
                json.dumps(merged_gaps),
                finished,
                cp_state,
            ),
        )


def _checkpoint_info(db, scope, account):
    row = db.execute(
        """SELECT covered_since, covered_through, formats_reviewed, gaps, last_reviewed_at, state, posts_checked, videos_checked
           FROM profile_checkpoints WHERE scope=? AND account=?""",
        (scope, account),
    ).fetchone()
    if row:
        return {
            "covered_since": row[0],
            "covered_through": row[1],
            "formats_reviewed": json.loads(row[2] or "[]"),
            "gaps": json.loads(row[3] or "[]"),
            "last_reviewed_at": row[4],
            "state": row[5],
            "posts_checked": row[6],
            "videos_checked": row[7],
        }
    legacy = db.execute(
        "SELECT finished, since, complete FROM history_scans WHERE scope=? AND account=?",
        (scope, account),
    ).fetchone()
    if not legacy:
        return None
    return {
        "covered_since": legacy[1],
        "covered_through": legacy[0],
        "formats_reviewed": ["photo", "carousel"] if legacy[2] else [],
        "gaps": [],
        "last_reviewed_at": legacy[0],
        "state": "COMPLETE" if legacy[2] else "PARTIAL",
        "posts_checked": 0,
        "videos_checked": 0,
    }


def state(db, scope, account, session_id, signature, now=None):
    """Return latest durable visual audit state for a (scope, account, session_id, signature)."""
    now = now or datetime.now(timezone.utc)
    old = db.execute(
        "SELECT state FROM audit_results WHERE scope=? AND account=? AND (session_id=? OR signature=?) AND state='PUBLISHED_MATCHED'",
        (scope, account, session_id, signature),
    ).fetchone()
    if old:
        return old[0]
    row = db.execute(
        "SELECT state, checked FROM audit_results WHERE scope=? AND account=? AND session_id=? AND signature=?",
        (scope, account, session_id, signature),
    ).fetchone()
    if not row:
        return "AUDIT_INCOMPLETE"
    st = row[0]
    if st == "POSSIBLE_MATCH":
        return "POSSIBLE_MATCH"
    if now - post.aware(row[1]) > MAX_AGE:
        return "AUDIT_INCOMPLETE"
    cp = _checkpoint_info(db, scope, account)
    if not cp or not cp["last_reviewed_at"]:
        return "AUDIT_INCOMPLETE"
    if post.aware(cp["last_reviewed_at"]) > post.aware(row[1]):
        return "AUDIT_INCOMPLETE"
    if st == "NOT_FOUND_RELEVANT_SCAN":
        if cp["state"] != "COMPLETE" or not cp["covered_through"] or now - post.aware(cp["covered_through"]) > MAX_AGE:
            return "AUDIT_INCOMPLETE"
    return st


def local_fingerprints(manifest, root, db=None):
    """Load or reuse cached visual fingerprints for exported session photos."""
    result = {}
    root = Path(root)
    exports_root = (root / "workspace" / "exports").resolve()
    for m in manifest["items"]:
        file = (root / m["path"]).resolve()
        if file.suffix.lower() not in PHOTO:
            continue
        if not file.is_relative_to(exports_root):
            raise ValueError("media outside exports")
        raw = file.read_bytes()
        if db is not None:
            fp, _ = vm.cached_fingerprint(db, raw)
        else:
            fp, _ = vm.fingerprint(raw)
        if fp["sha256"] != m["sha256"]:
            raise ValueError("media changed")
        result[m["image_id"]] = fp
    return result


def _geometric_pair_cached(db, local_sha, remote_sha, local_path, remote_path, feature_cache):
    row = db.execute(
        "SELECT result FROM geometric_cache WHERE local_sha256=? AND remote_sha256=?",
        (local_sha, remote_sha),
    ).fetchone()
    if row:
        return json.loads(row[0])
    feat_a = feature_cache.get(local_sha) if feature_cache is not None else None
    if feat_a is None:
        feat_a = vm.extract_features(local_path, max_dim=640)
        if feature_cache is not None:
            feature_cache[local_sha] = feat_a
    feat_b = feature_cache.get(remote_sha) if feature_cache is not None else None
    if feat_b is None:
        feat_b = vm.extract_features(remote_path, max_dim=640)
        if feature_cache is not None:
            feature_cache[remote_sha] = feat_b
    res = vm.geometric_match(feat_a, feat_b, max_dim=640)
    with db:
        db.execute("INSERT OR REPLACE INTO geometric_cache VALUES(?,?,?)", (local_sha, remote_sha, json.dumps(res)))
    return res


def _negative_status(db, scope, account, manifest, cp, now):
    since_dt, since_reason = effective_temporal_bounds(manifest)
    if manifest.get("warnings"):
        return "AUDIT_INCOMPLETE", {"reason": "manifest_warnings", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if not cp or not cp["covered_since"] or not cp["covered_through"] or not cp["last_reviewed_at"]:
        return "AUDIT_INCOMPLETE", {"reason": "no_profile_checkpoint", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    cov_since = post.aware(cp["covered_since"])
    cov_through = post.aware(cp["covered_through"])
    reviewed_at = post.aware(cp["last_reviewed_at"])
    # Disjoint older history (e.g., ended before session started) cannot prove absence.
    if cov_through < since_dt:
        return "AUDIT_INCOMPLETE", {"reason": "checkpoint_predates_session", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if now - cov_through > MAX_AGE or now - reviewed_at > MAX_AGE:
        return "AUDIT_INCOMPLETE", {"reason": "checkpoint_stale", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    has_video_items = any(m.get("media_type") == "video" for m in manifest["items"])
    has_photo_items = any(m.get("media_type", "photo") == "photo" for m in manifest["items"])
    fmts = set(cp.get("formats_reviewed") or [])
    if has_photo_items and not (fmts & {"photo", "carousel"}):
        return "NOT_FOUND_PARTIAL_SCAN", {"reason": "photo_formats_not_reviewed", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if has_video_items and not (fmts & {"video", "reel"}):
        return "NOT_FOUND_PARTIAL_SCAN", {"reason": "video_format_not_reviewed", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    # Check child completeness for posts observed inside [since_dt, cov_through].
    for pub_raw, ch_tot, ch_chk in db.execute(
        "SELECT published, children_total, children_checked FROM history_posts WHERE scope=? AND account=?",
        (scope, account),
    ):
        if post.aware(pub_raw) >= since_dt and ch_chk < ch_tot:
            return "NOT_FOUND_PARTIAL_SCAN", {"reason": "incomplete_carousel_children", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    # Check individual videos/Reels within the relevant temporal window ONLY (ignore older unrelated Reels).
    for pub_raw, v_status in db.execute(
        "SELECT published, status FROM video_reviews WHERE scope=? AND account=?",
        (scope, account),
    ):
        if post.aware(pub_raw) >= since_dt and v_status in ("UNREVIEWED", "INACCESSIBLE"):
            return "NOT_FOUND_PARTIAL_SCAN", {"reason": "unreviewed_video_in_window", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    if cp["state"] != "COMPLETE":
        return "NOT_FOUND_PARTIAL_SCAN", {"reason": f"checkpoint_{cp['state'].lower()}", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if cp["gaps"]:
        return "NOT_FOUND_PARTIAL_SCAN", {"reason": "checkpoint_has_gaps", "gaps": cp["gaps"], "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if cov_since > since_dt:
        return "NOT_FOUND_PARTIAL_SCAN", {"reason": "window_start_not_covered", "covered_since": cp["covered_since"], "relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    return "NOT_FOUND_RELEVANT_SCAN", {"reason": "relevant_window_verified", "relevant_since": since_dt.isoformat(), "window_mode": since_reason}


def audit(db, scope, account, manifest, root, now=None, local=None, feature_cache=None):
    """Compare local session media against profile visual history and compute V6.1 state."""
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    sid = manifest["session_id"]
    sig = session_signature(manifest)
    since_dt, since_reason = effective_temporal_bounds(manifest)
    if state(db, scope, account, sid, sig, now) == "PUBLISHED_MATCHED":
        row = db.execute(
            "SELECT evidence FROM audit_results WHERE scope=? AND account=? AND (session_id=? OR signature=?) AND state='PUBLISHED_MATCHED'",
            (scope, account, sid, sig),
        ).fetchone()
        return {"session_id": sid, "signature": sig, "account": account, "state": "PUBLISHED_MATCHED", "evidence": json.loads(row[0]) if row else [], "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    vid_match = db.execute(
        "SELECT post_id, permalink, published, frames_reviewed, notes FROM video_reviews WHERE scope=? AND account=? AND session_id=? AND status='PUBLISHED_MATCHED'",
        (scope, account, sid),
    ).fetchone()
    if vid_match:
        evidence = [{"image_id": "VIDEO", "post_id": vid_match[0], "child_id": "video", "permalink": vid_match[1], "published": vid_match[2], "frames_reviewed": vid_match[3], "notes": vid_match[4], "method": "VIDEO_REVIEW_CONFIRMED"}]
        with db:
            db.execute("INSERT OR REPLACE INTO audit_results VALUES(?,?,?,?,?,?,?)", (scope, account, sid, sig, "PUBLISHED_MATCHED", now.isoformat(), json.dumps(evidence)))
        return {"session_id": sid, "signature": sig, "account": account, "state": "PUBLISHED_MATCHED", "evidence": evidence, "relevant_since": since_dt.isoformat(), "window_mode": since_reason}

    rows = db.execute(
        "SELECT post_id, child_id, permalink, published, fp, preview FROM history_images WHERE scope=? AND account=?",
        (scope, account),
    ).fetchall()
    remote = [(pid, cid, link, pub, json.loads(fp), preview) for pid, cid, link, pub, fp, preview in rows]
    rejected = {
        tuple(x)
        for x in db.execute(
            "SELECT post_id, child_id, image_id FROM rejected_candidates WHERE scope=? AND account=? AND session_id=? AND signature=?",
            (scope, account, sid, sig),
        )
    }
    local = local_fingerprints(manifest, root, db=db) if local is None else local
    feature_cache = feature_cache if feature_cache is not None else {}
    candidates = []
    exact = None
    incomplete = bool(manifest.get("warnings"))

    for m in manifest["items"]:
        if m.get("media_type") == "video":
            continue
        fp = local.get(m["image_id"])
        if fp is None:
            incomplete = True
            continue
        local_path = (root / m["path"]).resolve()
        for pid, cid, link, pub, other, preview in remote:
            fast = vm.compare_detail(fp, other)
            if fast["match"] == "EXACT":
                exact = {"image_id": m["image_id"], "local_path": m["path"], "post_id": pid, "child_id": cid, "permalink": link, "published": pub, "preview": preview, "method": "EXACT_HASH", "metrics": fast["metrics"]}
                break
            if (pid, cid, m["image_id"]) in rejected:
                continue
            geom = None
            remote_sha = other.get("sha256")
            if preview and remote_sha and local_path.is_file():
                remote_path = (root / preview).resolve()
                if remote_path.is_file():
                    geom = _geometric_pair_cached(db, fp["sha256"], remote_sha, local_path, remote_path, feature_cache)
            if fast["match"] == "POSSIBLE" or (geom and geom.get("matched")):
                method = fast["method"] or f"GEOMETRIC_{geom['detector']}"
                if fast["method"] and geom and geom.get("matched"):
                    method = f"PERCEPTUAL+{geom['detector']}"
                metrics = dict(fast["metrics"])
                if geom:
                    metrics["geometric"] = geom
                candidates.append({"image_id": m["image_id"], "local_path": m["path"], "post_id": pid, "child_id": cid, "permalink": link, "published": pub, "preview": preview, "method": method, "metrics": metrics})
        if exact:
            break

    # Include unconfirmed POSSIBLE_MATCH video reviews in relevant window.
    if not exact:
        for pid, link, pub, v_sess, notes in db.execute(
            "SELECT post_id, permalink, published, session_id, notes FROM video_reviews WHERE scope=? AND account=? AND status='POSSIBLE_MATCH'",
            (scope, account),
        ):
            if post.aware(pub) >= since_dt and (not v_sess or v_sess == sid) and (pid, "video", "VIDEO") not in rejected:
                candidates.append({"image_id": "VIDEO", "local_path": "", "post_id": pid, "child_id": "video", "permalink": link, "published": pub, "preview": "", "method": "VIDEO_POSSIBLE", "notes": notes})

    cp = _checkpoint_info(db, scope, account)
    meta = {"relevant_since": since_dt.isoformat(), "window_mode": since_reason}
    if exact:
        status = "PUBLISHED_MATCHED"
        evidence = [exact]
    elif candidates:
        candidates.sort(
            key=lambda x: (
                float((x.get("metrics") or {}).get("geometric", {}).get("warp_ncc") or 0.0),
                int((x.get("metrics") or {}).get("geometric", {}).get("inliers") or 0),
                -int((x.get("metrics") or {}).get("phash_dist", 64)),
            ),
            reverse=True,
        )
        status = "POSSIBLE_MATCH"
        evidence = candidates[:100]
    elif incomplete:
        status = "AUDIT_INCOMPLETE"
        evidence = []
        meta["reason"] = "manifest_warnings"
    else:
        status, neg_meta = _negative_status(db, scope, account, manifest, cp, now)
        evidence = []
        meta.update(neg_meta)

    with db:
        db.execute(
            "INSERT OR REPLACE INTO audit_results VALUES(?,?,?,?,?,?,?)",
            (scope, account, sid, sig, status, now.isoformat(), json.dumps(evidence)),
        )
    return {"session_id": sid, "signature": sig, "account": account, "state": status, "evidence": evidence, **meta}


def confirm(db, scope, account, sid, signature, post_id, child_id, image_id, reject=False):
    """Confirm or reject a visually reviewed POSSIBLE_MATCH candidate for one account."""
    row = db.execute(
        "SELECT state, evidence FROM audit_results WHERE scope=? AND account=? AND session_id=? AND signature=?",
        (scope, account, sid, signature),
    ).fetchone()
    if not row or row[0] != "POSSIBLE_MATCH":
        raise ValueError("no candidate to confirm")
    match = next((x for x in json.loads(row[1]) if (x["post_id"], x["child_id"], x["image_id"]) == (post_id, child_id, image_id)), None)
    if not match:
        raise ValueError("candidate not found")
    if reject:
        with db:
            db.execute("INSERT OR IGNORE INTO rejected_candidates VALUES(?,?,?,?,?,?,?)", (scope, account, sid, signature, post_id, child_id, image_id))
        return
    match["method"] = "VISUAL_REVIEW_CONFIRMED"
    with db:
        db.execute(
            "UPDATE audit_results SET state='PUBLISHED_MATCHED', checked=?, evidence=? WHERE scope=? AND account=? AND session_id=? AND signature=?",
            (datetime.now(timezone.utc).isoformat(), json.dumps([match]), scope, account, sid, signature),
        )


def guard(scope, item, required=False):
    """Block duplicate reservations and unvalidated destinations before remote publishing."""
    sid, sig = item.get("session_id"), item.get("session_signature")
    path = post.WORK / "state" / "visual-index.sqlite3"
    if not path.exists():
        if required:
            raise ValueError("visual history audit required")
        return
    if not sid or not sig:
        if required:
            raise ValueError("session identity required for history audit")
        return
    with closing(connect(path)) as db:
        status = state(db, scope, item["integration_id"], sid, sig)
    if status in ("PUBLISHED_MATCHED", "POSSIBLE_MATCH", "ERROR") or (required and status != "NOT_FOUND_RELEVANT_SCAN"):
        raise ValueError("visual history blocks this destination: " + status)


def build_profiles_registry(accounts, integrations, scope, db=None, output_path=None, overrides=None):
    """Build or refresh private profiles-registry.json without requiring Meta numeric IDs."""
    int_list = integrations.get("output") if isinstance(integrations, dict) else integrations
    alias_by_id = {iid: alias for alias, iid in accounts.items()}
    rows = []
    overrides = overrides or {}
    for entry in int_list:
        if entry.get("disabled") is True:
            continue
        iid = entry["id"]
        platform = entry["platform"]
        username = (entry.get("display") or "").strip().lstrip("@")
        if platform == "instagram" and username:
            profile_url = f"https://www.instagram.com/{username}/"
            default_method = "browser_native+meta_business_suite+ihateposting"
        elif platform == "facebook":
            profile_url = f"https://www.facebook.com/{username}" if username else "https://business.facebook.com/latest/"
            default_method = "meta_business_suite+browser_native+ihateposting"
        elif platform == "pinterest" and username:
            profile_url = f"https://www.pinterest.com/{username}/"
            default_method = "browser_native+ihateposting"
        else:
            profile_url = "https://www.tiktok.com/"
            default_method = "browser_native+ihateposting"
        cp = _checkpoint_info(db, scope, iid) if db is not None else None
        extra = overrides.get(iid, {})
        rows.append(
            {
                "integration_id": iid,
                "profile_alias": alias_by_id.get(iid, ""),
                "platform": platform,
                "username": username,
                "profile_url": extra.get("profile_url", profile_url),
                "name": entry.get("name", ""),
                "audit_method": extra.get("audit_method", default_method),
                "last_reviewed_at": cp["last_reviewed_at"] if cp else extra.get("last_reviewed_at"),
                "access_state": cp["state"] if cp else extra.get("access_state", "NOT_REVIEWED"),
            }
        )
    if output_path is not None:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"scope": scope, "profiles": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("confirm")
    c.add_argument("--scope", required=True)
    c.add_argument("--account", required=True)
    c.add_argument("--session", required=True)
    c.add_argument("--signature", required=True)
    c.add_argument("--post", required=True)
    c.add_argument("--child", required=True)
    c.add_argument("--image", required=True)
    c.add_argument("--reject", action="store_true", help="record a visually reviewed false match")
    r = sub.add_parser("registry")
    r.add_argument("--scope", required=True)
    r.add_argument("--accounts", default="workspace/state/accounts.json")
    r.add_argument("--integrations", default="workspace/state/integrations.json")
    r.add_argument("--output", default="workspace/state/profiles-registry.json")
    args = p.parse_args()
    if args.cmd == "registry":
        out = Path(args.output).resolve()
        if not out.is_relative_to((post.WORK / "state").resolve()):
            raise ValueError("registry output must stay in workspace/state")
        accounts = json.loads(Path(args.accounts).read_text(encoding="utf-8-sig"))
        integrations = json.loads(Path(args.integrations).read_text(encoding="utf-8-sig"))
        with closing(connect()) as db:
            rows = build_profiles_registry(accounts, integrations, args.scope, db=db, output_path=out)
        print(json.dumps({"profiles": len(rows), "output": str(out.relative_to(post.ROOT))}, ensure_ascii=False))
        return 0
    with closing(connect()) as db:
        confirm(db, args.scope, args.account, args.session, args.signature, args.post, args.child, args.image, args.reject)
    print("CANDIDATE REJECTED; rerun audit" if args.reject else "MATCH CONFIRMED for this account only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

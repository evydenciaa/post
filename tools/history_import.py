"""Index an authorized browser review or native platform export into visual-index.sqlite3.
Never fetches unapproved remote endpoints. All inputs and previews are local.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import post
import visual_history as vh


def _validate_permalink(link_str):
    link = urlsplit(link_str)
    if link.scheme != "https" or not link.hostname:
        raise ValueError("native permalink required")


def run(db, manifest, folder, root=None, now=None):
    """Ingest normalized post/image/video records incrementally into local visual history."""
    root = Path(root or post.ROOT).resolve()
    folder = Path(folder).resolve(strict=True)
    scope, account = manifest["scope"], manifest["account"]
    if not all(isinstance(x, str) and x.strip() for x in (scope, account, manifest["verified_by"], manifest["source"])):
        raise ValueError("scope/account/source/reviewer required")
    platform = manifest.get("platform")
    if platform not in {"instagram", "facebook", "tiktok", "pinterest"}:
        raise ValueError("unknown platform")
    since = post.aware(manifest["since"])
    through = post.aware(manifest["through"])
    now = now or datetime.now(timezone.utc)
    if not since <= through <= now:
        raise ValueError("invalid history interval")

    rows = []
    missing = 0
    seen = set()
    for item in manifest.get("items", []):
        pid, cid = str(item["post_id"]), str(item["child_id"])
        if (pid, cid) in seen:
            raise ValueError("duplicate native media identity")
        seen.add((pid, cid))
        published = post.aware(item["published"])
        pinned = bool(item.get("pinned", False))
        # Pinned posts keep their real historical timestamp even when predating the scan window.
        if pinned:
            if published > through:
                raise ValueError("pinned publication after export interval")
        elif not since <= published <= through:
            raise ValueError("publication outside export interval")
        _validate_permalink(item["permalink"])
        path = (folder / item["path"]).resolve(strict=True)
        if not path.is_relative_to(folder) or not path.is_file():
            raise ValueError("export file outside selected folder")
        if path.suffix.lower() not in vh.PHOTO:
            missing += 1
            continue
        fp, preview = vh.fingerprint(path.read_bytes())
        name = hashlib.sha256((scope + ":" + account + ":" + pid + ":" + cid).encode()).hexdigest() + ".jpg"
        dest = root / "workspace" / "cache" / "social-media" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(preview)
        rows.append(
            {
                "post_id": pid,
                "child_id": cid,
                "permalink": item["permalink"],
                "published": item["published"],
                "pinned": pinned,
                "fp": fp,
                "preview": dest.relative_to(root).as_posix(),
            }
        )

    posts_meta = []
    for p_item in manifest.get("posts", []):
        _validate_permalink(p_item["permalink"])
        posts_meta.append({**p_item, "source": p_item.get("source") or manifest["source"]})

    videos = []
    for v_item in manifest.get("video_reviews", []):
        _validate_permalink(v_item["permalink"])
        post.aware(v_item["published"])
        videos.append(v_item)

    gaps = [str(g) for g in manifest.get("gaps", []) if g]
    requested_state = manifest.get("checkpoint_state")
    if requested_state not in (None, "COMPLETE", "PARTIAL", "INTERRUPTED"):
        raise ValueError("invalid checkpoint_state")

    complete = (
        manifest.get("complete") is True
        and manifest.get("all_children_reviewed") is True
        and manifest.get("video_coverage_verified") is True
        and requested_state != "INTERRUPTED"
        and not gaps
        and not missing
        and now - through <= vh.MAX_AGE
    )
    cp_state = requested_state or ("COMPLETE" if complete else "PARTIAL")
    formats_reviewed = manifest.get("formats_reviewed")
    if formats_reviewed is None:
        formats_reviewed = ["photo", "carousel", "video", "reel"] if complete else ["photo"]

    vh.put_history(
        db,
        scope,
        account,
        rows,
        since.isoformat(),
        since.isoformat(),
        through.isoformat(),
        complete,
        platform=platform,
        posts=posts_meta,
        video_reviews=videos,
        gaps=gaps,
        checkpoint_state=cp_state,
        formats_reviewed=formats_reviewed,
        replace_all=bool(manifest.get("replace_all", False)),
    )
    return {
        "account": account,
        "platform": platform,
        "images": len(rows),
        "posts": len(posts_meta) or len({r["post_id"] for r in rows}),
        "videos": len(videos),
        "missing": missing,
        "checkpoint_state": cp_state,
        "complete": complete,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", required=True)
    p.add_argument("--folder", required=True)
    a = p.parse_args()
    try:
        manifest = json.loads(Path(a.manifest).read_text(encoding="utf-8-sig"))
        with vh.connect() as db:
            try:
                result = run(db, manifest, a.folder)
            finally:
                db.close()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["complete"] else 2
    except (OSError, ValueError, KeyError) as exc:
        print("BLOCKED:", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

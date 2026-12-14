"""Build separate per-session publication plans from explicit BAIXA/post folders."""
import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import campaign_calendar as cal
import import_session as imp
import platform_rules as rules
import post
import publish_queue as pq


def read_json(path):
    """Read UTF-8 (with optional BOM) JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def ordered_manifest_items(manifest, max_photos, chosen_ids=None):
    """Order session photos so any X-prefixed highlight is always first (cover)."""
    by_id = {item["image_id"]: item for item in manifest.get("items", [])}
    if not by_id:
        raise ValueError("session manifest has no images")
    cover_id = manifest.get("cover_image_id")
    if chosen_ids is None:
        selected = list(manifest["items"])
    else:
        selected = [by_id[img_id] for img_id in chosen_ids]
        if not selected:
            raise ValueError("at least one image required")
        if cover_id and cover_id in by_id and selected[0]["image_id"] != cover_id:
            selected = [by_id[cover_id]] + [x for x in selected if x["image_id"] != cover_id]
    highlights = [x for x in selected if x.get("highlight_hint")]
    others = [x for x in selected if not x.get("highlight_hint")]
    ordered = highlights + others
    return ordered[:max_photos]


def build_media_entries(selected_items):
    """Convert manifest image records into plan media entries."""
    return [
        {
            "path": entry["path"],
            "sha256": entry["sha256"],
            "source_sha256": entry["source_sha256"],
            "consent_confirmed": bool(entry.get("consent_confirmed", True)),
        }
        for entry in selected_items
    ]


def build_settings(platform, studio_defaults, title=None):
    """Build safe platform settings honoring studio policy (AI label always off)."""
    p_rule = rules.RULES[platform]
    settings = dict(p_rule.get("default_settings", {}))
    settings.update(studio_defaults.get(platform, {}))
    if platform in ("instagram", "facebook"):
        settings["post_type"] = "post"
        settings["made_with_ai"] = False
    elif platform == "pinterest":
        board = str(settings.get("board", "")).strip()
        if not board or not board.isdigit():
            raise ValueError("studio defaults require numeric pinterest.board")
        settings = {"board": board}
        if studio_defaults.get("pinterest", {}).get("link"):
            settings["link"] = studio_defaults["pinterest"]["link"]
        if title:
            settings["title"] = title
    elif platform == "tiktok":
        settings.pop("video_made_with_ai", None)
        if title:
            settings["title"] = title
    return settings


def queue_conflicts(queue_path, integration_id, media_entries):
    """Return any media hashes already reserved for the same profile in SQLite."""
    path = Path(queue_path)
    if not path.is_file():
        return []
    db = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='used_media'").fetchone():
            return []
        conflicts = []
        for entry in media_entries:
            for sha in post.media_hashes(entry):
                row = db.execute(
                    "SELECT job FROM used_media WHERE account=? AND sha=?",
                    (integration_id, sha),
                ).fetchone()
                if row:
                    conflicts.append({"sha": sha, "job": row[0]})
        return conflicts
    finally:
        db.close()


def verify_x_cover(plan, manifest):
    """Ensure every item uses the X-marked highlight photo as cover when present."""
    cover_id = manifest.get("cover_image_id")
    if not cover_id:
        return True
    cover_item = next((x for x in manifest["items"] if x["image_id"] == cover_id), None)
    if not cover_item:
        raise ValueError("manifest cover_image_id missing from items")
    for idx, item in enumerate(plan.get("items", [])):
        if not item.get("media") or item["media"][0]["sha256"] != cover_item["sha256"]:
            raise ValueError(f"item {idx} does not place X highlight {cover_id} as cover")
    return True


def build_session_plans(
    folders,
    start,
    end,
    accounts,
    existing,
    integrations,
    studio_defaults,
    captions=None,
    preferences=None,
    schemas=None,
    queue_path=None,
    root=None,
    now=None,
    consent_confirmed=True,
):
    """Import each BAIXA/post folder as an independent session and allocate staggered slots."""
    root = Path(root or post.ROOT).resolve()
    config = read_json(post.ROOT / "config/campaigns/natal-2026.json")
    scope = studio_defaults.get("workspace_scope", "").strip()
    if not scope or scope == "REPLACE":
        raise ValueError("studio_defaults.workspace_scope is required")
    lead_minutes = studio_defaults.get("lead_minutes", 0)
    zone = cal.local_zone(config)
    busy_extra = cal.queue_busy(queue_path, zone) if queue_path else None
    slots = cal.assign_profiles(
        config,
        start,
        end,
        accounts,
        existing,
        integrations,
        preferences=preferences,
        now=now,
        lead_minutes=lead_minutes,
        busy_extra=busy_extra,
    )
    slots_by_alias = {alias: [] for alias in accounts}
    for row in slots:
        slots_by_alias[row["profile_alias"]].append(row["local"])

    int_list = integrations.get("output") if isinstance(integrations, dict) else integrations
    plat_by_id = {entry["id"]: entry["platform"] for entry in int_list if entry.get("disabled") is False}
    ordered_aliases = sorted(accounts, key=lambda alias: (plat_by_id[accounts[alias]] != "instagram", alias))

    outputs = []
    for session_idx, folder in enumerate(folders):
        prep = imp.prepare(folder, root=root, consent_confirmed=consent_confirmed)
        manifest = read_json(root / prep["manifest"])
        session_id = manifest["session_id"]
        session_captions = {}
        if isinstance(captions, dict):
            session_captions = captions.get(session_id) or captions.get(str(session_idx)) or {}

        items = []
        conflicts = []
        for alias in ordered_aliases:
            iid = accounts[alias]
            platform = plat_by_id[iid]
            avail = slots_by_alias[alias]
            if session_idx >= len(avail):
                raise ValueError(f"no candidate slot available for {alias} at session index {session_idx}")
            max_photos = rules.RULES[platform]["photo_max"]
            custom = session_captions.get(alias, {}) if isinstance(session_captions, dict) else {}
            chosen_ids = custom.get("media_ids")
            selected = ordered_manifest_items(manifest, max_photos, chosen_ids=chosen_ids)
            media = build_media_entries(selected)
            if queue_path:
                found = queue_conflicts(queue_path, iid, media)
                if found:
                    conflicts.append({"profile_alias": alias, "conflicts": found})
            fmt = "photo" if len(media) == 1 else "carousel"
            title = custom.get("title")
            caption_text = custom.get("caption") or f"TODO: escrever legenda editorial para {alias} ({session_id})."
            items.append(
                {
                    "profile_alias": alias,
                    "integration_id": iid,
                    "platform": platform,
                    "format": fmt,
                    "scheduled_at": avail[session_idx],
                    "caption": caption_text,
                    "settings": build_settings(platform, studio_defaults, title=title),
                    "media": media,
                }
            )

        plan = {
            "session_id": session_id,
            "workspace_scope": scope,
            "approved_by": "",
            "approved_at": "",
            "approval_digest": "",
            "items": items,
        }
        verify_x_cover(plan, manifest)
        dest = root / "workspace" / "plans" / f"lote-{session_id}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        imp.atomic(dest, json.dumps(plan, ensure_ascii=False, indent=2).encode("utf-8"))

        lint_rows = rules.lint(plan, schemas=schemas)
        cov = rules.coverage(plan, integrations, schemas=schemas)
        outputs.append(
            {
                "session_id": session_id,
                "cover_image_id": manifest.get("cover_image_id"),
                "count": manifest["count"],
                "plan_path": dest.relative_to(root).as_posix(),
                "fingerprint": pq.fingerprint(plan),
                "lint_ok": all(row["ok"] for row in lint_rows),
                "coverage_ok": cov["ok"],
                "queue_conflicts": conflicts,
            }
        )
    return outputs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folders", nargs="+", required=True, help="one or more explicit BAIXA/post folders")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--accounts", default="workspace/state/accounts.json")
    p.add_argument("--existing", default="workspace/state/existing.json")
    p.add_argument("--integrations", default="workspace/state/integrations.json")
    p.add_argument("--defaults", default="workspace/state/studio-defaults.json")
    p.add_argument("--schemas", default="workspace/state/platform-schemas.json")
    p.add_argument("--preferences")
    p.add_argument("--queue", default="workspace/state/queue.sqlite3")
    p.add_argument("--captions")
    p.add_argument("--unconfirmed", action="store_true")
    args = p.parse_args()
    try:
        schemas = read_json(args.schemas) if args.schemas and Path(args.schemas).is_file() else None
        prefs = read_json(args.preferences) if args.preferences else None
        captions = read_json(args.captions) if args.captions else None
        results = build_session_plans(
            args.folders,
            date.fromisoformat(args.start),
            date.fromisoformat(args.end),
            read_json(args.accounts),
            read_json(args.existing),
            read_json(args.integrations),
            read_json(args.defaults),
            captions=captions,
            preferences=prefs,
            schemas=schemas,
            queue_path=args.queue,
            consent_confirmed=not args.unconfirmed,
        )
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print("BLOCKED:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

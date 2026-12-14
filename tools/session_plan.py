"""Build separate per-session publication plans from explicit BAIXA/post folders."""
import argparse
from contextlib import closing
import json
import hashlib
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import campaign_calendar as cal
import import_session as imp
import platform_rules as rules
import post
import publish_queue as pq
import visual_history as vh
import discover_sessions as ds


def read_json(path):
    """Read UTF-8 (with optional BOM) JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def ordered_manifest_items(manifest, max_photos, chosen_ids=None, custom_cover_id=None):
    """Order session photos so X highlight (or reviewed cover_image_id) is always first."""
    by_id = {item["image_id"]: item for item in manifest.get("items", []) if item.get("media_type", "photo") == "photo"}
    if not by_id:
        raise ValueError("session manifest has no images")
    cover_id = manifest.get("cover_image_id") or custom_cover_id
    if cover_id is not None and cover_id not in by_id:
        raise ValueError(f"cover_image_id {cover_id} not found in photo items")
    if chosen_ids is None:
        selected = list(by_id.values())
    else:
        selected = [by_id[img_id] for img_id in chosen_ids]
        if not selected:
            raise ValueError("at least one image required")
    if cover_id and selected[0]["image_id"] != cover_id:
        selected = [by_id[cover_id]] + [x for x in selected if x["image_id"] != cover_id]
    highlights = [x for x in selected if x.get("highlight_hint")]
    if highlights:
        others = [x for x in selected if not x.get("highlight_hint")]
        selected = highlights + others
    return selected[:max_photos]


def choose_media(manifest, platform, custom):
    photos=[x for x in manifest["items"] if x.get("media_type","photo")=="photo"]
    videos=[x for x in manifest["items"] if x.get("media_type")=="video"]
    choice=custom.get("format")
    if choice not in (None,"photo","carousel","video","reel"):
        raise ValueError("unsupported editorial format")
    if choice in ("video","reel") or not photos:
        selected_id=custom.get("video_id")
        if selected_id:
            videos=[x for x in videos if x["image_id"]==selected_id]
        if len(videos)!=1:
            raise ValueError("select exactly one reviewed video")
        selected=[videos[0]]
        if platform=="pinterest":
            cover_id=manifest.get("cover_image_id") or custom.get("cover_image_id")
            cover=next((x for x in photos if x["image_id"]==cover_id),None)
            if cover is None:
                raise ValueError("Pinterest video requires reviewed photo cover")
            selected.append(cover)
        return ("reel" if platform=="instagram" else "video"),selected
    selected=ordered_manifest_items(
        manifest,
        1 if choice=="photo" else rules.RULES[platform]["photo_max"],
        custom.get("media_ids"),
        custom_cover_id=custom.get("cover_image_id"),
    )
    return ("photo" if len(selected)==1 else "carousel"),selected

def build_media_entries(selected_items):
    """Convert manifest image records into plan media entries."""
    return [
        {
            "path": entry["path"],
            "sha256": entry["sha256"],
            "source_sha256": entry["source_sha256"],
            "consent_confirmed": entry.get("consent_confirmed") is True,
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
        settings["brand_organic_toggle"] = True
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


def claimed_accounts(queue_path, scope, identities):
    if not queue_path or not Path(queue_path).is_file():
        return set()
    db=sqlite3.connect(Path(queue_path).resolve().as_uri()+"?mode=ro",uri=True)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_claims'").fetchone():
            return set()
        result=set()
        for identity in identities:
            result.update(row[0] for row in db.execute("SELECT account FROM session_claims WHERE scope=? AND identity=?",(scope,identity)))
        return result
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
        if item["format"] in ("video","reel"):
            if item["platform"]!="pinterest":
                continue
            position=1
        else:
            position=0
        if len(item.get("media",[]))<=position or item["media"][position]["sha256"] != cover_item["sha256"]:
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
    require_visual_audit=False,
    allow_partial_draft=False,
):
    """Import each BAIXA/post folder as an independent session and allocate staggered slots."""
    root = Path(root or post.ROOT).resolve()
    config = read_json(post.ROOT / "config/campaigns/natal-2026.json")
    scope = studio_defaults.get("workspace_scope", "").strip()
    if not scope or scope == "REPLACE":
        raise ValueError("studio_defaults.workspace_scope is required")
    lead_minutes = studio_defaults.get("lead_minutes", 0)
    zone = cal.local_zone(config)
    busy_extra = cal.queue_busy(queue_path, zone) if queue_path else {}
    plans_dir = root / "workspace" / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    previous = []
    for path in sorted(plans_dir.glob("lote-*.json")):
        old = read_json(path)
        if not isinstance(old.get("items"), list):
            raise ValueError("invalid existing plan; review before planning")
        if old.get("workspace_scope") != scope:
            continue
        previous.append((path, old))
        for item in old["items"]:
            busy_extra.setdefault(item["integration_id"], []).append(post.aware(item["scheduled_at"]).astimezone(zone))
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
    seen_sessions = set()
    used_slots = {alias: 0 for alias in accounts}
    for session_idx, folder in enumerate(folders):
        prep = imp.prepare(folder, root=root, consent_confirmed=consent_confirmed)
        manifest = read_json(root / prep["manifest"])
        session_id = manifest["session_id"]
        signature = hashlib.sha256(post.canonical(sorted({x["source_sha256"] for x in manifest["items"]})).encode()).hexdigest()
        if session_id in seen_sessions or signature in seen_sessions:
            outputs.append({"session_id":session_id,"status":"DUPLICATE_INPUT","lint_ok":False,"coverage_ok":False,"queue_conflicts":[]})
            continue
        seen_sessions.update((session_id,signature))
        if prep["warnings"] or not manifest["items"]:
            outputs.append({"session_id":session_id,"status":"IMPORT_BLOCKED","warnings":prep["warnings"],"lint_ok":False,"coverage_ok":False,"queue_conflicts":[]})
            continue
        matching = [(path,old) for path,old in previous if old.get("session_id")==session_id or old.get("session_signature")==signature]
        planned_accounts = {item["integration_id"] for _,old in matching for item in old["items"]}
        claimed = claimed_accounts(queue_path,scope,(session_id,signature))
        planned_accounts.update(claimed)
        if set(accounts.values()) <= planned_accounts:
            outputs.append({"session_id":session_id,"status":"ALREADY_PLANNED","claimed_count":len(claimed),"plan_paths":[path.relative_to(root).as_posix() for path,_ in matching],"lint_ok":False,"coverage_ok":True,"queue_conflicts":[]})
            continue
        session_captions = {}
        if isinstance(captions, dict):
            session_captions = captions.get(session_id) or captions.get(str(session_idx)) or {}

        items = []
        conflicts = []
        backlog = []
        for alias in ordered_aliases:
            iid = accounts[alias]
            platform = plat_by_id[iid]
            if iid in planned_accounts:
                continue
            audit_status = "NOT_FOUND_RELEVANT_SCAN"
            ready_to_schedule = True
            if require_visual_audit:
                with closing(vh.connect(root / "workspace/state/visual-index.sqlite3")) as visual_db:
                    audit_status = vh.state(visual_db, scope, iid, session_id, signature, now)
                if audit_status in ("PUBLISHED_MATCHED", "POSSIBLE_MATCH", "ERROR"):
                    backlog.append({"profile_alias": alias, "reason": audit_status})
                    continue
                if audit_status != "NOT_FOUND_RELEVANT_SCAN":
                    if allow_partial_draft and audit_status in ("NOT_FOUND_PARTIAL_SCAN", "AUDIT_INCOMPLETE"):
                        ready_to_schedule = False
                    else:
                        backlog.append({"profile_alias": alias, "reason": audit_status})
                        continue
            avail = slots_by_alias[alias]
            if used_slots[alias] >= len(avail):
                backlog.append({"profile_alias":alias,"reason":"NO_SLOT"})
                continue
            custom = session_captions.get(alias, {}) if isinstance(session_captions, dict) else {}
            try:
                fmt, selected = choose_media(manifest,platform,custom)
            except (ValueError,KeyError) as exc:
                backlog.append({"profile_alias":alias,"reason":str(exc)})
                continue
            media = build_media_entries(selected)
            if queue_path:
                found = queue_conflicts(queue_path, iid, media)
                if found:
                    conflicts.append({"profile_alias": alias, "conflicts": found})
                    backlog.append({"profile_alias":alias,"reason":"MEDIA_ALREADY_RESERVED"})
                    continue
            title = custom.get("title")
            caption_text = custom.get("caption") or f"TODO: escrever legenda editorial para {alias} ({session_id})."
            entry_item = {
                "profile_alias": alias,
                "integration_id": iid,
                "platform": platform,
                "format": fmt,
                "scheduled_at": avail[used_slots[alias]],
                "campaign": "natal-2026",
                "require_visual_audit": require_visual_audit,
                "visual_audit_state": audit_status,
                "ready_to_schedule": ready_to_schedule,
                "session_id": session_id,
                "session_signature": signature,
                "cover_sha256": next((x["sha256"] for x in manifest["items"] if x["image_id"]==manifest.get("cover_image_id")),None),
                "caption": caption_text,
                "settings": build_settings(platform, studio_defaults, title=title),
                "media": media,
            }
            items.append(entry_item)
            used_slots[alias] += 1

        plan = {
            "session_id": session_id,
            "session_signature": signature,
            "workspace_scope": scope,
            "approved_by": "",
            "approved_at": "",
            "approval_digest": "",
            "items": items,
        }
        verify_x_cover(plan, manifest)
        if not items:
            outputs.append({"session_id":session_id,"status":"BACKLOG","backlog":backlog,"lint_ok":False,"coverage_ok":False,"queue_conflicts":conflicts})
            continue
        dest = plans_dir / f"lote-{session_id}-{pq.fingerprint(plan)[:16]}.json"
        with dest.open("x",encoding="utf-8") as handle:
            json.dump(plan,handle,ensure_ascii=False,indent=2)
        previous.append((dest,plan))
        lint_rows = rules.lint(plan, schemas=schemas)
        combined = {"items":[item for _,old in matching for item in old["items"]]+items}
        cov = rules.coverage(combined, integrations, schemas=schemas)
        all_schedulable = all(item.get("ready_to_schedule", True) for item in items)
        outputs.append(
            {
                "session_id": session_id,
                "cover_image_id": manifest.get("cover_image_id"),
                "count": manifest["count"],
                "plan_path": dest.relative_to(root).as_posix(),
                "fingerprint": pq.fingerprint(plan),
                "lint_ok": all(row["ok"] for row in lint_rows),
                "coverage_ok": cov["ok"],
                "schedulable": all_schedulable,
                "draft_pending_audit": not all_schedulable,
                "queue_conflicts": conflicts,
                "backlog": backlog,
                "status": "DRAFT_AUDIT_PENDING" if not all_schedulable else ("PLANNED" if all(row["ok"] for row in lint_rows) and not backlog else "REVIEW_REQUIRED"),
            }
        )
    return outputs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--folders",nargs="+",help="explicit BAIXA/post folders")
    source.add_argument("--root",help="absolute month/day/session root; audit required")
    p.add_argument("--require-visual-audit",action="store_true")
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
    p.add_argument("--allow-partial-draft", action="store_true", help="allow drafting items awaiting NOT_FOUND_RELEVANT_SCAN (marked unschedulable)")
    args = p.parse_args()
    try:
        schemas = read_json(args.schemas) if args.schemas and Path(args.schemas).is_file() else None
        prefs = read_json(args.preferences) if args.preferences else None
        captions = read_json(args.captions) if args.captions else None
        results = build_session_plans(
            [x['folder'] for x in ds.discover(args.root)['folders']] if args.root else args.folders,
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
            require_visual_audit=True,
            allow_partial_draft=args.allow_partial_draft,
        )
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print("BLOCKED:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

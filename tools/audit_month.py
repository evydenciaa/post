"""Discover authorized BAIXA/post folders, compare against per-account visual history and write JSON/CSV/HTML."""
import argparse
from contextlib import closing
import csv
import html
import json
import re
import sqlite3
from pathlib import Path

import discover_sessions as ds
import import_session as imp
import post
import visual_history as vh
import visual_match as vm


def _existing_index(existing):
    by_id = {}
    for row in (existing or {}).get("posts", []):
        if row.get("id"):
            by_id[str(row["id"])] = row
    return by_id


def local_status(root, scope, sid, signature, account, existing_by_id=None):
    """Inspect queue SQLite, live snapshot and saved plans for an account + session."""
    path = root / "workspace/state/queue.sqlite3"
    if path.is_file():
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_claims'").fetchone():
                row = db.execute(
                    "SELECT jobs.state, jobs.remote_id, jobs.utc FROM session_claims JOIN jobs ON jobs.key=session_claims.job WHERE scope=? AND session_claims.account=? AND identity IN (?,?)",
                    (scope, account, sid, signature),
                ).fetchone()
                if row:
                    st, rid, utc = row[0], row[1], row[2]
                    remote = (existing_by_id or {}).get(str(rid)) if rid else None
                    if remote and remote.get("state"):
                        st = remote["state"]
                    return {"state": st, "remote_id": rid, "scheduled_at": utc}
        finally:
            db.close()
    for p in sorted((root / "workspace/plans").glob("lote-*.json")):
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if data.get("workspace_scope") != scope:
            continue
        if data.get("session_id") == sid or data.get("session_signature") == signature:
            match_item = next((x for x in data.get("items", []) if x.get("integration_id") == account), None)
            if match_item:
                return {
                    "state": "APPROVED_PLAN" if data.get("approval_digest") else "DRAFT_PLAN",
                    "plan_path": p.relative_to(root).as_posix(),
                    "ready_to_schedule": match_item.get("ready_to_schedule", True),
                    "scheduled_at": match_item.get("scheduled_at"),
                }
    return {"state": "NONE"}


def combined_state(visual_state, local_info, import_status="OK"):
    """Resolve authoritative V6.1 state for a (session, account) cell."""
    if import_status != "OK" or visual_state == "ERROR":
        return "ERROR"
    if visual_state == "PUBLISHED_MATCHED":
        return "PUBLISHED_MATCHED"
    if visual_state == "POSSIBLE_MATCH":
        return "POSSIBLE_MATCH"
    lst = (local_info or {}).get("state", "NONE")
    if lst in ("ERROR", "UNKNOWN"):
        return "ERROR"
    if lst == "PUBLISHED":
        return "PUBLISHED_MATCHED"
    if lst in ("QUEUE", "RESERVED"):
        return "SCHEDULED"
    if lst in ("DRAFT", "DRAFT_PLAN", "APPROVED_PLAN"):
        return "DRAFT_PLAN"
    return visual_state


def _safe_session_code(folder_str, session_id):
    parent_name = Path(folder_str).parent.parent.name
    m = re.search(r"(?:^|[-\s])(\d{3,6})$", parent_name)
    return m.group(1) if m else session_id[-6:]


def write_matrix(data, path):
    """Write UTF-8 BOM semicolon-delimited matrix CSV for spreadsheets."""
    accounts = data["accounts"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["session_id", "session_code", "date", "import_status"] + [f"{a['name']} [{a['platform']}:{a['id']}]" for a in accounts])
        for s in data["sessions"]:
            states = {r["account"]: f"{r['status']} | {r['visual_state']} | {r.get('local', {}).get('state', 'NONE')}" for r in s["states"]}
            writer.writerow(
                [s.get("session_id", ""), s.get("session_code", ""), s.get("date", ""), s.get("status", "OK")]
                + [states.get(a["id"], "ERROR") for a in accounts]
            )


def _badge_class(st):
    return {
        "PUBLISHED_MATCHED": "st-ok",
        "SCHEDULED": "st-sched",
        "DRAFT_PLAN": "st-draft",
        "NOT_FOUND_RELEVANT_SCAN": "st-miss",
        "NOT_FOUND_PARTIAL_SCAN": "st-partial",
        "POSSIBLE_MATCH": "st-warn",
        "AUDIT_INCOMPLETE": "st-inc",
        "ERROR": "st-err",
    }.get(st, "st-inc")


def write_html(data, path):
    """Write standalone interactive HTML dashboard with thumbnails, evidence links and JS filters."""
    accounts = data["accounts"]
    sessions = data["sessions"]
    summary = data["summary"]
    dates = sorted({s.get("date") or "sem-data" for s in sessions}, reverse=True)
    platforms = sorted({a["platform"] for a in accounts})

    def opt(val, label=None):
        return f'<option value="{html.escape(val)}">{html.escape(label or val)}</option>'

    state_counts_html = "".join(
        f'<div class="kpi"><span class="k-label">{html.escape(k)}</span><span class="k-val">{v}</span></div>'
        for k, v in summary["states"].items()
    )
    missing_plat_html = "".join(
        f'<tr><td>{html.escape(plat)}</td><td>{cnt}</td><td>{summary["pending_audit_by_platform"].get(plat, 0)}</td></tr>'
        for plat, cnt in summary["missing_by_platform"].items()
    )
    acct_options = "".join(opt(a["id"], f"{a['platform']} · {a['name']}") for a in accounts)
    header_cols = "".join(
        f'<th data-acct="{html.escape(a["id"])}" data-plat="{html.escape(a["platform"])}">'
        f'<div class="th-plat">{html.escape(a["platform"].upper())}</div>'
        f'<div class="th-name">{html.escape(a["name"])}</div>'
        f'<div class="th-user">{html.escape("@" + a["username"] if a.get("username") else a["id"][:10])}</div>'
        f'</th>'
        for a in accounts
    )
    rows_html = []
    for s in sessions:
        sid = s.get("session_id", "")
        sdate = s.get("date") or "sem-data"
        scode = s.get("session_code") or sid[-6:]
        thumb_rel = s.get("thumbnail_rel") or ""
        img_tag = f'<img src="{html.escape(thumb_rel)}" alt="{html.escape(scode)}" loading="lazy">' if thumb_rel else '<div class="no-img">sem capa</div>'
        by_acc = {r["account"]: r for r in s.get("states", [])}
        row_states = sorted({r["status"] for r in s.get("states", [])})
        cells = []
        for a in accounts:
            cell = by_acc.get(a["id"], {"status": "ERROR", "visual_state": "ERROR", "evidence": [], "local": {"state": "NONE"}})
            st = cell["status"]
            ev_links = []
            for ev in cell.get("evidence", [])[:2]:
                if ev.get("permalink"):
                    lbl = html.escape(f"{ev.get('image_id', '')} ({ev.get('method', '')})")
                    ev_links.append(f'<a href="{html.escape(ev["permalink"])}" target="_blank" rel="noopener">{lbl}</a>')
            ev_html = "<div class='ev'>" + " ".join(ev_links) + "</div>" if ev_links else ""
            local_st = cell.get("local", {}).get("state", "NONE")
            sub = f'<div class="sub">{html.escape(local_st)}</div>' if local_st != "NONE" else ""
            cells.append(
                f'<td class="cell" data-acct="{html.escape(a["id"])}" data-plat="{html.escape(a["platform"])}" data-state="{html.escape(st)}">'
                f'<span class="badge {_badge_class(st)}">{html.escape(st)}</span>{sub}{ev_html}</td>'
            )
        meta_info = f"{s.get('photos_count', 0)} fotos · {s.get('videos_count', 0)} vídeos"
        rows_html.append(
            f'<tr class="sess-row" data-date="{html.escape(sdate)}" data-states="{html.escape(",".join(row_states))}">'
            f'<td class="sticky-col">{img_tag}<div class="s-meta"><strong>Sessão {html.escape(scode)}</strong>'
            f'<div>{html.escape(sdate)}</div><div class="muted">{html.escape(meta_info)}</div></div></td>'
            + "".join(cells)
            + "</tr>"
        )

    doc = f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Evydência Post V6.1 — Auditoria Mensal</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#0f172a;color:#e2e8f0}}
header{{padding:18px 24px;background:#1e293b;border-bottom:1px solid #334155}}
h1{{margin:0 0 6px;font-size:20px}} .muted{{color:#94a3b8;font-size:12px}}
.wrap{{padding:16px 24px}} .kpis{{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:16px}}
.kpi{{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:10px 14px;min-width:130px}}
.k-label{{display:block;font-size:11px;color:#94a3b8}} .k-val{{font-size:18px;font-weight:700}}
.filters{{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:16px;background:#1e293b;padding:12px;border-radius:8px}}
select{{background:#0f172a;color:#e2e8f0;border:1px solid #475569;border-radius:6px;padding:6px 10px}}
.tbl-wrap{{overflow:auto;max-height:72vh;border:1px solid #334155;border-radius:8px;background:#0f172a}}
table{{border-collapse:collapse;width:100%;font-size:12px}}
th,td{{border:1px solid #1e293b;padding:8px;vertical-align:top}}
thead th{{position:sticky;top:0;background:#1e293b;z-index:2;text-align:left;min-width:140px}}
.sticky-col{{position:sticky;left:0;background:#111827;z-index:1;min-width:185px;display:flex;gap:10px;align-items:center}}
.sticky-col img{{width:72px;height:52px;object-fit:cover;border-radius:4px;border:1px solid #334155}}
.no-img{{width:72px;height:52px;display:flex;align-items:center;justify-content:center;background:#1e293b;border-radius:4px;font-size:10px;color:#94a3b8}}
.badge{{display:inline-block;padding:2px 6px;border-radius:4px;font-weight:600;font-size:11px}}
.st-ok{{background:#065f46;color:#d1fae5}} .st-sched{{background:#1d4ed8;color:#dbeafe}}
.st-draft{{background:#5b21b6;color:#ede9fe}} .st-miss{{background:#0369a1;color:#e0f2fe}}
.st-partial{{background:#92400e;color:#fef3c7}} .st-warn{{background:#b45309;color:#fef3c7}}
.st-inc{{background:#334155;color:#cbd5e1}} .st-err{{background:#991b1b;color:#fee2e2}}
.ev a{{color:#38bdf8;text-decoration:none;display:block;margin-top:3px;font-size:11px}}
.sub{{color:#cbd5e1;font-size:11px;margin-top:3px}}
.mini{{margin-bottom:16px;max-width:460px}}
</style></head><body>
<header><h1>Evydência Post V6.1 — Matriz de Auditoria</h1>
<div class="muted">Escopo: {html.escape(data.get("scope", ""))} · Sessões elegíveis: {summary["sessions"]} · Perfis: {len(accounts)}</div></header>
<div class="wrap">
<div class="kpis">{state_counts_html}</div>
<table class="mini"><thead><tr><th>Rede Social</th><th>Prontas p/ Agendar (NOT_FOUND_RELEVANT_SCAN)</th><th>Pendentes de Auditoria</th></tr></thead><tbody>{missing_plat_html}</tbody></table>
<div class="filters">
<label>Data: <select id="fDate"><option value="">Todas</option>{"".join(opt(d) for d in dates)}</select></label>
<label>Rede: <select id="fPlat"><option value="">Todas</option>{"".join(opt(p) for p in platforms)}</select></label>
<label>Perfil: <select id="fAcct"><option value="">Todos</option>{acct_options}</select></label>
<label>Situação: <select id="fState"><option value="">Todas</option>{"".join(opt(s) for s in vh.STATES)}</select></label>
</div>
<div class="tbl-wrap"><table><thead><tr><th>Sessão</th>{header_cols}</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>
</div>
<script>
const fDate=document.getElementById('fDate'),fPlat=document.getElementById('fPlat'),fAcct=document.getElementById('fAcct'),fState=document.getElementById('fState');
function apply(){{
  const d=fDate.value,p=fPlat.value,a=fAcct.value,st=fState.value;
  document.querySelectorAll('thead th[data-acct], td.cell').forEach(el=>{{
    const okP=!p||el.dataset.plat===p, okA=!a||el.dataset.acct===a;
    el.style.display=(okP&&okA)?'':'none';
  }});
  document.querySelectorAll('tbody tr.sess-row').forEach(tr=>{{
    const okD=!d||tr.dataset.date===d;
    const cells=[...tr.querySelectorAll('td.cell')].filter(td=>td.style.display!=='none');
    const okS=!st||cells.some(td=>td.dataset.state===st);
    tr.style.display=(okD&&okS)?'':'none';
  }});
}}
[fDate,fPlat,fAcct,fState].forEach(x=>x.addEventListener('change',apply));
</script></body></html>"""
    path.write_text(doc, encoding="utf-8")


def run(folder, integrations, scope, root=None, accounts=None, existing=None, registry_path=None, now=None):
    """Run monthly discovery + per-account visual audit + local state reconciliation."""
    root = Path(root or post.ROOT)
    if isinstance(integrations, dict):
        integrations = integrations["output"]
    enabled = [x for x in integrations if x.get("disabled") is False]
    if not enabled or len({x["id"] for x in enabled}) != len(enabled):
        raise ValueError("invalid integration snapshot")
    accounts_map = accounts or {x.get("display") or x["id"]: x["id"] for x in enabled}
    existing_map = _existing_index(existing)
    found = ds.discover(folder)
    sessions_out = []
    feature_cache = {}

    with closing(vh.connect(root / "workspace" / "state" / "visual-index.sqlite3")) as db:
        if registry_path is not None:
            vh.build_profiles_registry(accounts_map, enabled, scope, db=db, output_path=registry_path)
        for source in found["folders"]:
            scode = _safe_session_code(source["folder"], "")
            try:
                imported = imp.prepare(source["folder"], root=root, consent_confirmed=True)
                manifest = json.loads((root / imported["manifest"]).read_text(encoding="utf-8"))
                if not manifest["items"]:
                    raise ValueError("empty manifest")
                sid = manifest["session_id"]
                scode = _safe_session_code(source["folder"], sid)
                thumb_rel = None
                cover_item = next((m for m in manifest["items"] if m["image_id"] == manifest.get("cover_image_id")), None)
                if not cover_item:
                    cover_item = next((m for m in manifest["items"] if m.get("media_type", "photo") == "photo"), None)
                if cover_item:
                    thumb_dest = root / "workspace" / "reports" / "thumbs" / f"{sid}.jpg"
                    vm.ensure_preview_thumb((root / cover_item["path"]).read_bytes(), thumb_dest)
                    thumb_rel = f"thumbs/{sid}.jpg"

                local = vh.local_fingerprints(manifest, root, db=db)
                states = []
                for a in enabled:
                    vres = vh.audit(db, scope, a["id"], manifest, root, now=now, local=local, feature_cache=feature_cache)
                    linfo = local_status(root, scope, sid, vres["signature"], a["id"], existing_by_id=existing_map)
                    st = combined_state(vres["state"], linfo, "OK")
                    states.append(
                        {
                            **vres,
                            "platform": a["platform"],
                            "visual_state": vres["state"],
                            "local": linfo,
                            "status": st,
                        }
                    )
                sessions_out.append(
                    {
                        "session_id": sid,
                        "session_code": scode,
                        "date": source["session_date"],
                        "folder": source["folder"],
                        "photos_count": source.get("photos_count", manifest["count"]),
                        "videos_count": source.get("videos_count", 0),
                        "thumbnail_rel": thumb_rel,
                        "status": "OK",
                        "states": states,
                        "warnings": imported["warnings"],
                    }
                )
            except (ValueError, OSError, KeyError) as exc:
                err_states = [
                    {"account": a["id"], "platform": a["platform"], "visual_state": "ERROR", "local": {"state": "NONE"}, "status": "ERROR", "evidence": [], "reason": type(exc).__name__}
                    for a in enabled
                ]
                sessions_out.append(
                    {
                        "session_id": "",
                        "session_code": scode,
                        "date": source["session_date"],
                        "folder": source["folder"],
                        "status": "IMPORT_BLOCKED",
                        "states": err_states,
                    }
                )

        reg_rows = vh.build_profiles_registry(accounts_map, enabled, scope, db=db)

    state_counts = {st: 0 for st in vh.STATES}
    missing_by_platform = {}
    pending_by_platform = {}
    for sess in sessions_out:
        for cell in sess["states"]:
            st = cell["status"]
            state_counts[st] = state_counts.get(st, 0) + 1
            plat = cell["platform"]
            missing_by_platform.setdefault(plat, 0)
            pending_by_platform.setdefault(plat, 0)
            if st == "NOT_FOUND_RELEVANT_SCAN":
                missing_by_platform[plat] += 1
            elif st in ("NOT_FOUND_PARTIAL_SCAN", "AUDIT_INCOMPLETE", "POSSIBLE_MATCH"):
                pending_by_platform[plat] += 1

    return {
        "scope": scope,
        "discovery": {k: v for k, v in found.items() if k != "folders"},
        "accounts": [
            {"id": a["id"], "name": a.get("name", a["id"]), "username": (a.get("display") or "").strip(), "platform": a["platform"]}
            for a in enabled
        ],
        "profiles": reg_rows,
        "summary": {
            "sessions": len(sessions_out),
            "states": state_counts,
            "missing_by_platform": missing_by_platform,
            "pending_audit_by_platform": pending_by_platform,
        },
        "sessions": sessions_out,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--integrations", default="workspace/state/integrations.json")
    p.add_argument("--accounts", default="workspace/state/accounts.json")
    p.add_argument("--existing", default="workspace/state/existing.json")
    p.add_argument("--registry", default="workspace/state/profiles-registry.json")
    a = p.parse_args()
    try:
        integrations = json.loads(Path(a.integrations).read_text(encoding="utf-8-sig"))
        accounts = json.loads(Path(a.accounts).read_text(encoding="utf-8-sig")) if Path(a.accounts).is_file() else None
        existing = json.loads(Path(a.existing).read_text(encoding="utf-8-sig")) if Path(a.existing).is_file() else None
        data = run(a.root, integrations, a.scope, accounts=accounts, existing=existing, registry_path=a.registry)
        out = post.WORK / "reports" / "monthly-audit.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        write_matrix(data, out.with_suffix(".csv"))
        write_html(data, out.with_suffix(".html"))
        print(
            json.dumps(
                {
                    "discovery": data["discovery"],
                    "states": data["summary"]["states"],
                    "missing_by_platform": data["summary"]["missing_by_platform"],
                    "reports": [str(out.relative_to(post.ROOT)), str(out.with_suffix(".csv").relative_to(post.ROOT)), str(out.with_suffix(".html").relative_to(post.ROOT))],
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print("BLOCKED:", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

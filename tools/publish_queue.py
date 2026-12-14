"""Durable local scheduling guard. Does not call remote services."""
import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import post
import visual_history as vh

canonical = post.canonical

def fingerprint(plan):
    return hashlib.sha256(canonical({"workspace_scope":plan.get("workspace_scope"),"items":plan["items"]}).encode("utf-8")).hexdigest()

def key(item):
    return post.item_key(item)

def connect(path=None):
    path = Path(path or post.WORK / "state" / "queue.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        key TEXT PRIMARY KEY, account TEXT NOT NULL, utc TEXT NOT NULL,
        state TEXT NOT NULL, remote_id TEXT UNIQUE, updated TEXT NOT NULL,
        approval_digest TEXT NOT NULL, UNIQUE(account,utc));
    CREATE TABLE IF NOT EXISTS used_media (
        account TEXT NOT NULL, sha TEXT NOT NULL, job TEXT NOT NULL REFERENCES jobs(key),
        PRIMARY KEY(account,sha));
    CREATE TABLE IF NOT EXISTS session_claims (
        scope TEXT NOT NULL, account TEXT NOT NULL, identity TEXT NOT NULL,
        job TEXT NOT NULL REFERENCES jobs(key), PRIMARY KEY(scope,account,identity));
    CREATE TABLE IF NOT EXISTS uploads (
        scope TEXT NOT NULL, sha TEXT NOT NULL, state TEXT NOT NULL,
        media_id TEXT, path TEXT, updated TEXT NOT NULL,
        PRIMARY KEY(scope,sha));
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(key),
        state TEXT NOT NULL, at TEXT NOT NULL, remote_id TEXT);
    """)
    return db

def clock():
    return datetime.now(timezone.utc).isoformat()

def reserve(db, plan, index, schemas=None):
    approved(plan, schemas=schemas)
    digest = fingerprint(plan)
    if not 0 <= index < len(plan["items"]):
        raise ValueError("invalid index")
    item = plan["items"][index]
    if item.get("ready_to_schedule") is False:
        raise ValueError("draft item awaits visual audit completion before scheduling")
    vh.guard(scope_for(plan),{**item,"session_id":item.get("session_id") or plan.get("session_id"),"session_signature":item.get("session_signature") or plan.get("session_signature")},item.get("require_visual_audit") is True)
    job = key(item)
    account = item["integration_id"]
    utc = post.aware(item["scheduled_at"]).astimezone(timezone.utc).isoformat()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?)",(job,account,utc,"RESERVED",None,clock(),digest))
        for identity in {item.get("session_id") or plan.get("session_id"),item.get("session_signature") or plan.get("session_signature")} - {None,""}:
            db.execute("INSERT INTO session_claims VALUES(?,?,?,?)",(scope_for(plan),account,identity,job))
        for media in item["media"]:
            db.executemany("INSERT INTO used_media VALUES(?,?,?)",
                           ((account,sha,job) for sha in post.media_hashes(media)))
        db.execute("INSERT INTO events(job,state,at) VALUES(?,?,?)",(job,"RESERVED",clock()))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return job

TRANSITIONS = {
    "RESERVED":{"UNKNOWN","DRAFT","QUEUE","PUBLISHED","ERROR"},
    "UNKNOWN":{"DRAFT","QUEUE","PUBLISHED","ERROR"},
    "DRAFT":{"QUEUE","PUBLISHED","ERROR","UNKNOWN"},
    "QUEUE":{"PUBLISHED","ERROR","UNKNOWN"},
    "PUBLISHED":set(),
    "ERROR":set(),
}

def mark(db, job, state, remote_id=None):
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("SELECT state,remote_id FROM jobs WHERE key=?",(job,)).fetchone()
        if not row: raise ValueError("job not found")
        if state not in TRANSITIONS[row[0]]: raise ValueError("invalid transition")
        if row[1] and remote_id and row[1] != remote_id: raise ValueError("remote id mismatch")
        remote_id = remote_id or row[1]
        if state != "UNKNOWN" and not remote_id: raise ValueError("verified remote id required")
        db.execute("UPDATE jobs SET state=?,remote_id=?,updated=? WHERE key=?",(state,remote_id,clock(),job))
        db.execute("INSERT INTO events(job,state,at,remote_id) VALUES(?,?,?,?)",(job,state,clock(),remote_id))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise

def scope_for(plan):
    scope=plan.get("workspace_scope")
    if not isinstance(scope,str) or not scope.strip() or scope=="REPLACE":
        raise ValueError("set workspace_scope to a stable local alias for the authenticated workspace")
    return scope

def approved(plan, schemas=None):
    post.validate(plan, schemas=schemas)
    if plan.get("approval_digest")!=fingerprint(plan):
        raise ValueError("approved fingerprint mismatch")
    return scope_for(plan)

def claim_upload(db, plan, index, media_index, schemas=None):
    scope=approved(plan, schemas=schemas)
    if not 0<=index<len(plan["items"]): raise ValueError("invalid item index")
    media=plan["items"][index]["media"]
    if not 0<=media_index<len(media): raise ValueError("invalid media index")
    item = plan["items"][index]
    if item.get("ready_to_schedule") is False:
        raise ValueError("draft item awaits visual audit completion before upload/reserve")
    vh.guard(scope,{**item,"session_id":item.get("session_id") or plan.get("session_id"),"session_signature":item.get("session_signature") or plan.get("session_signature")},item.get("require_visual_audit") is True)
    entry = media[media_index]
    sha=entry["sha256"]
    db.execute("BEGIN IMMEDIATE")
    try:
        job = key(item)
        for identity in {item.get("session_id") or plan.get("session_id"),item.get("session_signature") or plan.get("session_signature")} - {None,""}:
            prior=db.execute("SELECT job FROM session_claims WHERE scope=? AND account=? AND identity=?",(scope,item["integration_id"],identity)).fetchone()
            if prior and prior[0]!=job: raise ValueError("session already reserved for this profile")
        for identity in post.media_hashes(entry):
            other_job = db.execute("SELECT job FROM used_media WHERE account=? AND sha=?",
                                   (item["integration_id"], identity)).fetchone()
            if other_job and other_job[0] != job:
                raise ValueError("media already reserved for this profile")
        row=db.execute("SELECT state,media_id,path FROM uploads WHERE scope=? AND sha=?",(scope,sha)).fetchone()
        if row:
            if row[0]!="READY": raise ValueError("upload uncertain; reconcile before retry")
            result={"action":"reuse","sha256":sha,"media_id":row[1],"path":row[2]}
        else:
            db.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?)",(scope,sha,"RESERVED",None,None,clock()))
            result={"action":"upload","sha256":sha,"local_path":Path(media[media_index]["path"]).as_posix()}
        db.execute("COMMIT")
        return result
    except BaseException:
        db.execute("ROLLBACK")
        raise

def confirm_upload(db,scope,sha,media_id,path):
    from urllib.parse import urlsplit
    u=urlsplit(path)
    if u.scheme!="https" or not u.hostname or u.username or u.password or not media_id.strip():
        raise ValueError("verified remote media id and HTTPS path required")
    db.execute("BEGIN IMMEDIATE")
    try:
        row=db.execute("SELECT state FROM uploads WHERE scope=? AND sha=?",(scope,sha)).fetchone()
        if not row or row[0]!="RESERVED": raise ValueError("no unresolved upload reservation")
        db.execute("UPDATE uploads SET state='READY',media_id=?,path=?,updated=? WHERE scope=? AND sha=?",(media_id,path,clock(),scope,sha))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise

def payload(db,plan,index,schemas=None):
    scope=approved(plan,schemas=schemas)
    if not 0<=index<len(plan["items"]): raise ValueError("invalid index")
    item=plan["items"][index]
    row=db.execute("SELECT state,approval_digest FROM jobs WHERE key=?",(key(item),)).fetchone()
    if not row or row!=("RESERVED",fingerprint(plan)):
        raise ValueError("matching RESERVED job required")
    images=[]
    for m in item["media"]:
        remote=db.execute("SELECT media_id,path FROM uploads WHERE scope=? AND sha=? AND state='READY'",(scope,m["sha256"])).fetchone()
        if not remote: raise ValueError("media not confirmed READY")
        image={"id":remote[0],"path":remote[1]}
        if m.get("alt"): image["alt"]=m["alt"]
        images.append(image)
    date=post.aware(item["scheduled_at"]).astimezone(timezone.utc).isoformat().replace("+00:00","Z")
    return {"type":"schedule","date":date,"shortLink":False,"tags":[],"posts":[{"integration":{"id":item["integration_id"]},"value":[{"content":item["caption"],"image":images}],"settings":item["settings"]}]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    f=sub.add_parser("fingerprint"); f.add_argument("plan")
    r=sub.add_parser("reserve"); r.add_argument("plan"); r.add_argument("index",type=int); r.add_argument("--schemas")
    m=sub.add_parser("mark"); m.add_argument("key"); m.add_argument("state",choices=["UNKNOWN","DRAFT","QUEUE","PUBLISHED","ERROR"]); m.add_argument("--remote-id")
    sub.add_parser("status")
    u=sub.add_parser("claim-upload"); u.add_argument("plan"); u.add_argument("index",type=int); u.add_argument("media_index",type=int); u.add_argument("--schemas")
    c=sub.add_parser("confirm-upload"); c.add_argument("scope"); c.add_argument("sha"); c.add_argument("media_id"); c.add_argument("path")
    g=sub.add_parser("payload"); g.add_argument("plan"); g.add_argument("index",type=int); g.add_argument("--output",required=True); g.add_argument("--schemas")
    args=p.parse_args()
    try:
        schemas=json.loads(Path(args.schemas).read_text(encoding="utf-8-sig")) if getattr(args,"schemas",None) else None
        if args.cmd in ("reserve","fingerprint","claim-upload","payload"):
            plan=json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
            if args.cmd=="fingerprint":
                print(fingerprint(plan)); return 0
        db=connect()
        try:
            if args.cmd=="reserve": print(json.dumps({"reserved":True,"key":reserve(db,plan,args.index,schemas=schemas)}))
            elif args.cmd=="mark": mark(db,args.key,args.state,args.remote_id); print(json.dumps({"recorded":True,"state":args.state}))
            elif args.cmd=="claim-upload": print(json.dumps(claim_upload(db,plan,args.index,args.media_index,schemas=schemas),ensure_ascii=False))
            elif args.cmd=="confirm-upload": confirm_upload(db,args.scope,args.sha,args.media_id,args.path); print("READY recorded; operator evidence only")
            elif args.cmd=="payload":
                dest=Path(args.output).resolve()
                if not dest.is_relative_to((post.WORK/"state").resolve()) or dest.suffix.lower()!=".json": raise ValueError("output must be JSON in workspace/state")
                data=payload(db,plan,args.index,schemas=schemas)
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("x",encoding="utf-8") as out: json.dump(data,out,ensure_ascii=False,indent=2)
                print(str(dest))
            else:
                db.row_factory=sqlite3.Row
                print(json.dumps([dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY utc")],ensure_ascii=False,indent=2))
        finally: db.close()
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error) as exc:
        p.exit(1,"BLOCKED: "+str(exc)+"\n")
    return 0
if __name__=="__main__": raise SystemExit(main())

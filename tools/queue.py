"""Durable local scheduling guard. Does not call remote services."""
import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import post

def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def fingerprint(plan):
    return hashlib.sha256(canonical(plan["items"]).encode("utf-8")).hexdigest()

def key(item):
    return hashlib.sha256(canonical([item["integration_id"], [m["sha256"] for m in item["media"]], item["caption"], post.aware(item["scheduled_at"]).astimezone(timezone.utc).isoformat(), item["format"], item["settings"]]).encode("utf-8")).hexdigest()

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
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(key),
        state TEXT NOT NULL, at TEXT NOT NULL, remote_id TEXT);
    """)
    return db

def clock():
    return datetime.now(timezone.utc).isoformat()

def reserve(db, plan, index):
    post.validate(plan)
    digest = fingerprint(plan)
    if plan.get("approval_digest") != digest:
        raise ValueError("approved fingerprint mismatch")
    if not 0 <= index < len(plan["items"]):
        raise ValueError("invalid index")
    item = plan["items"][index]
    job = key(item)
    account = item["integration_id"]
    utc = post.aware(item["scheduled_at"]).astimezone(timezone.utc).isoformat()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?)",(job,account,utc,"RESERVED",None,clock(),digest))
        for media in item["media"]:
            db.execute("INSERT INTO used_media VALUES(?,?,?)",(account,media["sha256"],job))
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

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    f=sub.add_parser("fingerprint"); f.add_argument("plan")
    r=sub.add_parser("reserve"); r.add_argument("plan"); r.add_argument("index",type=int)
    m=sub.add_parser("mark"); m.add_argument("key"); m.add_argument("state",choices=["UNKNOWN","DRAFT","QUEUE","PUBLISHED","ERROR"]); m.add_argument("--remote-id")
    sub.add_parser("status")
    args=p.parse_args()
    try:
        if args.cmd in ("reserve","fingerprint"):
            plan=json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
            if args.cmd=="fingerprint":
                print(fingerprint(plan)); return 0
        db=connect()
        try:
            if args.cmd=="reserve": print(json.dumps({"reserved":True,"key":reserve(db,plan,args.index)}))
            elif args.cmd=="mark": mark(db,args.key,args.state,args.remote_id); print(json.dumps({"recorded":True,"state":args.state}))
            else:
                db.row_factory=sqlite3.Row
                print(json.dumps([dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY utc")],ensure_ascii=False,indent=2))
        finally: db.close()
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error) as exc:
        p.exit(1,"BLOCKED: "+str(exc)+"\n")
    return 0
if __name__=="__main__": raise SystemExit(main())

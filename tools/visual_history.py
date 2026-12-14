"""Local visual evidence: exact image confirmation, perceptual candidates, per-account history."""
import argparse, hashlib, io, json, math, re, sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from PIL import Image, ImageOps
import post

MAX_AGE=timedelta(hours=6)
START=datetime(2026,10,1,3,tzinfo=timezone.utc)
PHOTO={".jpg",".jpeg",".png",".webp"}
COS=[[math.cos(math.pi*(2*x+1)*u/64) for x in range(32)] for u in range(8)]
def fingerprint(raw):
    if len(raw)>64*1024*1024: raise ValueError("image too large")
    with Image.open(io.BytesIO(raw)) as source:
        if source.width*source.height>50_000_000: raise ValueError("too many pixels")
        im=ImageOps.exif_transpose(source).convert("RGB")
        pixel_hash=hashlib.sha256(f"{im.width}x{im.height}:".encode()+im.tobytes()).hexdigest()
        gray=im.convert("L")
        small=list(gray.resize((9,8),Image.Resampling.LANCZOS).getdata())
        dh=sum((small[y*9+x]>small[y*9+x+1])<< (y*8+x) for y in range(8) for x in range(8))
        grid=list(gray.resize((32,32),Image.Resampling.LANCZOS).getdata())
        tmp=[[sum(grid[y*32+x]*COS[u][x] for x in range(32)) for u in range(8)] for y in range(32)]
        coeff=[sum(tmp[y][u]*COS[v][y] for y in range(32)) for v in range(8) for u in range(8)]
        med=sorted(coeff[1:])[31]
        ph=sum((c>med)<<i for i,c in enumerate(coeff))
        thumb=im.copy();thumb.thumbnail((480,480),Image.Resampling.LANCZOS)
        buf=io.BytesIO();thumb.save(buf,format="JPEG",quality=90)
        return {"sha256":hashlib.sha256(raw).hexdigest(),"pixel_sha256":pixel_hash,"phash":f"{ph:016x}","dhash":f"{dh:016x}","ratio":im.width/im.height},buf.getvalue()

def compare(a,b):
    if a["sha256"]==b["sha256"] or a["pixel_sha256"]==b["pixel_sha256"]: return "EXACT"
    # Conservative candidate retrieval, not proof of identity (shared studio backgrounds).
    ph=(int(a["phash"],16)^int(b["phash"],16)).bit_count()
    dh=(int(a["dhash"],16)^int(b["dhash"],16)).bit_count()
    if ph<=10 and dh<=12 and abs(math.log(a["ratio"]/b["ratio"]))<=0.20: return "POSSIBLE"
    return None

def connect(path=None):
    path=Path(path or post.WORK/"state"/"visual-index.sqlite3")
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS history_scans(scope TEXT, account TEXT, started TEXT, finished TEXT, since TEXT, complete INTEGER, PRIMARY KEY(scope,account));
    CREATE TABLE IF NOT EXISTS history_images(scope TEXT, account TEXT, post_id TEXT, child_id TEXT, permalink TEXT, published TEXT, fp TEXT, preview TEXT, PRIMARY KEY(scope,account,post_id,child_id));
    CREATE TABLE IF NOT EXISTS rejected_candidates(scope TEXT,account TEXT,session_id TEXT,signature TEXT,post_id TEXT,child_id TEXT,image_id TEXT,PRIMARY KEY(scope,account,session_id,signature,post_id,child_id,image_id));
    CREATE TABLE IF NOT EXISTS audit_results(scope TEXT, account TEXT, session_id TEXT, signature TEXT, state TEXT, checked TEXT, evidence TEXT, PRIMARY KEY(scope,account,session_id,signature));
    """)
    return db

def put_history(db,scope,account,rows,since,started,finished,complete):
    # Full replacement only after a complete scan. Partial scans preserve positive evidence.
    with db:
        if complete: db.execute("DELETE FROM history_images WHERE scope=? AND account=?",(scope,account))
        for r in rows:
            db.execute("INSERT OR REPLACE INTO history_images VALUES(?,?,?,?,?,?,?,?)",(scope,account,r["post_id"],r["child_id"],r["permalink"],r["published"],json.dumps(r["fp"]),r["preview"]))
        db.execute("INSERT OR REPLACE INTO history_scans VALUES(?,?,?,?,?,?)",(scope,account,started,finished,since,int(complete)))

def state(db,scope,account,session_id,signature,now=None):
    now=now or datetime.now(timezone.utc)
    # A confirmed session remains suppressed even if files were changed or moved.
    old=db.execute("SELECT state FROM audit_results WHERE scope=? AND account=? AND (session_id=? OR signature=?) AND state='PUBLISHED_MATCHED'",(scope,account,session_id,signature)).fetchone()
    if old:return old[0]
    row=db.execute("SELECT state,checked FROM audit_results WHERE scope=? AND account=? AND session_id=? AND signature=?",(scope,account,session_id,signature)).fetchone()
    if not row:return "AUDIT_INCOMPLETE"
    if now-post.aware(row[1])>MAX_AGE:return "AUDIT_INCOMPLETE"
    scan=db.execute("SELECT finished,complete FROM history_scans WHERE scope=? AND account=?",(scope,account)).fetchone()
    if not scan or not scan[1] or post.aware(scan[0])>post.aware(row[1]):return "AUDIT_INCOMPLETE"
    return row[0]

def local_fingerprints(manifest,root):
    result={}
    for m in manifest["items"]:
        file=(Path(root)/m["path"]).resolve()
        if file.suffix.lower() not in PHOTO: continue
        if not file.is_relative_to((Path(root)/"workspace"/"exports").resolve()): raise ValueError("media outside exports")
        fp,_=fingerprint(file.read_bytes())
        if fp["sha256"]!=m["sha256"]: raise ValueError("media changed")
        result[m["image_id"]]=fp
    return result

def audit(db,scope,account,manifest,root,now=None,local=None):
    now=now or datetime.now(timezone.utc)
    sid=manifest["session_id"]
    sig=hashlib.sha256(post.canonical(sorted({m["source_sha256"] for m in manifest["items"]})).encode()).hexdigest()
    if state(db,scope,account,sid,sig,now)=="PUBLISHED_MATCHED":
        return {"session_id":sid,"signature":sig,"account":account,"state":"PUBLISHED_MATCHED"}
    rows=db.execute("SELECT post_id,child_id,permalink,fp,preview FROM history_images WHERE scope=? AND account=?",(scope,account)).fetchall()
    remote=[(pid,cid,link,json.loads(fp),preview) for pid,cid,link,fp,preview in rows]
    rejected={tuple(x) for x in db.execute("SELECT post_id,child_id,image_id FROM rejected_candidates WHERE scope=? AND account=? AND session_id=? AND signature=?",(scope,account,sid,sig))}
    local=local_fingerprints(manifest,root) if local is None else local
    candidates=[]; exact=None; incomplete=bool(manifest.get("warnings"))
    for m in manifest["items"]:
        fp=local.get(m["image_id"])
        if fp is None: incomplete=True;continue
        for pid,cid,link,other,preview in remote:
            match=compare(fp,other)
            if match:
                evidence={"image_id":m["image_id"],"local_path":m["path"],"post_id":pid,"child_id":cid,"permalink":link,"preview":preview,"method":match}
                if match=="EXACT": exact=evidence;break
                if (pid,cid,m["image_id"]) not in rejected: candidates.append(evidence)
        if exact:break
    scan=db.execute("SELECT finished,since,complete FROM history_scans WHERE scope=? AND account=?",(scope,account)).fetchone()
    if exact: status="PUBLISHED_MATCHED"; evidence=[exact]
    elif candidates: status="POSSIBLE_MATCH";evidence=candidates[:100]
    elif incomplete or not scan or not scan[2] or post.aware(scan[1])>START or now-post.aware(scan[0])>MAX_AGE: status="AUDIT_INCOMPLETE";evidence=[]
    else: status="NOT_FOUND_COMPLETE_SCAN";evidence=[]
    with db:
        db.execute("INSERT OR REPLACE INTO audit_results VALUES(?,?,?,?,?,?,?)",(scope,account,sid,sig,status,now.isoformat(),json.dumps(evidence)))
    return {"session_id":sid,"signature":sig,"account":account,"state":status,"evidence":evidence}

def confirm(db,scope,account,sid,signature,post_id,child_id,image_id,reject=False):
    row=db.execute("SELECT state,evidence FROM audit_results WHERE scope=? AND account=? AND session_id=? AND signature=?",(scope,account,sid,signature)).fetchone()
    if not row or row[0]!="POSSIBLE_MATCH":raise ValueError("no candidate to confirm")
    match=next((x for x in json.loads(row[1]) if (x["post_id"],x["child_id"],x["image_id"])==(post_id,child_id,image_id)),None)
    if not match:raise ValueError("candidate not found")
    if reject:
        with db: db.execute("INSERT OR IGNORE INTO rejected_candidates VALUES(?,?,?,?,?,?,?)",(scope,account,sid,signature,post_id,child_id,image_id))
        return
    match["method"]="VISUAL_REVIEW_CONFIRMED"
    with db:
        db.execute("UPDATE audit_results SET state='PUBLISHED_MATCHED',checked=?,evidence=? WHERE scope=? AND account=? AND session_id=? AND signature=?",(datetime.now(timezone.utc).isoformat(),json.dumps([match]),scope,account,sid,signature))

def guard(scope,item,required=False):
    sid,sig=item.get("session_id"),item.get("session_signature")
    path=post.WORK/"state"/"visual-index.sqlite3"
    if not path.exists():
        if required:raise ValueError("visual history audit required")
        return
    if not sid or not sig:
        if required:raise ValueError("session identity required for history audit")
        return
    with connect(path) as db:
        status=state(db,scope,item["integration_id"],sid,sig)
    if status=="PUBLISHED_MATCHED" or (required and status!="NOT_FOUND_COMPLETE_SCAN"):
        raise ValueError("visual history blocks this destination: "+status)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    c=sub.add_parser("confirm");c.add_argument("--scope",required=True);c.add_argument("--account",required=True);c.add_argument("--session",required=True);c.add_argument("--signature",required=True);c.add_argument("--post",required=True);c.add_argument("--child",required=True);c.add_argument("--image",required=True);c.add_argument("--reject",action="store_true",help="record a visually reviewed false match")
    args=p.parse_args()
    with connect() as db:confirm(db,args.scope,args.account,args.session,args.signature,args.post,args.child,args.image,args.reject)
    print("CANDIDATE REJECTED; rerun audit" if args.reject else "MATCH CONFIRMED for this account only")
if __name__=="__main__":main()

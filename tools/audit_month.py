"""Discover authorized folders, import and compare against each enabled account."""
import argparse,json,csv,sqlite3
from pathlib import Path
import post,import_session as imp,discover_sessions as ds,visual_history as vh

def local_status(root,scope,sid,signature,account):
    path=root/"workspace/state/queue.sqlite3"
    if path.is_file():
        db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_claims'").fetchone():
                row=db.execute("SELECT jobs.state,jobs.remote_id FROM session_claims JOIN jobs ON jobs.key=session_claims.job WHERE scope=? AND session_claims.account=? AND identity IN (?,?)",(scope,account,sid,signature)).fetchone()
                if row:return {"state":row[0],"remote_id":row[1]}
        finally:db.close()
    for path in (root/"workspace/plans").glob("lote-*.json"):
        data=json.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("workspace_scope")!=scope:continue
        if data.get("session_id")==sid or data.get("session_signature")==signature:
            if any(x["integration_id"]==account for x in data["items"]):
                return {"state":"APPROVED_PLAN" if data.get("approval_digest") else "DRAFT_PLAN"}
    return {"state":"NONE"}

def write_matrix(data,path):
    accounts=data["accounts"]
    with path.open("w",encoding="utf-8-sig",newline="") as handle:
        writer=csv.writer(handle,delimiter=";")
        writer.writerow(["session_id","date","import_status"]+[a["name"]+" ["+a["id"]+"]" for a in accounts])
        for s in data["sessions"]:
            states={r["account"]:r["state"]+" | "+r.get("local",{}).get("state","NONE") for r in s["states"]}
            writer.writerow([s.get("session_id",""),s.get("date",""),s.get("status","OK")]+[states.get(a["id"],"IMPORT_BLOCKED") for a in accounts])

def run(folder,integrations,scope,root=None):
    root=Path(root or post.ROOT)
    if isinstance(integrations,dict):integrations=integrations["output"]
    accounts=[x for x in integrations if x.get("disabled") is False]
    if not accounts or len({x["id"] for x in accounts})!=len(accounts):raise ValueError("invalid integration snapshot")
    found=ds.discover(folder)
    result=[]
    with vh.connect(root/"workspace"/"state"/"visual-index.sqlite3") as db:
        for source in found["folders"]:
            try:
                imported=imp.prepare(source["folder"],root=root,consent_confirmed=True)
                manifest=json.loads((root/imported["manifest"]).read_text(encoding="utf-8"))
                if not manifest["items"]:raise ValueError("empty manifest")
                local=vh.local_fingerprints(manifest,root)
                states=[vh.audit(db,scope,a["id"],manifest,root,local=local) for a in accounts]
                for row in states: row["local"]=local_status(root,scope,row["session_id"],row["signature"],row["account"])
                result.append({"session_id":manifest["session_id"],"date":source["session_date"],"folder":source["folder"],"states":states,"warnings":imported["warnings"]})
            except (ValueError,OSError,KeyError):
                result.append({"date":source["session_date"],"folder":source["folder"],"status":"IMPORT_BLOCKED","states":[]})
    return {"discovery":{k:v for k,v in found.items() if k!="folders"},"accounts":[{"id":a["id"],"name":a["name"] if "name" in a else a["id"],"platform":a["platform"]} for a in accounts],"sessions":result}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--scope",required=True);p.add_argument("--integrations",default="workspace/state/integrations.json")
    a=p.parse_args()
    try:
        data=run(a.root,json.loads(Path(a.integrations).read_text(encoding="utf-8-sig")),a.scope)
        out=post.WORK/"reports"/"monthly-audit.json";out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        write_matrix(data,out.with_suffix(".csv"))
        counts={}
        for session in data["sessions"]:
            for row in session["states"]:counts[row["state"]]=counts.get(row["state"],0)+1
        print(json.dumps({"discovery":data["discovery"],"states":counts,"report":str(out.relative_to(post.ROOT))},ensure_ascii=False))
        return 0
    except (OSError,ValueError,KeyError):print("BLOCKED: review selected root and integration snapshot");return 1
if __name__=="__main__":raise SystemExit(main())

"""Generate proposed campaign slots. No remote calls or scheduling."""
import argparse
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

def candidates(config,start,end,now=None):
    now=now or datetime.now(timezone.utc)
    if end<start or (end-start).days>31: raise ValueError("invalid date range")
    # December 2026 in Tijucas is UTC-03. Campaign-specific, not a general timezone engine.
    brt=timezone(timedelta(hours=-3))
    rows=[]
    for offset in range((end-start).days+1):
        day=start+timedelta(days=offset)
        for phase in config["phases"]:
            if date.fromisoformat(phase["start"])<=day<=date.fromisoformat(phase["end"]):
                for value in phase["candidate_times"]:
                    dt=datetime.combine(day,time.fromisoformat(value),brt)
                    if dt>now: rows.append({"local":dt.isoformat(),"utc":dt.astimezone(timezone.utc).isoformat(),"goal":phase["goal"],"status":"candidate_only"})
    return rows

def assign(config,rows,accounts,existing):
    """Filter a fresh, operator-supplied remote snapshot. Not a live availability check."""
    if not isinstance(accounts,dict) or not accounts or len(set(accounts.values()))!=len(accounts):
        raise ValueError("map distinct authorized aliases to integration IDs")
    if not all(isinstance(a,str) and a.strip() and a!="REPLACE" for a in accounts.values()):
        raise ValueError("invalid integration IDs")
    if not isinstance(existing.get("posts"),list): raise ValueError("snapshot posts required")
    brt=timezone(timedelta(hours=-3))
    busy={a:[] for a in accounts.values()}
    for item in existing["posts"]:
        account=item["integrationId"]
        if account not in busy: continue
        dt=datetime.fromisoformat(item["publishDate"].replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
        # Conservative: every returned state occupies a slot until reviewed.
        busy[account].append(dt.astimezone(brt))
    result=[]
    gap=timedelta(minutes=config["minimum_gap_minutes"])
    maximum=config["default_max_feed_posts_per_profile_day"]
    for row in rows:
        dt=datetime.fromisoformat(row["local"])
        for alias,account in accounts.items():
            times=busy[account]
            if sum(x.date()==dt.date() for x in times)>=maximum: continue
            if any(abs(x-dt)<gap for x in times): continue
            result.append({**row,"profile_alias":alias,"integration_id":account,"status":"candidate_snapshot_checked"})
            times.append(dt)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start",required=True); p.add_argument("--end",required=True)
    p.add_argument("--accounts"); p.add_argument("--existing")
    args=p.parse_args()
    if bool(args.accounts)!=bool(args.existing): p.error("provide both --accounts and --existing")
    config=json.loads((Path(__file__).resolve().parents[1]/"config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
    rows=candidates(config,date.fromisoformat(args.start),date.fromisoformat(args.end))
    if args.accounts:
        accounts=json.loads(Path(args.accounts).read_text(encoding="utf-8-sig"))
        existing=json.loads(Path(args.existing).read_text(encoding="utf-8-sig"))
        rows=assign(config,rows,accounts,existing)
    print(json.dumps(rows,ensure_ascii=False,indent=2))
if __name__=="__main__": main()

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

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start",required=True); p.add_argument("--end",required=True)
    args=p.parse_args()
    config=json.loads((Path(__file__).resolve().parents[1]/"config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
    print(json.dumps(candidates(config,date.fromisoformat(args.start),date.fromisoformat(args.end)),ensure_ascii=False,indent=2))
if __name__=="__main__": main()

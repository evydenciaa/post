"""Generate proposed campaign slots. No remote calls or scheduling."""
import argparse
import json
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


def local_zone(config):
    return ZoneInfo(config.get("timezone", "America/Sao_Paulo"))

def candidates(config,start,end,now=None):
    now=now or datetime.now(timezone.utc)
    if end<start or (end-start).days>31: raise ValueError("invalid date range")
    brt=local_zone(config)
    rows=[]
    for offset in range((end-start).days+1):
        day=start+timedelta(days=offset)
        for phase in config["phases"]:
            if date.fromisoformat(phase["start"])<=day<=date.fromisoformat(phase["end"]):
                for value in phase["candidate_times"]:
                    dt=datetime.combine(day,time.fromisoformat(value),brt)
                    if dt>now: rows.append(slot(dt, phase["goal"]))
    return rows


def slot(when, goal, source="editorial_candidate"):
    return {"local": when.isoformat(), "utc": when.astimezone(timezone.utc).isoformat(),
            "goal": goal, "status": "candidate_only", "timing_source": source}


def check_accounts(accounts):
    if not isinstance(accounts,dict) or not accounts:
        raise ValueError("map distinct authorized aliases to integration IDs")
    if not all(isinstance(a,str) and a.strip() and a!="REPLACE" for a in accounts.values()):
        raise ValueError("invalid integration IDs")
    if len(set(accounts.values()))!=len(accounts):
        raise ValueError("map distinct authorized aliases to integration IDs")


def queue_busy(queue_path, zone):
    """Read locally reserved/scheduled timestamps per account from SQLite without mutating it."""
    path = Path(queue_path)
    if not path.is_file():
        return {}
    db = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        has_jobs = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
        if not has_jobs:
            return {}
        busy = {}
        for account, utc in db.execute("SELECT account, utc FROM jobs"):
            dt = datetime.fromisoformat(utc.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            busy.setdefault(account, []).append(dt.astimezone(zone))
        return busy
    finally:
        db.close()


def assign(config,rows,accounts,existing,busy_extra=None):
    """Filter a fresh, operator-supplied remote snapshot. Not a live availability check."""
    check_accounts(accounts)
    if not isinstance(existing.get("posts"),list): raise ValueError("snapshot posts required")
    brt=local_zone(config)
    busy={a:[] for a in accounts.values()}
    for item in existing["posts"]:
        account=item["integrationId"]
        if account not in busy: continue
        dt=datetime.fromisoformat(item["publishDate"].replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
        # Conservative: every returned state occupies a slot until reviewed.
        busy[account].append(dt.astimezone(brt))
    for account, extra_times in (busy_extra or {}).items():
        if account in busy:
            busy[account].extend(dt.astimezone(brt) if dt.tzinfo else dt.replace(tzinfo=timezone.utc).astimezone(brt) for dt in extra_times)
    busy={account:sorted(set(times)) for account,times in busy.items()}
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


def minutes(value):
    clock = time.fromisoformat(value)
    if clock.tzinfo or clock.second or clock.microsecond:
        raise ValueError("window times must use local HH:MM")
    return clock.hour * 60 + clock.minute


def account_candidates(rows, zone, ready_at, spread, offset, windows):
    seen = set()
    result = []
    for day, bounds, goal, source in windows:
        start, end = map(minutes, bounds)
        if start >= end:
            raise ValueError("window start must precede end")
        for minute in range(start + min(offset % 5, end - start), end + 1, 5):
            when = datetime.combine(day, time(minute // 60, minute % 60), zone)
            if when > ready_at and when not in seen:
                result.append(slot(when, goal, source))
                seen.add(when)
    for row in rows:
        anchor = datetime.fromisoformat(row["local"])
        for delta in range(-spread, spread + 1, 5):
            when = anchor + timedelta(minutes=delta + offset)
            if when.date() == anchor.date() and when > ready_at and when not in seen:
                result.append(slot(when, row["goal"]))
                seen.add(when)
    return result


def assign_profiles(config, start, end, accounts, existing, integrations, preferences=None, now=None, lead_minutes=0, busy_extra=None):
    """Suggest staggered, account-specific slots using measured windows when supplied."""
    if type(lead_minutes) is not int or lead_minutes < 0:
        raise ValueError("account limits must be nonnegative integers")
    check_accounts(accounts)
    if isinstance(integrations, dict):
        integrations = integrations.get("output")
    if not isinstance(integrations, list):
        raise ValueError("current integrations snapshot required")
    platforms = {entry["id"]: entry["platform"] for entry in integrations if entry.get("disabled") is False}
    if (preferences or {}).keys() - accounts.keys() or set(accounts.values()) - platforms.keys():
        raise ValueError("preferences and accounts must match the active integrations")

    now = now or datetime.now(timezone.utc)
    zone = local_zone(config)
    padding = config.get("platform_cadence", {})
    base = candidates(config, start, end, datetime.combine(start, time.min, zone) - timedelta(days=1))
    goals = {datetime.fromisoformat(row["local"]).date(): row["goal"] for row in base}
    ordered = sorted(accounts, key=lambda alias: (platforms[accounts[alias]] != "instagram", alias))
    selected = []
    occupied = set()
    for offset, alias in enumerate(ordered):
        profile = (preferences or {}).get(alias, {})
        cadence = padding.get(platforms[accounts[alias]], {})
        daily = cadence.get("max_posts_per_day", config["default_max_feed_posts_per_profile_day"])
        gap = cadence.get("minimum_gap_minutes", config["minimum_gap_minutes"])
        limits = [profile.get("max_posts_per_day", daily), profile.get("minimum_gap_minutes", gap),
                  max(lead_minutes, profile.get("minimum_lead_minutes", 0))]
        if any(type(value) is not int or value < 0 for value in limits):
            raise ValueError("account limits must be nonnegative integers")
        daily = min(daily, limits[0])
        gap = max(gap, limits[1])
        ready_at = now + timedelta(minutes=limits[2])
        windows = []
        for value, entries in sorted(profile.get("windows", {}).items()):
            day = date.fromisoformat(value)
            if day not in goals:
                continue
            for entry in entries:
                if entry["source"] not in {"instagram_insights", "post_performance"}:
                    raise ValueError("unsupported timing source")
                windows.append((day, (entry["start"], entry["end"]), goals[day], entry["source"]))
        windows.sort(key=lambda window: (window[0], window[3] != "instagram_insights", window[1][0]))
        if config.get("publication_windows"):
            by_time = {}
            for day, goal in sorted(goals.items()):
                for bounds in config["publication_windows"]:
                    for minute in range(minutes(bounds[0])+offset%15,minutes(bounds[1])+1,15):
                        when=datetime.combine(day,time(minute//60,minute%60),zone)
                        if when>ready_at:
                            by_time[when]=slot(when,goal,"editorial_window")
            for row in account_candidates([],zone,ready_at,0,offset,windows):
                by_time[datetime.fromisoformat(row["local"])]=row
            rows=sorted(by_time.values(),key=lambda r:(r["local"][:10],r["timing_source"]=="editorial_window",r["local"]))
        else:
            rows = account_candidates(base, zone, ready_at, cadence.get("candidate_window_minutes", 0), offset, windows)
        # Independent profiles do not consume one another's capacity.
        account_config = {**config, "default_max_feed_posts_per_profile_day": daily, "minimum_gap_minutes": gap}
        slots = assign(account_config, rows, {alias: accounts[alias]}, existing, busy_extra=busy_extra)
        occupied.update(row["utc"] for row in slots)
        selected.extend(slots)
    return sorted(selected, key=lambda row: row["utc"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start",required=True); p.add_argument("--end",required=True)
    p.add_argument("--accounts"); p.add_argument("--existing")
    p.add_argument("--integrations", type=Path, help="current integration snapshot for cadence by platform")
    p.add_argument("--preferences", type=Path, help="local account limits and observed timing windows")
    p.add_argument("--queue", type=Path, help="optional local queue.sqlite3 to include reserved jobs")
    p.add_argument("--lead-minutes", type=int, default=0, help="minimum lead time from now in minutes")
    args=p.parse_args()
    if bool(args.accounts)!=bool(args.existing): p.error("provide both --accounts and --existing")
    if args.integrations and not args.accounts: p.error("--integrations requires --accounts and --existing")
    if args.preferences and not args.integrations: p.error("--preferences requires --integrations")
    config=json.loads((Path(__file__).resolve().parents[1]/"config/campaigns/natal-2026.json").read_text(encoding="utf-8"))
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    busy_extra = queue_busy(args.queue, local_zone(config)) if args.queue else None
    if args.integrations:
        integrations = json.loads(args.integrations.read_text(encoding="utf-8-sig"))
        preferences = json.loads(args.preferences.read_text(encoding="utf-8-sig")) if args.preferences else None
        accounts = json.loads(Path(args.accounts).read_text(encoding="utf-8-sig"))
        existing = json.loads(Path(args.existing).read_text(encoding="utf-8-sig"))
        rows = assign_profiles(config, start, end, accounts, existing, integrations, preferences, lead_minutes=args.lead_minutes, busy_extra=busy_extra)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    rows=candidates(config,start,end)
    if args.accounts:
        accounts=json.loads(Path(args.accounts).read_text(encoding="utf-8-sig"))
        existing=json.loads(Path(args.existing).read_text(encoding="utf-8-sig"))
        rows=assign(config,rows,accounts,existing,busy_extra=busy_extra)
    print(json.dumps(rows,ensure_ascii=False,indent=2))
if __name__=="__main__": main()

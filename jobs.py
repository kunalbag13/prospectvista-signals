"""US sales hiring from Indeed (via JobSpy) for ProspectVista.
Finds companies posting SDR/BDR/AE/sales-leader roles in the last 3 days,
groups them by company and writes jobs.json (companies seen in the last 14 days)."""
import json, os, re, datetime as dt
import pandas as pd
from jobspy import scrape_jobs

TERMS = [
    "SaaS account executive", "SaaS sales development representative", "SaaS business development representative",
    "software SDR", "software BDR", "founding account executive", "head of sales SaaS", "VP of sales SaaS",
    "account executive AI startup", "sales development representative AI",
]
ROLE = re.compile(r"\b(SDR|BDR|sales development|business development rep|account executive|\bAE\b|head of sales|"
                  r"vp,? (of )?sales|vice president,? (of )?sales|chief revenue|\bCRO\b|founding (sales|account)|sales director|director of sales)", re.I)
NOT_ROLE = re.compile(r"\b(intern|insurance agent|retail|store|car sales|automotive|real estate agent|mortgage|financial advisor|pharmaceutical|medical device)\b", re.I)
STAFFING = re.compile(r"\b(staffing|recruit|recruiting|talent|personnel|employment|headhunt|jobot|robert half|insight global|aerotek|randstad|adecco)\b", re.I)
KEEP_DAYS = 14

def clean(v):
    if v is None: return ""
    try:
        if pd.isna(v): return ""
    except Exception: pass
    return str(v).strip()

def main():
    today = dt.datetime.utcnow().date()
    frames = []
    for t in TERMS:
        try:
            df = scrape_jobs(site_name=["indeed"], search_term=t, location="United States", country_indeed="USA",
                             hours_old=72, results_wanted=120, verbose=0)
            print(t, len(df)); frames.append(df)
        except Exception as e:
            print("failed", t, repr(e)[:200])
    old = json.load(open("jobs.json"))["rows"] if os.path.exists("jobs.json") else []
    by = {r["key"]: r for r in old}
    if frames:
        df = pd.concat(frames, ignore_index=True)
        df = df.drop_duplicates(subset=["job_url"]) if "job_url" in df else df
        for _, j in df.iterrows():
            title, company = clean(j.get("title")), clean(j.get("company"))
            if not company or not ROLE.search(title) or NOT_ROLE.search(title): continue
            if STAFFING.search(company) or STAFFING.search(clean(j.get("company_industry"))): continue
            key = re.sub(r"[^a-z0-9]+", "", company.lower())
            if not key: continue
            posted = clean(j.get("date_posted"))[:10] or today.isoformat()
            r = by.get(key) or {"key": key, "company": company, "first_seen": today.isoformat(), "roles": [], "locations": [], "jobs": []}
            url = clean(j.get("job_url"))
            if url and url not in r["jobs"]:
                r["jobs"].append(url)
                if title not in r["roles"]: r["roles"].append(title)
            loc = clean(j.get("location"))
            if loc and loc not in r["locations"]: r["locations"].append(loc)
            r["latest"] = max(r.get("latest", ""), posted)
            r["website"] = clean(j.get("company_url_direct")) or r.get("website", "")
            r["indeed_company"] = clean(j.get("company_url")) or r.get("indeed_company", "")
            r["employees"] = clean(j.get("company_num_employees")) or r.get("employees", "")
            r["industry"] = clean(j.get("company_industry")) or r.get("industry", "")
            r["remote"] = bool(j.get("is_remote")) or r.get("remote", False)
            r["last_seen"] = today.isoformat()
            by[key] = r
    cut = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = [r for r in by.values() if r.get("latest", "") >= cut]
    for r in rows:
        r["roles"] = r["roles"][:8]; r["locations"] = r["locations"][:6]; r["jobs"] = r["jobs"][-10:]
        r["count"] = len(r["jobs"])
    rows.sort(key=lambda r: (r["latest"], r["count"]), reverse=True)
    json.dump({"updated": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "count": len(rows), "rows": rows}, open("jobs.json", "w"), indent=1)
    print("companies", len(rows))

if __name__ == "__main__":
    main()

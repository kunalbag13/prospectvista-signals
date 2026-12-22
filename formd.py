"""Daily SEC Form D funding signals for ProspectVista.
Reads EDGAR daily form indexes, keeps new Form D raises by US tech companies,
and writes funding.json + funding.csv (last 90 days) for the Lead Engine sheet."""
import csv, json, os, re, sys, time, datetime as dt
import urllib.request, urllib.error
import xml.etree.ElementTree as ET

UA = os.environ.get("SEC_UA") or "ProspectVista Signals research kunalbag13@users.noreply.github.com"
TECH = {"Computers", "Telecommunications", "Other Technology", "Business Services"}
MIN_AMOUNT = 500_000
KEEP_DAYS = int(os.environ.get("KEEP_DAYS", "90"))
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "5"))
OUT_JSON, OUT_CSV, STATE = "funding.json", "funding.csv", "state.json"
_last = [0.0]
LAST_ERR = [""]

def get(url, tries=4):
    for i in range(tries):
        wait = 0.12 - (time.time() - _last[0])
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                if "daily-index" in url: print("404", url)
                return None
            LAST_ERR[0] = f"HTTP {e.code}: {e.read()[:160]!r}"
            if e.code in (403, 429, 500, 502, 503): time.sleep(3 * (i + 1)); continue
            raise
        except Exception as e:
            LAST_ERR[0] = repr(e)[:200]
            time.sleep(3 * (i + 1))
    print("fetch failed", url, LAST_ERR[0])
    return None

def daily_index(day):
    q = (day.month - 1) // 3 + 1
    url = f"https://www.sec.gov/Archives/edgar/daily-index/{day.year}/QTR{q}/form.{day:%Y%m%d}.idx"
    txt = get(url)
    if txt is None: return None
    out, started = [], False
    for line in txt.splitlines():
        if line.startswith("-----"): started = True; continue
        if not started or not line.strip(): continue
        m = re.match(r"^(\S+(?: \S+)*?)\s{2,}(.+?)\s{2,}(\d+)\s+(\d{8}|\d{4}-\d{2}-\d{2})\s+(\S+)\s*$", line)
        if not m: continue
        form, name, cik, filed, path = m.groups()
        if form in ("D", "D/A"):
            out.append({"form": form, "name": name.strip(), "cik": cik, "path": path})
    return out

def t(node, path):
    if node is None: return ""
    el = node.find(path)
    return (el.text or "").strip() if el is not None and el.text else ""

def num(s):
    try: return float(s)
    except Exception: return None

def parse_formd(xml):
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", xml, count=5)
    root = ET.fromstring(xml)
    iss = root.find("primaryIssuer")
    off = root.find("offeringData")
    if off is None: return None
    ind = t(off, "industryGroup/industryGroupType")
    pooled = off.find("industryGroup/investmentFundInfo") is not None
    people = []
    for p in root.findall("relatedPersonsList/relatedPersonInfo"):
        nm = (t(p, "relatedPersonName/firstName") + " " + t(p, "relatedPersonName/lastName")).strip()
        rel = ", ".join(r.text.strip() for r in p.findall("relatedPersonRelationshipList/relationship") if r.text)
        if nm: people.append(f"{nm} ({rel})" if rel else nm)
    sold = num(t(off, "offeringSalesAmounts/totalAmountSold"))
    total_raw = t(off, "offeringSalesAmounts/totalOfferingAmount")
    total = num(total_raw)
    return {
        "company": t(iss, "entityName"),
        "city": t(iss, "issuerAddress/city"),
        "state": t(iss, "issuerAddress/stateOrCountry"),
        "phone": t(iss, "issuerPhoneNumber"),
        "year_inc": t(iss, "yearOfInc/value"),
        "industry": ind,
        "pooled": pooled,
        "amendment": t(off, "typeOfFiling/newOrAmendment/isAmendment").lower() == "true",
        "first_sale": t(off, "typeOfFiling/dateOfFirstSale/value"),
        "amount_sold": sold,
        "offering_total": total,
        "offering_open_ended": total_raw.lower() == "indefinite",
        "revenue_range": t(off, "issuerSize/revenueRange"),
        "securities": ", ".join(sorted({e.tag for e in (off.find("typesOfSecuritiesOffered") or []) if (e.text or "").strip().lower() == "true"})),
        "people": "; ".join(people[:6]),
    }

def keep(r):
    if not r or r["pooled"] or r["amendment"]: return False
    if r["industry"] not in TECH: return False
    if r["state"] and not re.fullmatch(r"[A-Z]{2}", r["state"]): return False  # non-US codes are like 'X0'
    amt = max(r["amount_sold"] or 0, r["offering_total"] or 0)
    return amt >= MIN_AMOUNT

def main():
    today = dt.datetime.utcnow().date()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {"done_days": []}
    rows = json.load(open(OUT_JSON))["rows"] if os.path.exists(OUT_JSON) else []
    seen = {r["accession"] for r in rows}
    done = set(state["done_days"])
    for back in range(LOOKBACK_DAYS, 0, -1):
        day = today - dt.timedelta(days=back)
        if day.weekday() >= 5 or day.isoformat() in done: continue
        idx = daily_index(day)
        if idx is None:
            print(day, "no index yet"); continue
        print(day, len(idx), "Form D filings")
        kept = 0
        for f in idx:
            if f["form"] != "D": continue
            acc = f["path"].rsplit("/", 1)[-1].replace(".txt", "")
            if acc in seen: continue
            url = f"https://www.sec.gov/Archives/edgar/data/{int(f['cik'])}/{acc.replace('-', '')}/primary_doc.xml"
            xml = get(url)
            if not xml: continue
            try: r = parse_formd(xml)
            except Exception as e: print("parse fail", acc, e); continue
            if not keep(r): continue
            r.update({"filed": day.isoformat(), "accession": acc, "cik": f["cik"],
                      "filing_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={f['cik']}&type=D"})
            rows.append(r); seen.add(acc); kept += 1
        print(day, "kept", kept)
        done.add(day.isoformat())
    cut = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = sorted([r for r in rows if r["filed"] >= cut], key=lambda r: (r["filed"], r["amount_sold"] or 0), reverse=True)
    state["done_days"] = sorted(d for d in done if d >= cut)
    json.dump({"updated": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "count": len(rows), "rows": rows}, open(OUT_JSON, "w"), indent=1)
    json.dump(state, open(STATE, "w"))
    cols = ["filed", "company", "city", "state", "industry", "amount_sold", "offering_total", "first_sale", "year_inc", "revenue_range", "people", "phone", "cik", "accession", "filing_url"]
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    print("total rows", len(rows))

if __name__ == "__main__":
    main()

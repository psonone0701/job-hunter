"""Fetch jobs from public GitHub repos that maintain job data (references/sources.json).

  uv run --no-project --with duckdb --with pytz fetch_repos.py --title "backend|python" \
      --country IN --location "pune|bengaluru|remote" --days 30 --out jobs.json
  python fetch_repos.py --list
  python fetch_repos.py --find-boards "Razorpay,Postman"     board names for companies.txt

Only the filters you type leave this computer, and never anything about the person.
Results are leads: open each posting before listing it, since a snapshot can be a day old.
To add a repo, add an entry to sources.json. Types: "parquet" (Stapply columns),
"listings" (the listings.json format used by Simplify), "registry" (career-ops boards).
"""
import argparse, concurrent.futures as cf, datetime as dt, json, re, sys, urllib.error, urllib.request
from pathlib import Path

SOURCES = Path(__file__).resolve().parent.parent / "references" / "sources.json"
NOW = dt.datetime.now(dt.timezone.utc)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "job-hunter/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8")

def parquet(src, a):
    import duckdb
    db = duckdb.connect()
    where = ["regexp_matches(title, $title, 'i')", "NOT regexp_matches(title, $exclude, 'i')", "NOT coalesce(is_stale, false)",
             "(posted IS NULL OR posted > now() - to_days($days))"]
    args = dict(url=src["url"], title=a.title, exclude=a.exclude, days=a.days)
    place = []
    if a.country: place.append("country_iso = $country"); args["country"] = a.country.upper()
    if a.location: place.append("regexp_matches(coalesce(location, ''), $location, 'i')"); args["location"] = a.location
    # Country narrows; location narrows further, but remote jobs in the country always stay.
    if a.country and a.location: where.append(f"({place[0]} AND ({place[1]} OR remote))")
    elif place: where.append(place[0])
    rows = db.execute(f"""SELECT * EXCLUDE posted, posted::VARCHAR AS posted FROM (
        SELECT title, company, location, coalesce(is_remote, false) AS remote, url, coalesce(apply_url, url) AS apply_url,
               ats_type AS system, experience, try_cast(posted_at AS TIMESTAMPTZ) AS posted, country_iso, is_stale
        FROM read_parquet($url)) WHERE {' AND '.join(where)}""", args)
    names = [d[0] for d in rows.description]
    return [dict(zip(names, r)) for r in rows.fetchall()]

def listings(src, a):
    ti, ex = re.compile(a.title, re.I), re.compile(a.exclude, re.I)
    lo = re.compile(a.location or ".", re.I)
    out = []
    for j in json.loads(get(src["url"])):
        where = "; ".join(j.get("locations") or [])
        if not j.get("active") or not j.get("is_visible", True) or not ti.search(j["title"]) or ex.search(j["title"]) or not lo.search(where): continue
        posted = dt.datetime.fromtimestamp(j["date_posted"], dt.timezone.utc)
        if (NOW - posted).days > a.days: continue
        out.append(dict(title=j["title"], company=j["company_name"], location=where, remote="remote" in where.lower(), url=j["url"],
                        apply_url=j["url"], system=src["name"], experience=None, posted=posted.isoformat()))
    return out

def find_boards(src, names):
    def one(job):
        system, first = job
        try: return [json.loads(l) for l in get(f"{src['url']}/{system}/{first}.ndjson").splitlines() if l.strip()]
        except urllib.error.HTTPError as e:
            if e.code == 404: return []
            raise
    flat = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    want = {flat(n): n for n in names if flat(n)}
    rows = []
    with cf.ThreadPoolExecutor(8) as pool:
        for got in pool.map(one, sorted({(s, w[0]) for s in ("greenhouse", "lever", "ashby", "workday", "smartrecruiters") for w in want})): rows += got
    for w, n in want.items():
        hits = [r for r in rows if flat(r["name"]) == w or flat(r["board"].split("/")[0]) == w]
        print(f"{n}:", *[f"{r['ats']}:{r['board']}  {r['careers_url']}" for r in hits] or ["not found"], sep="\n  ")

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true"); p.add_argument("--find-boards")
    p.add_argument("--source", help="comma-separated names from --list; default: the ones marked default")
    p.add_argument("--title", help="regex the title must match"); p.add_argument("--exclude", default="$^")
    p.add_argument("--country", help="two-letter code, such as IN"); p.add_argument("--location", help="regex")
    p.add_argument("--days", type=int, default=30); p.add_argument("--out"); p.add_argument("--show", type=int, default=60)
    a = p.parse_args()
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    if a.list:
        for s in sources: print(f"{s['name']} [{s['type']}{', default' if s['default'] else ''}] {s['repo']}\n    {s['covers']}")
        return
    if a.find_boards: return find_boards(next(s for s in sources if s["type"] == "registry"), a.find_boards.split(","))
    if not (a.title and a.out and (a.country or a.location)): p.error("--title, --out and --country or --location are needed")
    names = a.source.split(",") if a.source else [s["name"] for s in sources if s["default"]]
    unknown = set(names) - {s["name"] for s in sources if s["type"] != "registry"}
    if unknown: p.error(f"unknown source: {', '.join(unknown)}")
    jobs, failed = {}, []
    for s in sources:
        if s["name"] not in names: continue
        try: got = {"parquet": parquet, "listings": listings}[s["type"]](s, a)
        except Exception as e: failed.append(f"{s['name']}: {type(e).__name__}: {str(e)[:200]}"); continue
        print(f"{s['name']}: {len(got)} match")
        for j in got:
            j["source"] = s["name"]
            j["age_days"] = (NOW - dt.datetime.fromisoformat(re.sub(r"([+-]\d\d)$", r"\1:00", j["posted"]))).days if j["posted"] else None
            j.pop("is_stale", None); jobs.setdefault((j["company"].lower(), j["title"].lower(), j["location"]), j)
    out = sorted(jobs.values(), key=lambda j: j["age_days"] if j["age_days"] is not None else 999)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} after removing duplicates, saved to {a.out}")
    for j in out[:a.show]:
        print(f"{j['age_days']}d | {j['company']} | {j['title']} | {(j['location'] or '')[:60]} | {j['system']} | {j['apply_url']}")
    if failed: print("FAILED:", *failed, sep="\n  "); sys.exit(1)

if __name__ == "__main__":
    main()

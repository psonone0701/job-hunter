"""Fetch live openings from public Greenhouse, Lever and Ashby job boards.

Standard library only. Sends no personal data: it only reads public listings.

  python fetch_boards.py --companies companies.txt --title "backend|python" \
      --location "india|pune|remote" --days 30 --out jobs.json

companies.txt has one company slug per line (the name in its careers URL).
Prefix a slug with greenhouse:, lever: or ashby: to skip the other systems.
"""
import argparse, concurrent.futures as cf, datetime as dt, html, json, re, sys
import urllib.error, urllib.parse, urllib.request

NOW = dt.datetime.now(dt.timezone.utc)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "job-hunter/1.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.load(r)

def text(s):
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", s, flags=re.I)
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"<[^>]+>", "", s)).strip()

def greenhouse(c):
    for j in get(f"https://boards-api.greenhouse.io/v1/boards/{c}/jobs?content=true").get("jobs", []):
        yield dict(title=j["title"], location=(j.get("location") or {}).get("name") or "",
                   posted=j.get("first_published"), url=j["absolute_url"],
                   apply_url=f"https://job-boards.greenhouse.io/embed/job_app?for={c}&token={j['id']}", text=text(j.get("content")))

def lever(c):
    for j in get(f"https://api.lever.co/v0/postings/{c}?mode=json"):
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location") or ""]
        body = [j.get("descriptionPlain") or text(j.get("description"))]
        body += [l.get("text", "") + "\n" + text(l.get("content")) for l in j.get("lists") or []]
        ts = j.get("createdAt")
        yield dict(title=j["text"], location="; ".join(filter(None, locs)) + " " + (j.get("workplaceType") or ""),
                   posted=dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).isoformat() if ts else None,
                   url=j["hostedUrl"], apply_url=j.get("applyUrl") or j["hostedUrl"] + "/apply", text="\n".join(body + [j.get("additionalPlain") or text(j.get("additional"))]))

def ashby(c):
    for j in get(f"https://api.ashbyhq.com/posting-api/job-board/{c}?includeCompensation=true").get("jobs", []):
        locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        yield dict(title=j["title"], location="; ".join(filter(None, locs)) + (" remote" if j.get("isRemote") else ""),
                   posted=j.get("publishedAt"), url=j["jobUrl"], apply_url=j.get("applyUrl") or j["jobUrl"] + "/application",
                   text=j.get("descriptionPlain") or text(j.get("descriptionHtml")))

SYSTEMS = dict(greenhouse=greenhouse, lever=lever, ashby=ashby)

def fetch(line):
    pre, _, slug = line.partition(":")
    names, slug = ([pre], slug) if slug and pre in SYSTEMS else (list(SYSTEMS), line)
    slug, found, errors = urllib.parse.quote(slug.strip()), [], []
    for n in names:
        try:
            found += [dict(j, company=slug, system=n) for j in SYSTEMS[n](slug)]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                errors.append(f"{n}:{slug} HTTP {e.code}")
        except Exception as e:
            errors.append(f"{n}:{slug} {type(e).__name__}: {e}")
    return line, found, errors

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--companies", required=True)
    p.add_argument("--title", required=True, help="regex the title must match")
    p.add_argument("--exclude", default="$^", help="regex the title must not match")
    p.add_argument("--location", required=True, help="regex the location must match")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--out", required=True)
    p.add_argument("--save-boards", help="write the boards that worked here (drops names that have no board)")
    a = p.parse_args()
    lines = [l.strip() for l in open(a.companies, encoding="utf-8") if l.strip() and not l.startswith("#")]
    rx = lambda s: re.compile(s, re.I)
    ti, ex, lo = rx(a.title), rx(a.exclude), rx(a.location)
    keep, total, empty, errors, seen, boards = [], 0, [], [], set(), set()
    with cf.ThreadPoolExecutor(24) as pool:
        for line, found, errs in pool.map(fetch, lines):
            total += len(found); errors += errs
            if not found: empty.append(line)
            for j in found:
                boards.add(f"{j['system']}:{j['company']}")
                j["age_days"] = (NOW - dt.datetime.fromisoformat(j["posted"].replace("Z", "+00:00"))).days if j["posted"] else None
                if j["url"] in seen or not ti.search(j["title"]) or ex.search(j["title"]) or not lo.search(j["location"]):
                    continue
                if j["age_days"] is not None and j["age_days"] > a.days:
                    continue
                seen.add(j["url"])
                j["years_mentions"] = [m.group(0).strip() for m in re.finditer(r"[^.\n]{0,50}\b\d+\s*(?:\+|-|–|to)?\s*\d*\s*\+?\s*(?:years|yrs)[^.\n]{0,50}", j["text"], re.I)][:5]
                keep.append(j)
    keep.sort(key=lambda j: j["age_days"] if j["age_days"] is not None else 999)
    json.dump(keep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.save_boards:
        open(a.save_boards, "w", encoding="utf-8").write("\n".join(sorted(boards)) + "\n")
    blank = [j["url"] for j in keep if len(j["text"]) < 200]
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"{total} live openings read from {len(lines)-len(empty)} boards, {len(keep)} match")
    for i, j in enumerate(keep):
        print(f"[{i}] {j['age_days']}d | {j['company']} | {j['title']} | {j['location'][:80]} | {j['years_mentions'][:2]}\n     {j['url']}\n     apply: {j['apply_url']}")
    if empty: print("No board found (check slug):", ", ".join(empty))
    if blank: print("Description missing, open these pages by hand:", *blank, sep="\n  ")
    if errors: print("Errors:", *errors, sep="\n  ")

if __name__ == "__main__":
    main()

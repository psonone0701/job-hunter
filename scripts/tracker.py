"""The person's private job-hunt database: ~/.job-hunter/jobs.db (SQLite, standard library only).

  python tracker.py import-profile profile.json   load or update profile, facts and answers
  python tracker.py profile                       print everything known about the person
  python tracker.py fact add KIND --title T [--org O --start S --end E --detail D --unconfirmed]
  python tracker.py fact append ID --detail LINE  add one line to an existing fact
  python tracker.py fact delete ID
  python tracker.py set KEY VALUE                 one profile field, such as notice_period
  python tracker.py answer "QUESTION" "ANSWER"    a form answer the person approved for reuse
  python tracker.py add-jobs jobs.json            save results of fetch_boards.py or fetch_repos.py
  python tracker.py jobs [--status new] [--min-score 60] [--search TEXT] [--limit 40]
  python tracker.py job ID [--score N] [--status S] [--note TEXT] [--description-file F]
  python tracker.py apps [ID]                     applications, or one in full
  python tracker.py app ID --status interview [--note TEXT]
  python tracker.py stats

profile.json: {"profile": {key: value}, "facts": [{"kind", "title", "org", "start", "end",
"detail", "confirmed"}], "answers": {question: answer}}. Importing replaces a fact with the
same kind, title and org. Kinds: experience, project, skill, education, certification, gap, resume.
Never store passwords, one-time codes, or identity and bank numbers here.
"""
import argparse, csv, datetime as dt, json, os, re, sqlite3, sys
from contextlib import closing
from pathlib import Path

KINDS = ("experience", "project", "skill", "education", "certification", "gap", "resume")
JOB_STATUS = ("new", "shortlisted", "skipped", "closed", "applied")
APP_STATUS = ("submitted", "uncertain", "not_sent", "replied", "interview", "offer", "rejected", "withdrawn")
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN {KINDS}), title TEXT NOT NULL,
  org TEXT NOT NULL DEFAULT '', start TEXT, end TEXT, detail TEXT NOT NULL DEFAULT '', confirmed INTEGER NOT NULL DEFAULT 1,
  UNIQUE (kind, title, org));
CREATE TABLE IF NOT EXISTS answers (question TEXT PRIMARY KEY COLLATE NOCASE, answer TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, apply_url TEXT, company TEXT NOT NULL, title TEXT NOT NULL,
  location TEXT, source TEXT, posted TEXT, experience TEXT, score INTEGER, status TEXT NOT NULL DEFAULT 'new' CHECK (status IN {JOB_STATUS}),
  note TEXT, description TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applications (id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), company TEXT NOT NULL, role TEXT NOT NULL,
  link TEXT NOT NULL, resume TEXT, date TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN {APP_STATUS}), answers TEXT);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, application_id INTEGER NOT NULL REFERENCES applications(id),
  date TEXT NOT NULL, status TEXT NOT NULL, note TEXT);
"""

def home(): return Path(os.environ.get("JOB_HUNTER_HOME") or Path.home() / ".job-hunter")
def now(): return dt.datetime.now().isoformat(timespec="seconds")
def flat(s): return re.sub(r"[^a-z0-9+#]+", " ", (s or "").lower()).strip()

def connect():
    home().mkdir(parents=True, exist_ok=True)
    new = not (home() / "jobs.db").exists()
    db = sqlite3.connect(home() / "jobs.db", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    if "description" not in [r["name"] for r in db.execute("PRAGMA table_info(jobs)")]: db.execute("ALTER TABLE jobs ADD COLUMN description TEXT")
    old = home() / "applications.csv"
    if new and old.exists():   # carry over the log used before the database
        with old.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f): add_application(db, r["company"], r["role"], r["link"], r["resume"], r["status"], date=r["date"])
        db.commit()
    return db

def add_application(db, company, role, link, resume, status, answers=None, date=None):
    job = db.execute("SELECT id FROM jobs WHERE url = ? OR apply_url = ?", (link, link)).fetchone()
    date = date or dt.date.today().isoformat()
    i = db.execute("INSERT INTO applications (job_id, company, role, link, resume, date, status, answers) VALUES (?,?,?,?,?,?,?,?)",
                   (job and job["id"], company, role, link, resume, date, status, json.dumps(answers, ensure_ascii=False) if answers else None)).lastrowid
    db.execute("INSERT INTO history (application_id, date, status) VALUES (?,?,?)", (i, date, status))
    if job: db.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (job["id"],))
    return i

def applied(db, link, company, role):
    """An earlier application to the same link, or the same company and role."""
    for r in db.execute("SELECT * FROM applications WHERE status != 'not_sent'"):
        if r["link"] == link or (flat(r["company"]), flat(r["role"])) == (flat(company), flat(role)): return r

def sent_today(db):
    return db.execute("SELECT count(*) FROM applications WHERE date = ?", (dt.date.today().isoformat(),)).fetchone()[0]

def put_fact(db, f):
    db.execute("""INSERT INTO facts (kind, title, org, start, end, detail, confirmed) VALUES (?,?,?,?,?,?,?)
        ON CONFLICT (kind, title, org) DO UPDATE SET start=excluded.start, end=excluded.end, detail=excluded.detail, confirmed=excluded.confirmed""",
        (f["kind"], f["title"], f.get("org") or "", f.get("start"), f.get("end"),
         "\n".join(f["detail"]) if isinstance(f.get("detail"), list) else f.get("detail") or "", int(f.get("confirmed", True))))

def put_profile(db, k, v): db.execute("INSERT OR REPLACE INTO profile VALUES (?,?,?)", (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), now()))
def put_answer(db, q, v): db.execute("INSERT OR REPLACE INTO answers VALUES (?,?,?)", (q, v, now()))

def add_jobs(db, rows):
    added = 0
    for j in rows:
        old = db.execute("SELECT id FROM jobs WHERE url = ?", (j["url"],)).fetchone()
        exp = "; ".join(j["years_mentions"][:2]) if j.get("years_mentions") else j.get("experience")
        db.execute("""INSERT INTO jobs (url, apply_url, company, title, location, source, posted, experience, description, first_seen, last_seen)
            VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (url) DO UPDATE SET last_seen = excluded.last_seen, title = excluded.title, location = excluded.location,
            description = coalesce(excluded.description, description)""",
            (j["url"], j.get("apply_url"), j["company"], j["title"].strip(), j.get("location"), j.get("source") or j.get("system"), j.get("posted"),
             str(exp) if exp is not None else None, j.get("text"), now(), now()))
        if not old:
            added += 1
            sent = applied(db, j.get("apply_url") or j["url"], j["company"], j["title"])
            if sent: db.execute("UPDATE jobs SET status = 'applied' WHERE url = ?", (j["url"],))
    return added

def show(rows, *cols):
    for r in rows: print(" | ".join(str(r[c]) if r[c] is not None else "-" for c in cols))

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("import-profile").add_argument("file"); s.add_parser("profile"); s.add_parser("stats")
    x = s.add_parser("set"); x.add_argument("key"); x.add_argument("value")
    x = s.add_parser("answer"); x.add_argument("question"); x.add_argument("text")
    x = s.add_parser("fact"); y = x.add_subparsers(dest="what", required=True)
    z = y.add_parser("add"); z.add_argument("kind", choices=KINDS); z.add_argument("--title", required=True)
    for o in ("--org", "--start", "--end", "--detail"): z.add_argument(o)
    z.add_argument("--unconfirmed", action="store_true"); y.add_parser("delete").add_argument("id", type=int)
    z = y.add_parser("append"); z.add_argument("id", type=int); z.add_argument("--detail", required=True)
    s.add_parser("add-jobs").add_argument("file")
    x = s.add_parser("jobs"); x.add_argument("--status", choices=JOB_STATUS); x.add_argument("--min-score", type=int); x.add_argument("--search"); x.add_argument("--limit", type=int, default=40)
    x = s.add_parser("job"); x.add_argument("id", type=int); x.add_argument("--score", type=int); x.add_argument("--status", choices=JOB_STATUS); x.add_argument("--note"); x.add_argument("--description-file")
    s.add_parser("apps").add_argument("id", type=int, nargs="?")
    x = s.add_parser("app"); x.add_argument("id", type=int); x.add_argument("--status", choices=APP_STATUS, required=True); x.add_argument("--note")
    a = p.parse_args()
    with closing(connect()) as db, db:
        if a.cmd == "import-profile":
            d = json.loads(Path(a.file).read_text(encoding="utf-8"))
            for k, v in d.get("profile", {}).items(): put_profile(db, k, v)
            for f in d.get("facts", []): put_fact(db, f)
            for q, v in d.get("answers", {}).items(): put_answer(db, q, v)
            print("Saved.")
        elif a.cmd == "set": put_profile(db, a.key, a.value); print("Saved.")
        elif a.cmd == "answer": put_answer(db, a.question, a.text); print("Saved.")
        elif a.cmd == "fact":
            if a.what == "add": put_fact(db, dict(kind=a.kind, title=a.title, org=a.org, start=a.start, end=a.end, detail=a.detail, confirmed=not a.unconfirmed)); print("Saved.")
            elif a.what == "append": print("Saved." if db.execute("UPDATE facts SET detail = trim(detail || char(10) || ?, char(10)) WHERE id = ?", (a.detail, a.id)).rowcount else "No such fact.")
            else: print("Deleted." if db.execute("DELETE FROM facts WHERE id = ?", (a.id,)).rowcount else "No such fact.")
        elif a.cmd == "profile":
            print("# Profile"); show(db.execute("SELECT * FROM profile ORDER BY key"), "key", "value")
            for k in KINDS:
                rows = db.execute("SELECT * FROM facts WHERE kind = ? ORDER BY coalesce(start, '') DESC, id", (k,)).fetchall()
                if rows: print(f"\n# {k}")
                for r in rows:
                    dates = " - ".join(filter(None, (r["start"], r["end"])))
                    print(f"[{r['id']}] {r['title']}" + (f", {r['org']}" if r["org"] else "") + (f" ({dates})" if dates else "") + ("" if r["confirmed"] else "  NOT CONFIRMED, do not use"))
                    if r["detail"]: print("    " + r["detail"].replace("\n", "\n    "))
            print("\n# Approved form answers"); show(db.execute("SELECT * FROM answers ORDER BY question"), "question", "answer")
        elif a.cmd == "add-jobs":
            rows = json.loads(Path(a.file).read_text(encoding="utf-8")); n = add_jobs(db, rows); print(f"{n} new, {len(rows) - n} already known")
        elif a.cmd == "jobs":
            w, v = ["1"], []
            if a.status: w.append("status = ?"); v.append(a.status)
            if a.min_score is not None: w.append("score >= ?"); v.append(a.min_score)
            if a.search: w.append("(title || ' ' || company || ' ' || coalesce(location, '')) LIKE ?"); v.append(f"%{a.search}%")
            show(db.execute(f"SELECT * FROM jobs WHERE {' AND '.join(w)} ORDER BY score DESC NULLS LAST, posted DESC LIMIT ?", (*v, a.limit)), "id", "score", "status", "company", "title", "location", "experience", "url")
        elif a.cmd == "job":
            db.execute("UPDATE jobs SET score = coalesce(?, score), status = coalesce(?, status), note = coalesce(?, note) WHERE id = ?", (a.score, a.status, a.note, a.id))
            if a.description_file: db.execute("UPDATE jobs SET description = ? WHERE id = ?", (Path(a.description_file).read_text(encoding="utf-8"), a.id))
            for r in db.execute("SELECT * FROM jobs WHERE id = ?", (a.id,)): print(json.dumps(dict(r), ensure_ascii=False, indent=1))
        elif a.cmd == "apps" and a.id is None:
            show(db.execute("SELECT * FROM applications ORDER BY date DESC, id DESC"), "id", "date", "status", "company", "role", "link")
        elif a.cmd == "apps":
            for r in db.execute("SELECT * FROM applications WHERE id = ?", (a.id,)):
                print(json.dumps({**dict(r), "answers": json.loads(r["answers"]) if r["answers"] else None}, ensure_ascii=False, indent=1))
            show(db.execute("SELECT * FROM history WHERE application_id = ? ORDER BY id", (a.id,)), "date", "status", "note")
        elif a.cmd == "app":
            if not db.execute("UPDATE applications SET status = ? WHERE id = ?", (a.status, a.id)).rowcount: sys.exit("No such application.")
            db.execute("INSERT INTO history (application_id, date, status, note) VALUES (?,?,?,?)", (a.id, dt.date.today().isoformat(), a.status, a.note)); print("Saved.")
        elif a.cmd == "stats":
            for t in ("jobs", "applications"):
                print(t + ":", ", ".join(f"{r[0]} {r[1]}" for r in db.execute(f"SELECT status, count(*) FROM {t} GROUP BY 1 ORDER BY 2 DESC")) or "none")

if __name__ == "__main__":
    main()

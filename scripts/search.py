"""Search the job-hunt database by meaning and by keyword.

  S="uv run --no-project --with fastembed scripts/search.py"
  $S "sandboxing untrusted code" "event streaming"     the person's experience, projects and skills
  $S --file requirements.txt                           one job requirement per line
  $S --in jobs "agent infrastructure in Pune"          saved jobs

The language model (about 70 MB) is downloaded once to ~/.job-hunter/models and runs on this
computer; no text is sent anywhere. Without fastembed the search uses keywords only.
Unconfirmed facts are left out unless --unconfirmed is given. GAP means the person said they do
not have it. The number is similarity (0 to 1): a close match is a lead, not proof. Read the text
before claiming anything, since related is not the same as done.
"""
import argparse, hashlib, os, re, sqlite3, sys
from contextlib import closing
from pathlib import Path

import tracker

MODEL = "BAAI/bge-small-en-v1.5"
STOP = set("a an and are as at be by for from has have in is it of on or our that the this to we will with you your years experience strong good knowledge ability work working using other such including etc must plus building experience".split())

def load_model():
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    import warnings; warnings.filterwarnings("ignore", module="huggingface_hub")
    try: from fastembed import TextEmbedding
    except ImportError: return None
    return TextEmbedding(MODEL, cache_dir=str(tracker.home() / "models"))

def documents(db, where, unconfirmed):
    """(label, text to search) pairs; each sentence of a fact is searched on its own."""
    if where == "jobs":
        return [(f"job {r['id']} | {r['status']} | {r['company']} | {r['title']} | {r['location'] or '-'}", f"{r['title']} at {r['company']}, {r['location'] or ''}. {(r['description'] or '')[:1200]}")
                for r in db.execute("SELECT * FROM jobs WHERE status NOT IN ('skipped', 'closed')")]
    out = []
    for r in db.execute("SELECT * FROM facts WHERE kind != 'resume'"):
        if not r["confirmed"] and not unconfirmed: continue
        head = r["title"] + (f", {r['org']}" if r["org"] else "")
        tag = f"fact {r['id']} | " + ("GAP" if r["kind"] == "gap" else r["kind"]) + ("" if r["confirmed"] else " NOT CONFIRMED") + f" | {head}"
        lines = [] if r["kind"] == "gap" else [l.strip() for l in r["detail"].split("\n") if l.strip()]
        for l in lines:
            parts = [l] if r["kind"] == "skill" else [x for x in re.split(r"(?<=[.!?;])\s+", l) if len(x) > 15] or [l]
            out += [(f"{tag}: {l}", f"{r['title']}: {l}" if r["kind"] == "skill" else x) for x in parts]
        if not lines: out.append((tag, head))
    return out

def vectors(db, model, texts):
    """Embeddings for texts, reusing the ones stored in the database."""
    import numpy as np
    db.execute("CREATE TABLE IF NOT EXISTS vectors (hash TEXT PRIMARY KEY, vec BLOB NOT NULL)")
    keys = [hashlib.sha256(f"{MODEL}\n{t}".encode()).hexdigest() for t in texts]
    have = {r[0]: r[1] for r in db.execute("SELECT hash, vec FROM vectors")}
    todo = {k: t for k, t in zip(keys, texts) if k not in have}
    if len(todo) > 300: print(f"Indexing {len(todo)} new entries, one time only...", file=sys.stderr)
    for k, v in zip(todo, model.embed(list(todo.values()), batch_size=64)):
        have[k] = np.asarray(v, dtype=np.float32).tobytes()
        db.execute("INSERT OR REPLACE INTO vectors VALUES (?,?)", (k, have[k]))
    m = np.stack([np.frombuffer(have[k], dtype=np.float32) for k in keys])
    return m / np.linalg.norm(m, axis=1, keepdims=True)

def keyword_ranks(texts, query):
    words = [w for w in re.findall(r"[a-z0-9+#]+", query.lower()) if w not in STOP]
    if not words: return []
    with closing(sqlite3.connect(":memory:")) as m:
        m.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize = \"porter unicode61 tokenchars '+#'\")")
        m.executemany("INSERT INTO t (rowid, x) VALUES (?,?)", enumerate(texts))
        return [r[0] for r in m.execute("SELECT rowid FROM t WHERE t MATCH ? ORDER BY rank LIMIT 30", (" OR ".join(f'"{w}"' for w in words),))]

def search(db, queries, where="facts", limit=4, unconfirmed=False, model=None):
    docs = documents(db, where, unconfirmed)
    if not docs: return [(q, []) for q in queries]
    texts = [d[1] for d in docs]
    matrix = vectors(db, model, texts) if model else None
    out = []
    for q in queries:
        words, sims, score = keyword_ranks(texts, q), None, {}
        for n, i in enumerate(words): score[i] = score.get(i, 0) + (0.5 if model else 1) / (20 + n)
        if model:
            import numpy as np
            v = np.asarray(next(iter(model.query_embed(q))), dtype=np.float32); sims = matrix @ (v / np.linalg.norm(v))
            for n, i in enumerate(np.argsort(-sims)[:30]): score[int(i)] = score.get(int(i), 0) + 1 / (20 + n)
        best, seen = [], set()
        for i in sorted(score, key=score.get, reverse=True):
            if docs[i][0] in seen or ("| GAP |" in docs[i][0] and i not in words): continue   # a gap counts only when named
            seen.add(docs[i][0]); best.append(i)
            if len(best) == limit: break
        out.append((q, [(float(sims[i]) if model else None, i in words, docs[i][0]) for i in best]))
    return out

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("query", nargs="*"); p.add_argument("--file"); p.add_argument("--in", dest="where", choices=("facts", "jobs"), default="facts")
    p.add_argument("--limit", type=int); p.add_argument("--unconfirmed", action="store_true")
    a = p.parse_args()
    queries = a.query + ([l.strip() for l in Path(a.file).read_text(encoding="utf-8").splitlines() if l.strip()] if a.file else [])
    if not queries: p.error("give a query or --file")
    model = load_model()
    if not model: print("Keywords only: run with `--with fastembed` to search by meaning.\n")
    with closing(tracker.connect()) as db, db:
        for q, hits in search(db, queries, a.where, a.limit or (15 if a.where == "jobs" else 4), a.unconfirmed, model):
            print(f"## {q}")
            for sim, word, label in hits: print(f"  {'' if sim is None else f'{sim:.2f} '}{'+word ' if word else ''}{label}")
            if not hits: print("  nothing found")

if __name__ == "__main__":
    main()

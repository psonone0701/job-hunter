"""Fill a job application form in a visible browser window that stays open.

  uv run --with playwright fill_form.py open URL          open the form
  uv run --with playwright fill_form.py scan              list every question
  uv run --with playwright fill_form.py fill answers.json fill, then read back
  uv run --with playwright fill_form.py check             review table + review code
  uv run --with playwright fill_form.py submit --code X --company C --role R [--resume F]
  uv run --with playwright fill_form.py submit --auto --company C --role R [--resume F]
  uv run --with playwright fill_form.py code 12345678 --company C --role R [--resume F]
                          type the emailed code the person gave you, then send
  uv run --with playwright fill_form.py close

answers.json maps a key from `scan` to a value:
  text/select "Pune"   checkbox group ["A", "B"]   single box true   file "C:/cv.pdf"
A question marked SENSITIVE is filled only as {"value": ..., "approved": true},
which means the person gave or approved that answer themselves.

`fill` never submits. `submit` needs the code printed by `check`; the code stops
working if any answer changes, so what the person approved is what gets sent.
`submit --auto` needs no code. It works only if the person turned it on in settings.json
({"auto_submit": true, "auto_submit_daily_limit": 10}) and the form needs nothing from them.
Sign-ins, one-time codes and CAPTCHAs are left to the person in the same window.
Exit codes: 0 fine, 2 the person must do something, 1 error.
"""
import argparse, csv, datetime as dt, hashlib, json, os, re, shutil, subprocess, sys, time
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("JOB_HUNTER_HOME") or Path.home() / ".job-hunter")
PROFILE, STATE, LOG = HOME / "browser", HOME / "form_state.json", HOME / "applications.csv"
NEEDS_PERSON = 2

SENSITIVE = re.compile(
    r"gender|\bsex\b|pronoun|\brace\b|racial|ethnic|hispanic|latin[oax]|veteran|disab|neurodiver|orientation|"
    r"transgender|religio|\bcaste\b|marital|nationality|citizen|date of birth|\bage\b|age (range|group)|"
    r"salary|compensation|\bctc\b|\bpay\b|notice period|start date|how soon|sponsor|visa|work permit|authori[sz]|"
    r"legally|right to work|convict|criminal|felony|background check|non.?compete|employment agreement|restriction|"
    r"consent|\bagree\b|acknowledg|certify|declar|privacy|terms|accommodation|adjustments|relocat|"
    r"passport|aadhaar|\bpan\b|social security|\bssn\b|bank", re.I)

SCAN = r"""() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  const byIds = ids => clean((ids || '').split(/\s+/).map(i => (document.getElementById(i) || {}).innerText || '').join(' '));
  const wrapOf = e => e.closest('fieldset,[role=radiogroup],[class*=fieldEntry],[class*=field-entry],.application-question,.field-wrapper,.field,.form-group,.select__container');
  const heading = w => { if (!w) return ''; const h = w.querySelector('legend,.application-label,[class*=question-title],[class*=heading],label'); return clean(h && h.innerText); };
  const ownLabel = e => clean(e.labels && e.labels[0] && e.labels[0].innerText);
  const labelOf = e => byIds(e.getAttribute('aria-labelledby')) || ownLabel(e) || clean(e.getAttribute('aria-label')) || heading(wrapOf(e)) || clean(e.placeholder);
  const starred = (e, l) => !!(e.required || e.getAttribute('aria-required') === 'true' || /[*✱]\s*$/.test(l) ||
      (wrapOf(e) && wrapOf(e).querySelector('label[class*=required],legend[class*=required]')));
  document.querySelectorAll('[data-jh]').forEach(e => e.removeAttribute('data-jh'));
  const out = [], groups = new Map(), used = {}; let n = 0;
  const key = k => { k = k || 'field'; used[k] = (used[k] || 0) + 1; return used[k] > 1 ? k + '#' + used[k] : k; };
  const slug = l => clean(l).toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 50);
  const tag = e => { const t = 'f' + n++; e.setAttribute('data-jh', t); return t; };
  const err = e => { const i = e.getAttribute('aria-errormessage'); return e.getAttribute('aria-invalid') === 'true' ? (i && byIds(i)) || 'marked invalid' : ''; };

  for (const e of document.querySelectorAll('input,textarea,select,[role=group],[role=combobox]')) {
    const type = (e.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'password'].includes(type) || e.disabled) continue;
    if (e.getAttribute('role') === 'group') {
      const b = [...e.querySelectorAll('button[aria-pressed]')];
      if (b.length < 2 || !shown(e)) continue;
      const l = heading(wrapOf(e)) || byIds(e.getAttribute('aria-labelledby')), on = b.find(x => x.getAttribute('aria-pressed') === 'true');
      const inner = e.querySelector('input');
      out.push({key: key(inner && inner.name || slug(l)), kind: 'buttons', label: l, required: starred(e, l), value: on ? clean(on.innerText) : '',
        options: b.map(x => ({label: clean(x.innerText), tag: tag(x)})), error: ''});
      continue;
    }
    if (type === 'radio' || type === 'checkbox') {
      if (e.closest('[role=group]') && e.closest('[role=group]').querySelector('button[aria-pressed]')) continue;
      const lab = e.labels && e.labels[0];
      if (!shown(e) && !(lab && shown(lab))) continue;
      const w = wrapOf(e), many = w && w.querySelectorAll('input[type=' + type + ']').length > 1;
      const id = type === 'radio' ? 'r:' + e.name : many ? w : e;
      if (!groups.has(id)) {
        const l = type === 'radio' || many ? heading(w) : labelOf(e);
        const g = {key: key(type === 'radio' ? e.name : many ? slug(l) : e.name || e.id || slug(l)), kind: type === 'radio' ? 'radio' : many ? 'checkboxes' : 'checkbox',
          label: l, required: starred(e, l), value: [], options: [], error: ''};
        groups.set(id, g); out.push(g);
      }
      const g = groups.get(id), o = ownLabel(e) || clean(e.value);
      g.options.push({label: o, tag: tag(e)}); if (e.checked) g.value.push(o);
      continue;
    }
    if (type === 'file') {
      const w = e.closest('[role=group],.file-upload') || wrapOf(e);
      const l = byIds(w && w.getAttribute('aria-labelledby')) || heading(w) || labelOf(e);
      if (!e.id && !e.name && !l) { out.push({key: key('unlabelled_upload'), kind: 'file', label: 'Unlabelled upload (often a resume autofill box; leave it alone)', required: false, value: '', tag: tag(e), error: ''}); continue; }
      out.push({key: key(e.id || e.name || slug(l)), kind: 'file', label: l, required: starred(e, l) || !!(w && w.getAttribute('aria-required') === 'true'),
        value: [...e.files].map(f => f.name).join(', '), accept: e.accept, tag: tag(e), error: err(e)});
      continue;
    }
    if (e.getAttribute('role') === 'combobox' && e.tagName !== 'SELECT') {
      const c = e.closest('[class*=select__control]');
      if (!shown(c || e)) continue;
      const v = c ? [...c.querySelectorAll('[class*=single-value],[class*=multi-value__label]')].map(x => clean(x.innerText)).join('; ') : e.value || '';
      const l = labelOf(e);
      out.push({key: key(e.id || e.name || slug(l)), kind: 'combobox', label: l, required: starred(e, l), value: v, tag: tag(e), error: err(e)});
      continue;
    }
    if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName) || !shown(e) || e.getAttribute('aria-hidden') === 'true') continue;
    const l = labelOf(e), f = {key: key(e.id || e.name || slug(l)), kind: 'text', label: l, required: starred(e, l), value: e.value, tag: tag(e), error: err(e)};
    if (e.maxLength > 0) f.maxlength = e.maxLength;
    if (e.tagName === 'SELECT') { f.kind = 'select'; f.options = [...e.options].filter(o => o.value).map(o => ({label: clean(o.text)}));
      f.value = e.value ? clean(e.selectedOptions[0].text) : ''; }
    out.push(f);
  }
  return out;
}"""

BLOCKERS = r"""() => {
  const big = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 60 && r.height > 50 && r.top > -500 && s.visibility !== 'hidden' && s.opacity !== '0'; };
  const out = [];
  for (const f of document.querySelectorAll('iframe')) {
    const s = f.src || '';
    if (/recaptcha.*bframe|hcaptcha.*challenge|recaptcha.*anchor.*size=normal|challenges\.cloudflare/.test(s) && big(f)) out.push('CAPTCHA');
  }
  if ([...document.querySelectorAll('input[type=password]')].some(e => e.getBoundingClientRect().width > 1)) out.push('sign-in');
  if ([...document.querySelectorAll('input')].some(e => e.getBoundingClientRect().width > 1 &&
      /security.?(code|input)|one.?time|\botp\b|verification.?code/i.test([e.id, e.name, e.autocomplete, e.getAttribute('aria-label')].join(' ')))) out.push('one-time code');
  return [...new Set(out)];
}"""

THANKS = re.compile(r"thank you for (applying|your (application|interest))|application (has been |was )?(successfully )?(submitted|received)|"
                    r"(received|submitted) your application|successfully (applied|submitted)", re.I)


def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}

def save_state(s):
    HOME.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")

def norm(s):
    return re.sub(r"\s+", " ", str(s)).strip().casefold()

def port():
    """Port of our own browser window, or None. It listens on this computer only."""
    try:
        n = int((PROFILE / "DevToolsActivePort").read_text().split()[0])
        urllib.request.urlopen(f"http://127.0.0.1:{n}/json/version", timeout=2).read()
        return n
    except (OSError, ValueError, IndexError):
        return None

def find_browser():
    env = os.environ.get
    spots = [Path(env(v, "")) / p for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA") if env(v)
             for p in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")]
    spots += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
              Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    for s in spots:
        if s.exists(): return str(s)
    for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        if shutil.which(n): return shutil.which(n)
    sys.exit("No Chrome or Edge found.")

def start_browser(headless):
    if port(): return
    PROFILE.mkdir(parents=True, exist_ok=True)
    (PROFILE / "DevToolsActivePort").unlink(missing_ok=True)
    args = [find_browser(), "--remote-debugging-port=0", f"--user-data-dir={PROFILE}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1200,950"] + (["--headless=new"] if headless else []) + ["about:blank"]
    kw = {"creationflags": 0x00000208} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    for _ in range(60):
        if port(): return
        time.sleep(0.25)
    sys.exit("The browser did not start.")

def current_page(pw):
    if not port(): sys.exit("The form window is not open. Run `open URL` first.")
    ctx = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port()}").contexts[0]
    want = load_state().get("url", "")
    pages = [p for p in ctx.pages if not p.url.startswith(("devtools:", "chrome-extension:"))]
    if not pages: sys.exit("The form tab was closed. Run `open URL` again.")
    return next((p for p in reversed(pages) if p.url == want), pages[-1])

def scan(page):
    """(frame, fields) for the frame that holds the form; embedded forms live in iframes."""
    best = (page.main_frame, [])
    for f in page.frames:
        try: got = f.evaluate(SCAN)
        except Exception: continue
        if len(got) > len(best[1]): best = (f, got)
    attached = load_state().get("attached", {})
    fields = best[1]
    body = best[0].evaluate("() => document.body.innerText")
    for x in fields:
        x["label"] = re.sub(r"\s*[*✱]\s*$", "", x["label"])
        x["sensitive"] = bool(SENSITIVE.search(x["label"] + " " + x["key"] + " " + " ".join(o["label"] for o in x.get("options", [])[:12])))
    # Some sites swap the upload box for the file name once a file is attached.
    for k, name in attached.items():
        have = next((x for x in fields if x["key"] == k), None)
        if name in body:
            if have: have["value"] = have["value"] or name
            else: fields.append(dict(key=k, kind="file", label=k, required=False, value=name, error="", sensitive=False))
    return best[0], fields

def blockers(page):
    out = []
    for f in page.frames:
        try: out += f.evaluate(BLOCKERS)
        except Exception: pass
    return sorted(set(out))

def wait_for_form(page, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        frame, fields = scan(page)
        if len(fields) >= 3: return frame, fields
        page.wait_for_timeout(500)
    return scan(page)

def at(frame, tag): return frame.locator(f'[data-jh="{tag}"]')

def pick_option(page, frame, field, want):
    """Choose from a searchable dropdown. Only an exact or single clear match is clicked."""
    box = at(frame, field["tag"])
    box.click(force=True); box.fill("")
    owner = box.get_attribute("aria-controls") or ""
    opts = frame.locator(f'[id="{owner}"] [role=option]') if owner else frame.locator("[role=option]:visible")
    if not opts.count(): opts = frame.locator("[role=option]:visible")
    texts = []
    for typed in (False, True):
        if typed: box.press_sequentially(str(want), delay=25)
        end, last = time.time() + (5 if typed else 1), None
        while time.time() < end:
            page.wait_for_timeout(300)
            texts = [re.sub(r"\s+", " ", t).strip() for t in opts.all_inner_texts()]
            hits = [i for i, t in enumerate(texts) if norm(t) == norm(want)]
            if not hits and typed and texts and texts == last:
                hits = [i for i, t in enumerate(texts) if norm(t).startswith(norm(want))]
                if len(hits) != 1: hits = []
                if not hits: break
            if hits:
                opts.nth(hits[0]).click(); return None
            last = texts
    box.press("Escape")
    return f"no single match for {want!r}; choices shown: {texts[:12]}"

def fill_one(page, frame, x, v):
    kind = x["kind"]
    if kind == "text":
        if x.get("maxlength") and len(str(v)) > x["maxlength"]: return f"too long: {len(str(v))} characters, limit {x['maxlength']}"
        at(frame, x["tag"]).fill(str(v)); at(frame, x["tag"]).blur()
    elif kind == "select":
        hit = [o["label"] for o in x["options"] if norm(o["label"]) == norm(v)]
        if not hit: return f"not an option; choices: {[o['label'] for o in x['options']][:15]}"
        at(frame, x["tag"]).select_option(label=hit[0])
    elif kind == "combobox":
        for one in v if isinstance(v, list) else [v]:
            bad = pick_option(page, frame, x, one)
            if bad: return bad
    elif kind == "file":
        p = Path(v).expanduser()
        if not p.is_file(): return f"file not found: {p}"
        at(frame, x["tag"]).set_input_files(str(p))
        s = load_state(); s.setdefault("attached", {})[x["key"]] = p.name; save_state(s)
        page.wait_for_timeout(2500)
    elif kind in ("radio", "checkboxes", "buttons", "checkbox"):
        labels = [o["label"] for o in x["options"]]
        want = ([labels[0]] if v else []) if kind == "checkbox" and isinstance(v, bool) else v if isinstance(v, list) else [v]
        miss = [w for w in want if norm(w) not in map(norm, labels)]
        if miss: return f"not an option: {miss}; choices: {labels}"
        for o in x["options"]:
            on, el = norm(o["label"]) in map(norm, want), at(frame, o["tag"])
            if kind == "buttons":
                if on and el.get_attribute("aria-pressed") != "true": el.click()
            elif kind == "radio":
                if on: el.check(force=True)
            elif el.is_checked() != on: el.set_checked(on, force=True)
    return None

def matches(x, v):
    if x["kind"] == "file": return Path(v).name in x["value"]
    if x["kind"] == "checkbox" and isinstance(v, bool): return bool(x["value"]) == v
    got = x["value"] if isinstance(x["value"], list) else [x["value"]]
    want = v if isinstance(v, list) else [v]
    if x["kind"] == "combobox": return bool(got[0]) and all(norm(w) in norm("; ".join(got)) or norm(got[0]) in norm(w) for w in want)  # "India +91" may show as "+91"
    if re.search("phone|tel", x["key"], re.I): return re.sub(r"\D", "", str(v))[-9:] in re.sub(r"\D", "", got[0])
    return sorted(map(norm, got)) == sorted(map(norm, want))

def code_for(page, fields):
    data = [page.url.split("#")[0]] + [[x["key"], x["value"]] for x in fields]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:10]

def empty(x): return x["value"] in ("", [])

def report_blockers(page):
    b = blockers(page)
    if b: print("NEEDS THE PERSON:", ", ".join(b), "- finish it in the open window, then run the command again.")
    return bool(b)

def cmd_open(pw, a):
    start_browser(a.headless)
    ctx = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port()}").contexts[0]
    page = ctx.new_page()
    page.goto(a.url, wait_until="domcontentloaded", timeout=45000)
    for old in [p for p in ctx.pages if p != page and p.url == page.url]: old.close()   # a stale tab of the same form
    save_state({"url": page.url, "asked": a.url, "attached": {}})
    _, fields = wait_for_form(page, 8)
    if len(fields) < 3:   # job page with the form behind a button
        for f in page.frames:
            b = f.get_by_role("button", name=re.compile(r"^\W*(start application|apply( now| for this job| to this job)?)\W*$", re.I))
            b = b if b.count() else f.get_by_role("link", name=re.compile(r"^\W*(start application|apply( now| for this job| to this job)?)\W*$", re.I))
            if b.count():
                b.last.click(); break
        page.wait_for_timeout(1500)
        page = ctx.pages[-1]
        _, fields = wait_for_form(page)
    page.bring_to_front()
    s = load_state(); s["url"] = page.url; save_state(s)
    print(f"{page.title()}\n{page.url}\n{len(fields)} questions found")
    if report_blockers(page): return NEEDS_PERSON
    if len(fields) < 3: print("No form found. Look at the window: the job may be closed or use another site."); return NEEDS_PERSON

def cmd_scan(pw, a):
    page = current_page(pw); _, fields = wait_for_form(page, 5)
    for x in fields:
        x.pop("tag", None)
        if "options" in x: x["options"] = [o["label"] for o in x["options"]]
        flags = " ".join(w for w, on in (("REQUIRED", x["required"]), ("SENSITIVE", x["sensitive"])) if on)
        print(f"{x['key']} [{x['kind']}] {flags}\n    {x['label']}" + (f"\n    options: {x['options'][:40]}" if x.get("options") else "") + (f"\n    now: {x['value']}" if not empty(x) else ""))
    if a.out: Path(a.out).write_text(json.dumps(fields, ensure_ascii=False, indent=1), encoding="utf-8")
    if report_blockers(page): return NEEDS_PERSON

def cmd_fill(pw, a):
    answers = json.loads(Path(a.answers).read_text(encoding="utf-8"))
    page = current_page(pw); frame, fields = wait_for_form(page, 5)
    known, bad, done = {x["key"] for x in fields}, [], {}
    bad += [f"{k}: no such question on this form" for k in answers if k not in known]
    # Files first: some sites fill in other boxes from the resume, and our answers must win.
    order = sorted((k for k in answers if k in known), key=lambda k: next(x["kind"] for x in fields if x["key"] == k) != "file")
    for k in order:
        frame, fields = scan(page)   # the page may have redrawn itself
        x = next((x for x in fields if x["key"] == k), None)
        v, ok = answers[k], False
        if isinstance(v, dict): v, ok = v.get("value"), v.get("approved") is True
        if v is None or v == "": continue
        if not x: bad.append(f"{k}: disappeared from the form"); continue
        if x["sensitive"] and not ok: bad.append(f"{k}: SENSITIVE, ask the person first ({x['label'][:80]})"); continue
        if x["kind"] == "file" and "tag" not in x: done[k] = v; continue
        try: why = fill_one(page, frame, x, v)
        except Exception as e: why = f"{type(e).__name__}: {str(e).splitlines()[0][:150]}"
        if why: bad.append(f"{k}: {why}")
        else: done[k] = v
    page.wait_for_timeout(500)
    _, fields = scan(page); now = {x["key"]: x for x in fields}
    for k, v in done.items():
        if k not in now or not matches(now[k], v): bad.append(f"{k}: read back as {now.get(k, {}).get('value')!r}, wanted {v!r}")
    s = load_state()
    s["approved"] = sorted(set(s.get("approved", [])) | {k for k in done if isinstance(answers[k], dict) and answers[k].get("approved") is True})
    s["fill_code"] = None if bad else code_for(page, fields)
    save_state(s)
    print(f"{len(answers) - len({b.split(':')[0] for b in bad})} of {len(answers)} answers filled and confirmed")
    for b in bad: print("  PROBLEM", b)
    blocked = report_blockers(page)
    return NEEDS_PERSON if blocked or bad else 0

def cmd_check(pw, a):
    page = current_page(pw); _, fields = wait_for_form(page, 5)
    for x in fields:
        v = "; ".join(x["value"]) if isinstance(x["value"], list) else x["value"]
        print(f"{'*' if x['required'] else ' '} {x['label'][:110]}: {v or '(empty)'}" + (f"   ERROR: {x['error']}" if x["error"] else ""))
    page.screenshot(path=str(HOME / "form.png"), full_page=True)
    print("Screenshot:", HOME / "form.png")
    missing = [x["label"] or x["key"] for x in fields if x["required"] and empty(x)]
    if missing: print("STILL REQUIRED:", *missing, sep="\n  ")
    blocked = report_blockers(page)
    if missing or blocked: return NEEDS_PERSON
    print("Review code:", code_for(page, fields), "- use it only after the person says yes to exactly these answers.")

def already_logged(url, a):
    if not LOG.exists(): return None
    with LOG.open(encoding="utf-8", newline="") as f:
        return next((r for r in csv.DictReader(f) if (r.get("link") == url or (norm(r.get("company")), norm(r.get("role"))) == (norm(a.company), norm(a.role))) and r.get("status") in ("submitted", "uncertain")), None)

def auto_problems(page, fields, s):
    """Reasons this form may not be sent without asking the person."""
    f = HOME / "settings.json"
    conf = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if conf.get("auto_submit") is not True: return ["auto-submit is off in settings.json"]
    out, today = [], 0
    if LOG.exists():
        with LOG.open(encoding="utf-8", newline="") as h:
            today = sum(r.get("date") == dt.date.today().isoformat() for r in csv.DictReader(h))
    if today >= conf.get("auto_submit_daily_limit", 10): out.append(f"daily limit reached ({today} sent today)")
    if not s.get("fill_code") or s["fill_code"] != code_for(page, fields): out.append("the last fill had problems, or the form changed since")
    out += [f"required and empty: {x['label'] or x['key']}" for x in fields if x["required"] and empty(x)]
    out += [f"site error on {x['label']}: {x['error']}" for x in fields if x["error"]]
    out += [f"sensitive and not approved: {x['label']}" for x in fields if x["sensitive"] and not empty(x) and x["key"] not in s.get("approved", [])]
    if not s.get("attached"): out.append("no resume attached")
    return out + [f"needs the person: {b}" for b in blockers(page)]

def log(a, url, status):
    new = not LOG.exists()
    with LOG.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new: w.writerow(["date", "company", "role", "link", "resume", "status"])
        w.writerow([dt.date.today().isoformat(), a.company, a.role, url, a.resume or "", status])

def cmd_submit(pw, a):
    page = current_page(pw); frame, fields = scan(page)
    s = load_state(); url = s.get("asked") or page.url
    if a.finish:
        if not s.get("clicked"): sys.exit("Nothing was submitted yet, so there is nothing to finish.")
    else:
        old = already_logged(url, a)
        if old: sys.exit(f"Already {old['status']} on {old['date']}. Not sending twice.")
        if s.get("clicked"): sys.exit("Submit was already clicked for this form. Look at the window, then use --finish.")
        if a.auto:
            why = auto_problems(page, fields, s)
            if why: print("NOT SENT, ask the person:", *why, sep="\n  "); return NEEDS_PERSON
        elif not a.code or a.code != code_for(page, fields): sys.exit("The review code does not match the form as it is now. Run `check`, show the person, and ask again.")
        if any(x["required"] and empty(x) for x in fields): sys.exit("Required questions are still empty.")
        b = frame.get_by_role("button", name=re.compile(r"^\W*(submit|send)( my| your)?( application)?\W*$", re.I))
        if b.count() != 1: sys.exit(f"Found {b.count()} submit buttons, expected 1. Let the person press it.")
        if THANKS.search(frame.evaluate("() => document.body.innerText")): s["ambiguous"] = True
        s["clicked"] = True; save_state(s)
        b.click()
    end = time.time() + 20
    while time.time() < end:
        page.wait_for_timeout(700)
        text = ""
        for f in page.frames:
            try: text += f.evaluate("() => document.body ? document.body.innerText : ''") + "\n"
            except Exception: pass
        gone = len(scan(page)[1]) < 3
        if THANKS.search(text) and gone and not s.get("ambiguous"):
            shot = HOME / f"submitted_{dt.datetime.now():%Y%m%d_%H%M%S}.png"; page.screenshot(path=str(shot))
            log(a, url, "submitted"); print("SUBMITTED. The site confirmed it. Screenshot:", shot); return 0
        if blockers(page):
            report_blockers(page); print("Then run: submit --finish --company ... --role ..."); return NEEDS_PERSON
    errors = [f"{x['label'][:80]}: {x['error']}" for x in scan(page)[1] if x["error"]]
    if errors:
        s["clicked"] = False; save_state(s)
        print("NOT SENT. The site reported:", *errors, sep="\n  "); return NEEDS_PERSON
    log(a, url, "uncertain")
    print("UNCERTAIN: no confirmation appeared. Logged as uncertain. The person should check the window and their email before any retry.")
    return NEEDS_PERSON

def cmd_code(pw, a):
    """Greenhouse emails a code after Submit is pressed; the person reads it out and we type it."""
    page = current_page(pw); s = load_state()
    if not s.get("clicked"): sys.exit("No submission is waiting for a code.")
    for fr in page.frames:
        boxes = fr.locator('input[id^="security-input"]')
        if boxes.count(): break
    else: sys.exit("No code boxes found. Let the person type it in the window, then use submit --finish.")
    if boxes.count() != len(a.value): sys.exit(f"The site wants {boxes.count()} characters, got {len(a.value)}.")
    for i, c in enumerate(a.value): boxes.nth(i).fill(c)
    page.wait_for_timeout(800)
    b = fr.get_by_role("button", name=re.compile(r"^\W*submit( application)?\W*$", re.I))
    if b.count() != 1 or not b.is_enabled(): sys.exit("The submit button is not ready. Look at the window.")
    b.click(); page.wait_for_timeout(4000)
    a.finish = True
    return cmd_submit(pw, a)

def cmd_close(pw, a):
    if port():
        b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port()}")
        b.new_browser_cdp_session().send("Browser.close")
    print("Closed.")

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    o = s.add_parser("open"); o.add_argument("url"); o.add_argument("--headless", action="store_true", help="for tests only")
    s.add_parser("scan").add_argument("--out")
    s.add_parser("fill").add_argument("answers")
    s.add_parser("check"); s.add_parser("close")
    u = s.add_parser("submit")
    u.add_argument("--code"); u.add_argument("--company", required=True); u.add_argument("--role", required=True); u.add_argument("--resume")
    u.add_argument("--auto", action="store_true", help="send without a review code, if the person turned this on and nothing is needed from them")
    u.add_argument("--finish", action="store_true", help="after the person cleared a CAPTCHA or code: only look for the confirmation")
    c = s.add_parser("code"); c.add_argument("value"); c.add_argument("--company", required=True); c.add_argument("--role", required=True); c.add_argument("--resume")
    a = p.parse_args()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        sys.exit(globals()["cmd_" + a.cmd](pw, a) or 0)

if __name__ == "__main__":
    main()

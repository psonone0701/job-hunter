"""Render a resume JSON file to a one-column, text-based PDF using installed Edge or Chrome.

  uv run --with playwright --with pymupdf render_resume.py resume.json out.pdf

Prints the page count and writes out.png so the result can be checked by eye.
JSON: name, headline, contact[[text, url|null]], sections[{title, and one of:
  text | skills[[label, value]] | items[{role, org, dates, note, bullets[]}]}]
"""
import html, json, sys
from pathlib import Path

CSS = """@page{size:A4;margin:10mm 13mm}*{box-sizing:border-box}
body{font:8.9pt/1.36 Arial,'Liberation Sans',sans-serif;color:#1a1a1a;margin:0}
h1{font-size:20.6pt;text-align:center;margin:0;line-height:1.2;text-transform:uppercase}
.head{color:#1f4e9c;font-weight:700;text-align:center;font-size:9.6pt;margin:3pt 0;text-transform:uppercase;letter-spacing:.3pt}
.contact{text-align:center;color:#555;border-bottom:1.2pt solid #555;padding-bottom:5pt}
a{color:#1f4e9c;text-decoration:none}
h2{font-size:9.6pt;text-transform:uppercase;letter-spacing:.4pt;border-bottom:.8pt solid #8fa6c8;margin:7pt 0 3pt;padding-bottom:2pt;break-after:avoid}
p{margin:0}.sk{display:grid;grid-template-columns:104pt 1fr}.sk b{padding-right:6pt}
.row{display:flex;justify-content:space-between;margin-top:3pt;break-after:avoid}.row i,.note{color:#555;font-style:italic}
.org{color:#1f4e9c}ul{margin:1pt 0 0;padding-left:13pt}li{margin-bottom:1.4pt;break-inside:avoid}"""

def build(d):
    e = html.escape
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><title>{e(d['name'])} Resume</title><style>{CSS}</style>",
           f"<h1>{e(d['name'])}</h1><div class=head>{e(d['headline'])}</div><div class=contact>",
           " | ".join(f'<a href="{e(u)}">{e(t)}</a>' if u else e(t) for t, u in d["contact"]), "</div>"]
    for s in d["sections"]:
        out.append(f"<h2>{e(s['title'])}</h2>")
        if "text" in s: out.append(f"<p>{e(s['text'])}</p>")
        for k, v in s.get("skills", []): out.append(f"<div class=sk><b>{e(k)}</b><span>{e(v)}</span></div>")
        for i in s.get("items", []):
            org = f" | <span class=org>{e(i['org'])}</span>" if i.get("org") else ""
            out.append(f"<div class=row><b>{e(i['role'])}{org}</b><i>{e(i.get('dates', ''))}</i></div>")
            if i.get("note"): out.append(f"<div class=note>{e(i['note'])}</div>")
            if i.get("bullets"): out.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in i["bullets"]) + "</ul>")
    return "".join(out)

def main():
    import pymupdf
    from playwright.sync_api import sync_playwright
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    if dst.exists() and "--force" not in sys.argv: sys.exit(f"{dst} exists; pass --force to replace it")
    dst.parent.mkdir(parents=True, exist_ok=True)
    page_html = build(json.loads(src.read_text(encoding="utf-8")))
    with sync_playwright() as p:
        for channel in ("msedge", "chrome", None):
            try: b = p.chromium.launch(channel=channel); break
            except Exception as err: last = err
        else: sys.exit(f"No Edge, Chrome or Playwright Chromium found: {last}")
        pg = b.new_page(); pg.set_content(page_html)
        pg.pdf(path=str(dst), prefer_css_page_size=True, print_background=True); b.close()
    d = pymupdf.open(dst); print(f"{dst}: {len(d)} page(s)")
    for n, pg in enumerate(d): pg.get_pixmap(dpi=90).save(str(dst.with_suffix("")) + (f"_{n+1}" if n else "") + ".png")

if __name__ == "__main__": main()

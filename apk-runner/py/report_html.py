"""report.html: one page with the counts, every result and the screenshots, next to report.txt and report.json.

Both backends call write(out_dir) after they wrote report.json. The page reads only report.json and the PNG files in
the folder, links images by relative path (the folder can be zipped, uploaded as an artifact or opened locally) and
needs no network. Hebrew and other right-to-left text shows the right way (dir=auto on every text).
"""
import html, json, os

STYLE = """
body{font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
header{background:#fff;border-bottom:1px solid #e2e5ea;padding:16px 20px}
h1{font-size:18px;margin:0 0 4px} .meta{color:#5b6475;font-size:13px}
.counts{display:flex;gap:10px;margin-top:12px;flex-wrap:wrap}
.c{border-radius:8px;padding:6px 12px;font-weight:600;background:#eef0f4}
.PASS{color:#11703a}.FAIL{color:#b42318}.WARN{color:#9a6700}.SKIP{color:#5b6475}
.c.PASS{background:#e6f4ea}.c.FAIL{background:#fdecea}.c.WARN{background:#fff4d6}
main{padding:12px 20px;max-width:1100px}
.r{background:#fff;border:1px solid #e2e5ea;border-radius:8px;margin:8px 0;padding:10px 12px}
.r summary{cursor:pointer;list-style:none;display:flex;gap:10px;align-items:baseline}
.st{font-weight:700;min-width:44px} .cat{color:#5b6475;font-size:12px}
pre{white-space:pre-wrap;word-break:break-word;background:#f6f7f9;border-radius:6px;padding:8px;font-size:12px;margin:8px 0 0}
.shots{display:flex;flex-wrap:wrap;gap:10px;margin-top:8px}
figure{margin:0;width:180px} figure img{width:180px;border:1px solid #e2e5ea;border-radius:6px;background:#fff}
figcaption{font-size:11px;color:#5b6475;word-break:break-all}
h2{font-size:15px;margin:22px 0 6px} .nt{color:#5b6475;font-size:12px}
"""


def _esc(s):
    return html.escape(str(s if s is not None else ""))


def _detail(r):
    parts = []
    for k in ("detail", "message", "stack"):
        if r.get(k): parts.append(str(r[k]))
    for n in r.get("notes") or []: parts.append("NOTE: " + str(n))
    for k in ("started_activities", "started_services", "toasts"):
        if r.get(k): parts.append(f"{k}: {r[k]}")
    return "\n".join(parts)[:6000]


def _shots_of(r, out):
    s = r.get("screenshot")
    if s and os.path.exists(s): return [os.path.relpath(s, out)]
    if s and os.path.exists(os.path.join(out, s)): return [s]
    return []


def _video(rep, out):
    """--video: the real recording (emulator) or the slideshow of screenshots, labelled as what it is"""
    v = rep.get("video") or {}
    p = v.get("path")
    if not v.get("ok") or not p or not os.path.exists(os.path.join(out, p)): return ""
    what = ("Screen recording of the device (real, Android's screenrecord)" if v.get("kind") == "recording"
            else "Slideshow of this run's screenshots (NOT a screen recording)")
    media = (f"<img src='{_esc(p)}' style='max-width:360px'>" if p.endswith(".gif")
             else f"<video controls preload=metadata src='{_esc(p)}' style='max-width:360px;width:100%'></video>")
    fast = v.get("fast")
    if fast and os.path.exists(os.path.join(out, fast)):
        media = (f"<p>Sped up {_esc(v.get('speedup'))}x (time-lapse of the same recording, nothing cut):</p>"
                 f"<video controls preload=metadata src='{_esc(fast)}' style='max-width:360px;width:100%'></video>"
                 f"<p>Real time:</p>{media}")
    return f"<h2>Video</h2><p>{_esc(what)}. {_esc(v.get('detail'))}</p>{media}"


def write(out):
    try:
        rep = json.load(open(os.path.join(out, "report.json"), encoding="utf-8"))
    except Exception:
        return None
    res = rep.get("results", [])
    s = rep.get("summary", {})
    used = set()
    rows = []
    for r in res:
        st = r.get("status", "?")
        shots = _shots_of(r, out); used.update(shots)
        det = _detail(r)
        body = (f"<pre dir=auto>{_esc(det)}</pre>" if det else "") + (
            "<div class=shots>" + "".join(f"<figure><a href='{_esc(p)}'><img loading=lazy src='{_esc(p)}'></a>"
                                          f"<figcaption>{_esc(os.path.basename(p))}</figcaption></figure>" for p in shots) + "</div>" if shots else "")
        cat = f"<span class=cat>{_esc(r.get('category'))}</span>" if r.get("category") and st != "PASS" else ""
        head = f"<summary><span class='st {st}'>{_esc(st)}</span><span dir=auto>{_esc(r.get('name'))}</span>{cat}</summary>"
        rows.append(f"<details class=r {'open' if st in ('FAIL', 'WARN') else ''}>{head}{body}</details>" if body
                    else f"<div class=r>{head}</div>")
    # every other screenshot in the folder (Robolectric's screens/, the emulator's screen.png and screens/)
    rest = []
    for d in ("", "screens"):
        p = os.path.join(out, d)
        if os.path.isdir(p):
            rest += [os.path.join(d, f) if d else f for f in sorted(os.listdir(p)) if f.endswith(".png")]
    rest = [p for p in rest if p not in used]
    gallery = ("<h2>Screenshots</h2><div class=shots>" + "".join(
        f"<figure><a href='{_esc(p)}'><img loading=lazy src='{_esc(p)}'></a><figcaption>{_esc(p)}</figcaption></figure>"
        for p in rest) + "</div>") if rest else ""
    counts = "".join(f"<span class='c {k.upper()}'>{k}: {s.get(k, 0)}</span>" for k in ("pass", "fail", "warn", "skip") if k in s)
    meta = " · ".join(_esc(x) for x in (rep.get("mode"), f"API {rep['api']}" if rep.get("api") else None,
                                        f"locale {rep['locale']}" if rep.get("locale") else None,
                                        f"apkrun {rep.get('tool_version')}") if x)
    nt = rep.get("not_tested") or []
    page = (f"<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>apkrun: {_esc(os.path.basename(rep.get('apk', '')))}</title><style>{STYLE}</style></head><body>"
            f"<header><h1 dir=auto>{_esc(os.path.basename(rep.get('apk', '')))}</h1>"
            f"<div class=meta>{_esc(rep.get('package'))} · {meta}</div><div class=counts>{counts}</div></header>"
            f"<main>{_video(rep, out)}{''.join(rows)}{gallery}"
            + (f"<h2>Not tested by this tool</h2><p class=nt>{_esc('; '.join(nt))}</p>" if nt else "")
            + "</main></body></html>")
    p = os.path.join(out, "report.html")
    open(p, "w", encoding="utf-8").write(page)
    return p

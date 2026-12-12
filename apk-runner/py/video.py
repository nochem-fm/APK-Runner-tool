"""Videos of a run, for the person who asked for the test (`--video`).

Two kinds, and the report always says which one the user got:
  recording   (emulator) a real screen recording made by Android's own `screenrecord` while the tool used the app:
              what was on the device's screen, in time order. Software rendering: frames can be few and jumpy.
  slideshow   (Robolectric, or the emulator when the recording failed) the screenshots the run really took, one after
              another, each with a caption of what was tapped and what happened. NOT a recording: every frame says so.

Nothing here draws a screen the app did not draw: every frame of either kind comes from the app under test.
ffmpeg makes the MP4 (H.264, plays on phones). Without ffmpeg the slideshow is an animated GIF (needs Pillow);
without both there is no video and the report says why. Stdlib + optional Pillow + optional ffmpeg.
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile

W, H, BAR = 720, 1280, 190          # slideshow frame: the screen fits W x H, caption bar of BAR px below
SECONDS = float(os.environ.get("APKRUN_SLIDE_SECONDS", "2.5"))
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
         "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "C:/Windows/Fonts/arial.ttf"]
SLIDESHOW_NOTE = "screenshots of this run one after another, NOT a screen recording"


def log(*a): print(*a, file=sys.stderr, flush=True)


def ffmpeg():
    return shutil.which(os.environ.get("APKRUN_FFMPEG", "ffmpeg"))


def _run(cmd, timeout=600):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, str(e)


# ------------------------------------------------------------------ right-to-left captions
_RTL = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
_LTR = re.compile(r"[A-Za-z0-9\u00c0-\u024f\u0400-\u04ff]")


def visual(text):
    """Logical -> visual order for one line, enough for captions that mix Hebrew/Arabic with English and numbers
    (fonts are opened with Pillow's basic layout, which draws characters left to right, the same on every machine;
    libraqm without fribidi does not reorder either). Runs of RTL letters are reversed;
    in an RTL line (first strong letter RTL) the order of the runs is reversed too. Uses python-bidi when present."""
    try:
        from bidi.algorithm import get_display
        return get_display(text)
    except Exception:
        pass
    if not _RTL.search(text): return text
    t = ["R" if _RTL.match(c) else "L" if _LTR.match(c) else "N" for c in text]
    base = next((x for x in t if x != "N"), "L")
    for i in range(len(t)):   # neutrals between two letters of one direction take it; anywhere else the line's direction
        if t[i] == "N":
            j = i
            while j < len(t) and t[j] == "N": j += 1
            prev = next((t[k] for k in range(i - 1, -1, -1) if t[k] != "N"), base)
            nxt = t[j] if j < len(t) else base
            for k in range(i, j): t[k] = prev if prev == nxt else base
    runs = []
    for c, d in zip(text, t):
        if runs and runs[-1][1] == d: runs[-1][0].append(c)
        else: runs.append(([c], d))
    mirror = str.maketrans("()[]{}<>", ")(][}{><")
    out = ["".join(cs[::-1]).translate(mirror) if d == "R" else "".join(cs) for cs, d in runs]
    return "".join(reversed(out)) if base == "R" else "".join(out)


def _font(size):
    from PIL import ImageFont
    for f in FONTS:
        if os.path.exists(f):
            try: return ImageFont.truetype(f, size, layout_engine=ImageFont.Layout.BASIC)
            except Exception: pass
    try: return ImageFont.load_default(size)
    except Exception: return ImageFont.load_default()


def _wrap(draw, text, font, width, max_lines):
    lines, line = [], ""
    for word in text.split():
        t = (line + " " + word).strip()
        if draw.textlength(t, font=font) <= width or not line: line = t
        else: lines.append(line); line = word
        if len(lines) == max_lines: break
    if line and len(lines) < max_lines: lines.append(line)
    if len(lines) == max_lines and " ".join(lines) != " ".join(text.split()):
        while lines[-1] and draw.textlength(lines[-1] + "...", font=font) > width: lines[-1] = lines[-1][:-1]
        lines[-1] += "..."
    return lines


def render_frame(png, caption, idx, total, dest, status=None):
    """One slideshow frame: the real screenshot fitted into W x H on a dark background, a caption bar below it."""
    from PIL import Image, ImageDraw
    canvas = Image.new("RGB", (W, H + BAR), (24, 26, 31))
    try:
        im = Image.open(png).convert("RGB")
        s = min(W / im.width, H / im.height)
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
    except Exception as e:
        ImageDraw.Draw(canvas).text((20, H // 2), f"could not read {os.path.basename(png)}: {e}", fill=(230, 230, 230), font=_font(20))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, H, W, H + BAR], fill=(255, 255, 255))
    color = {"FAIL": (180, 35, 24), "WARN": (154, 103, 0)}.get(status, (17, 112, 58))
    small, big = _font(19), _font(25)
    d.text((16, H + 10), f"{idx}/{total}  ·  apkrun: screenshots in order, NOT a screen recording", fill=(91, 100, 117), font=small)
    y = H + 42
    for ln in _wrap(d, caption, big, W - 32, 4):
        d.text((16, y), visual(ln), fill=color if y == H + 42 else (29, 35, 48), font=big); y += 34
    canvas.save(dest)


def slideshow(frames, dest_mp4, seconds=SECONDS):
    """frames: [(png, caption, status)] in the order the run took them. Writes dest_mp4 (or a .gif next to it without
    ffmpeg). Returns {"ok", "path", "kind": "slideshow", "frames", "detail"}."""
    frames = [f for f in frames if f[0] and os.path.exists(f[0])]
    res = {"ok": False, "path": None, "kind": "slideshow", "frames": len(frames), "detail": ""}
    if not frames:
        res["detail"] = "no screenshots to make a video from"; return res
    try:
        import PIL  # noqa: F401
    except Exception:
        PIL = None
    ff = ffmpeg()
    tmp = tempfile.mkdtemp(prefix="apkrun-video-")
    try:
        if PIL is None:
            if not ff:
                res["detail"] = "no video: neither ffmpeg nor Pillow is installed (pip install pillow, or apt-get install ffmpeg)"; return res
            # no captions without Pillow: ffmpeg alone, frames as they are
            for k, (png, _, _) in enumerate(frames): shutil.copy(png, os.path.join(tmp, f"f{k:04d}.png"))
            vf = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x181a1f,format=yuv420p"
            res["detail"] = "no captions (Pillow missing); "
        else:
            for k, (png, cap, st) in enumerate(frames):
                render_frame(png, cap, k + 1, len(frames), os.path.join(tmp, f"f{k:04d}.png"), st)
            vf = "format=yuv420p"
        if ff:
            last = os.path.join(tmp, f"f{len(frames) - 1:04d}.png")
            shutil.copy(last, os.path.join(tmp, f"f{len(frames):04d}.png"))   # the last frame stays on screen its full time
            enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"] if "libx264" in _run([ff, "-hide_banner", "-encoders"], 30)[1] else ["-c:v", "mpeg4", "-q:v", "4"]
            rc, o = _run([ff, "-y", "-loglevel", "error", "-framerate", f"1/{seconds}", "-i", os.path.join(tmp, "f%04d.png"),
                          "-vf", vf, "-r", "25", *enc, "-movflags", "+faststart", "-frames:v", str(int(len(frames) * seconds * 25)), dest_mp4])
            if rc == 0 and os.path.getsize(dest_mp4) > 0:
                res.update(ok=True, path=dest_mp4, detail=res["detail"] + f"{len(frames)} screenshots, {seconds:g} s each ({SLIDESHOW_NOTE})")
                return res
            res["detail"] += f"ffmpeg failed: {o.strip()[-300:]}; "
        if PIL is not None:
            from PIL import Image
            gif = os.path.splitext(dest_mp4)[0] + ".gif"
            ims = [Image.open(os.path.join(tmp, f"f{k:04d}.png")).resize((W // 2, (H + BAR) // 2)) for k in range(len(frames))]
            ims[0].save(gif, save_all=True, append_images=ims[1:], duration=int(seconds * 1000), loop=0, optimize=True)
            res.update(ok=True, path=gif, detail=res["detail"] + f"animated GIF (no ffmpeg): {len(frames)} screenshots, {seconds:g} s each ({SLIDESHOW_NOTE})")
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ a real recording: join the parts, check them
def probe_seconds(path):
    ff = ffmpeg()
    if not ff: return None
    rc, o = _run([ff, "-hide_banner", "-i", path], 60)
    m = re.search(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", o)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def black_share(path, seconds):
    """share of the video that is (nearly) black: a recording of a display the encoder could not read is all black"""
    ff = ffmpeg()
    if not ff or not seconds: return None
    rc, o = _run([ff, "-hide_banner", "-i", path, "-vf", "blackdetect=d=0.5:pix_th=0.10", "-an", "-f", "null", "-"], 600)
    if rc: return None
    return min(1.0, sum(float(x) for x in re.findall(r"black_duration:(\d+(?:\.\d+)?)", o)) / seconds)


def join_parts(parts, dest):
    """the recorder writes one file per <= 170 s (screenrecord's limit is 180 s); join them without re-encoding"""
    parts = [p for p in parts if os.path.getsize(p) > 1024]
    if not parts: return None, "the recorder wrote no usable file"
    if len(parts) == 1:
        shutil.move(parts[0], dest); return dest, ""
    ff = ffmpeg()
    if not ff:
        names = []
        for k, p in enumerate(parts, 1):
            n = os.path.splitext(dest)[0] + f"-part{k:02d}.mp4"; shutil.move(p, n); names.append(n)
        return names[0], f"no ffmpeg to join them: {len(names)} parts ({', '.join(os.path.basename(n) for n in names)})"
    lst = dest + ".txt"
    with open(lst, "w") as f:
        for p in parts: f.write("file '" + os.path.abspath(p).replace("'", "'\\''") + "'\n")
    rc, o = _run([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", dest])
    os.remove(lst)
    if rc == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0:
        for p in parts: os.remove(p)
        return dest, ""
    return parts[0], f"ffmpeg could not join the parts ({o.strip()[-200:]}); kept {len(parts)} separate files"


def check_recording(path):
    """(ok, detail) for a joined recording: it must have a length and not be all black"""
    sec = probe_seconds(path)
    if sec is None:
        return os.path.getsize(path) > 50_000, f"{os.path.getsize(path) // 1024} KB (length not measured: no ffmpeg)"
    if sec < 1: return False, f"recording is {sec:.1f} s long"
    b = black_share(path, sec)
    if b is not None and b > 0.95: return False, f"recording is {sec:.0f} s but {b:.0%} black (the encoder did not see the screen)"
    return True, f"{sec:.0f} s, {os.path.getsize(path) / 2**20:.1f} MB" + (f", {b:.0%} black" if b else "")


def timelapse(path, dest, seconds, target=None):
    """A recording of a slow emulator is mostly a still screen (good.apk, no KVM: 12 min for 3 taps). Next to it, the
    same recording sped up evenly to about `target` s (APKRUN_VIDEO_FAST_TARGET, 90). Nothing is cut or reordered,
    so the time-lapse factor is the only change. Returns (path, factor) or (None, reason)."""
    target = target or float(os.environ.get("APKRUN_VIDEO_FAST_TARGET", "90"))
    ff = ffmpeg()
    if not ff or not seconds or seconds <= target * 1.5: return None, ""
    k = seconds / target
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"] if "libx264" in _run([ff, "-hide_banner", "-encoders"], 30)[1] else ["-c:v", "mpeg4", "-q:v", "4"]
    rc, o = _run([ff, "-y", "-loglevel", "error", "-i", path, "-vf", f"setpts=PTS/{k:.4f},fps=10,format=yuv420p", "-an", *enc,
                  "-movflags", "+faststart", dest], 900)
    if rc == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0: return dest, k
    return None, f"time-lapse failed: {o.strip()[-200:]}"


# ------------------------------------------------------------------ Robolectric: frames from a report
def robolectric_frames(out):
    """[(png, caption, status)] from a Robolectric report folder, in run order. A screenshot taken by explore
    (explore-<screen>-<n>.png) gets the line "#n <element> -> <what happened>" of that explore as its caption."""
    try: rep = json.load(open(os.path.join(out, "report.json"), encoding="utf-8"))
    except Exception: return []
    frames, seen = [], set()
    for r in rep.get("results", []):
        lines = [l for k, v in (r.get("extra") or {}).items() if k.startswith("explore_") for l in v]
        for name in r.get("screenshots") or []:
            p = os.path.join(out, "screens", name)
            if name in seen or not os.path.exists(p): continue
            seen.add(name)
            m = re.search(r"^(?:\d+-)?explore-.*-(\d+)\.png$", name)
            line = next((l for l in lines if m and l.startswith(f"#{m.group(1)} ")), None)
            if line:
                cap = re.sub(r"^#\d+ ", "", line)   # "<tap|long-press|swipe-..> <element> -> <what happened>"
            elif name.endswith("-keyboard.png"):
                cap = "keyboard of the app: " + str(r.get("name", ""))
            else:
                cap = "screen opened: " + str(r.get("name", ""))
            frames.append((p, cap, r.get("status")))
    for p in sorted(glob.glob(os.path.join(out, "screens", "*.png"))):   # screenshots no result names (kept in run order by name)
        if os.path.basename(p) not in seen: frames.append((p, os.path.basename(p), None))
    return frames


def main(argv):
    """python3 video.py slideshow <report dir>  -> walkthrough.mp4 from a report that has screens/ (either backend)"""
    if len(argv) >= 2 and argv[0] == "slideshow":
        out = argv[1]
        fr = robolectric_frames(out)
        if not fr:
            try:
                rep = json.load(open(os.path.join(out, "report.json"), encoding="utf-8"))
                fr = [(r["screenshot"], r["name"] + ": " + (r.get("detail") or "").split("   screenshot:")[0], r.get("status"))
                      for r in rep.get("results", []) if r.get("screenshot")]
            except Exception: fr = []
        r = slideshow(fr, os.path.join(out, "walkthrough.mp4"))
        print(json.dumps(r, ensure_ascii=False)); return 0 if r["ok"] else 1
    print(main.__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

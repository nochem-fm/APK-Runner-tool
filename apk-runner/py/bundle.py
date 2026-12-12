"""Split-APK bundles and zips that carry an APK.

App stores and sharing sites hand out more than plain .apk files (measured on ogenplay.com, 2026-12-10):
 - .xapk (APKPure): base APK + config.<abi>/<density>/<lang>.apk splits (+ manifest.json, icon, sometimes Android/obb/)
 - .apkm (APKMirror): base.apk + split_config.*.apk
 - .apks (SAI / bundletool): base.apk / base-master.apk + split_*.apk
 - .zip that simply contains one APK next to other files (WeatherPro, VODOS)
`apkrun` used to refuse all of them. Stdlib only. Entries are extracted by their base name only (no zip-slip).
"""
import hashlib, json, os, re, zipfile

BUNDLE_EXT = (".xapk", ".apkm", ".apks", ".zip")


def is_bundle(path):
    return path.lower().endswith(BUNDLE_EXT)


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()[:12]


def _is_split(name):
    b = os.path.basename(name).lower()
    return b.startswith(("config.", "split_")) or re.match(r"base-[a-z0-9_]+\.apk$", b) and b != "base-master.apk"


def _name(i):
    """entry name as the creator wrote it: zips made on Windows store UTF-8 (Hebrew) names without the UTF-8 flag,
    and Python then decodes them as cp437 (gibberish in the report)."""
    if i.flag_bits & 0x800: return i.filename
    try: return i.filename.encode("cp437").decode("utf-8")
    except UnicodeError: return i.filename


def _safe(name):
    b = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(name))
    return b if re.search(r"[A-Za-z0-9]", b[:-4]) else "app.apk"


def unpack(path, work_root):
    """Extract the APKs of a bundle into <work_root>/bundles/<name>-<hash>/.
    Returns {"kind", "base", "splits", "dir", "notes", "obb"}. Raises ValueError with a readable reason."""
    kind = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ValueError(f"{os.path.basename(path)} is not a zip archive, so it is neither an APK bundle nor a zip with an APK inside")
    with zf:
        names = [i for i in zf.infolist() if not i.is_dir()]
        apks = [i for i in names if i.filename.lower().endswith(".apk")]
        obb = [_name(i) for i in names if i.filename.lower().endswith(".obb")]
        if not apks:
            listing = ", ".join(_name(i) for i in names[:12])
            raise ValueError(f"no .apk inside {os.path.basename(path)} (it holds: {listing}). Not an Android app package; nothing to run.")
        if any(i.flag_bits & 0x1 for i in apks):
            raise ValueError(f"{os.path.basename(path)} is encrypted (old APKMirror .apkm format); it can only be installed with APKMirror Installer")
        meta = {}
        if "manifest.json" in zf.namelist():
            try: meta = json.loads(zf.read("manifest.json").decode("utf-8", "replace"))
            except ValueError: meta = {}
        base = None
        ids = {s.get("file"): s.get("id") for s in meta.get("split_apks", []) if isinstance(s, dict)}
        for i in apks:   # xapk manifest.json names the base explicitly
            if ids.get(i.filename) == "base": base = i
        if base is None:
            for want in ("base.apk", "base-master.apk"):
                base = next((i for i in apks if os.path.basename(i.filename).lower() == want), None)
                if base: break
        if base is None:
            non_split = [i for i in apks if not _is_split(i.filename)]
            base = max(non_split or apks, key=lambda i: i.file_size)
        splits = [i for i in apks if i is not base]
        if len(apks) > 1 and not any(_is_split(i.filename) for i in splits):
            # several unrelated APKs in a plain zip: we cannot know which one is the app
            raise ValueError(f"{os.path.basename(path)} holds {len(apks)} separate APKs ({', '.join(os.path.basename(_name(i)) for i in apks)}); "
                             "extract the one to test and pass it directly")
        d = os.path.join(work_root, "bundles", re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(path))[:60] + "-" + _hash(path))
        os.makedirs(d, exist_ok=True)
        def out(i):
            p = os.path.join(d, _safe(i.filename))
            if not (os.path.exists(p) and os.path.getsize(p) == i.file_size):
                with zf.open(i) as src, open(p, "wb") as dst:
                    while True:
                        b = src.read(1 << 20)
                        if not b: break
                        dst.write(b)
            return p
        res = {"kind": kind, "base": out(base), "splits": [out(i) for i in splits], "dir": d, "obb": obb, "notes": []}
    others = len(names) - len(apks)
    if splits:
        res["notes"].append(f"input is a split-APK bundle (.{kind}): base {os.path.basename(res['base'])} + {len(splits)} split(s): "
                            + ", ".join(os.path.basename(s) for s in res["splits"]))
    else:
        res["notes"].append(f"input .{kind} holds one APK ({os.path.basename(_name(base))}) and {others} other file(s); the APK inside was tested")
    if obb:
        res["notes"].append(f"bundle carries {len(obb)} OBB data file(s) ({', '.join(os.path.basename(o) for o in obb[:3])}); they were NOT copied to the device")
    return res


def abi_of(split):
    """ABI of a config/split APK from its name, or None (density/language splits)."""
    m = re.search(r"(arm64_v8a|armeabi_v7a|armeabi|x86_64|x86|mips64|mips)", os.path.basename(split).lower())
    return m.group(1) if m else None


def native_abis(path):
    """ABIs of the native code (.so) in an APK or a bundle: lib/<abi>/ dirs of the APK(s), and the ABI names of config
    splits. Empty set: no native code."""
    import io
    abis = set()
    def scan(z):
        for n in z.namelist():
            m = re.match(r"lib/([^/]+)/[^/]+\.so$", n)
            if m: abis.add(m.group(1).replace("-", "_"))
    with zipfile.ZipFile(path) as z:
        scan(z)
        if is_bundle(path):
            for n in z.namelist():
                if not n.lower().endswith(".apk"): continue
                a = abi_of(n) if _is_split(n) else None
                if a: abis.add(a); continue
                if z.getinfo(n).file_size > 400 * 2**20: continue   # a huge base APK: its lib/ dirs only, via the splits
                try:
                    with zipfile.ZipFile(io.BytesIO(z.read(n))) as inner: scan(inner)
                except zipfile.BadZipFile: pass
    return abis


def needs_arm_translation(path):
    """True when the app has native code only for ARM: an x86_64 emulator can run it only through ARM translation."""
    abis = native_abis(path)
    return bool(abis) and not abis & {"x86_64", "x86"}

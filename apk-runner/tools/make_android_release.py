#!/usr/bin/env python3
"""Pack the Android emulator, platform-tools and one system image into the files of an apkrun Android release
(android-v2: the default AOSP image; android-v1 was made the same way with google_apis).

The packages come from Google's Android SDK repository through sdkmanager, on a machine where the SDK licences are
already accepted (GitHub runners ship them; this script accepts none). Output, in --out:
  emulator.tar.gz.partNN, platform-tools.tar.gz.partNN, system-image-api30-<image>-x86_64.tar.gz.partNN
      each a gzip tar relative to the SDK root, split below GitHub's 2 GB asset limit
  android-manifest.json   names, sizes, sha256 of the parts (what `apkrun android setup` downloads and checks)
  NOTICE-*.txt, LICENSE-*.txt   the packages' own NOTICE files and licence texts, also kept inside the tars
  RELEASE_NOTES.md        text for the release page

  python3 make_android_release.py --out dist                      # install with sdkmanager, then pack
  python3 make_android_release.py --sdk ~/android-sdk --out dist  # pack an SDK that already holds the packages
Stdlib only.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time

PART = 1900 * 1024 * 1024   # GitHub release assets must be below 2 GiB


def log(*a): print(*a, file=sys.stderr, flush=True)


def sdkmanager(given):
    if given: return given
    for d in (os.environ.get("ANDROID_HOME", ""), os.environ.get("ANDROID_SDK_ROOT", "")):
        p = os.path.join(d, "cmdline-tools", "latest", "bin", "sdkmanager")
        if d and os.path.exists(p): return p
    return shutil.which("sdkmanager")


def install(sdk, sm, pkgs):
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(sm))))
    lic = os.path.join(root, "licenses")
    if not os.path.isdir(os.path.join(sdk, "licenses")):
        if not os.path.isdir(lic): sys.exit(f"no accepted SDK licences next to {sm}: accept them there first (this script accepts none)")
        shutil.copytree(lic, os.path.join(sdk, "licenses"))
    log("sdkmanager --install", " ".join(pkgs))
    p = subprocess.run([sm, f"--sdk_root={sdk}", "--install"] + pkgs, capture_output=True, text=True, timeout=3600)
    if p.returncode: sys.exit("sdkmanager failed:\n" + (p.stdout + p.stderr)[-2000:])


def revision(d):
    try: return re.search(r"Pkg\.Revision=(\S+)", open(os.path.join(d, "source.properties")).read()).group(1)
    except Exception: return "?"


def license_text(d):
    """the licence text sdkmanager stores in an installed package's package.xml"""
    try: x = open(os.path.join(d, "package.xml"), encoding="utf-8").read()
    except OSError: return None, None
    m = re.search(r'<license id="([^"]+)"[^>]*>(.*?)</license>', x, re.S)
    if not m: return None, None
    import html
    return m.group(1), html.unescape(m.group(2)).strip()


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 22), b""): h.update(ch)
    return h.hexdigest()


def pack(sdk, rel, name, out):
    """tar.gz of SDK_ROOT/rel (paths relative to the SDK root), split into PART-sized files"""
    tgz = os.path.join(out, name + ".tar.gz")
    log("pack", rel, "->", name)
    p = subprocess.run(["tar", "-czf", tgz, "-C", sdk, rel], capture_output=True, text=True)
    if p.returncode: sys.exit("tar failed: " + p.stderr)
    files, n = [], 0
    with open(tgz, "rb") as f:
        while True:
            chunk = f.read(PART)
            if not chunk: break
            pn = os.path.join(out, f"{name}.tar.gz.part{n:02d}")
            open(pn, "wb").write(chunk); n += 1
            files.append({"name": os.path.basename(pn), "bytes": len(chunk), "sha256": sha256(pn)})
    os.remove(tgz)
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", type=int, default=30)
    ap.add_argument("--image", default="default", choices=("default", "google_apis"))
    ap.add_argument("--sdk", default=None, help="an SDK root that already holds the packages (default: a new one, filled by sdkmanager)")
    ap.add_argument("--sdkmanager", default=None)
    ap.add_argument("--tag", default="android-v2", help="the release tag the files are meant for (only written in the notes)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    img = f"system-images/android-{a.api}/{a.image}/x86_64"
    os.makedirs(a.out, exist_ok=True)
    if os.listdir(a.out): sys.exit(f"{a.out} is not empty")
    sdk = a.sdk or tempfile.mkdtemp(prefix="android-sdk-")
    if not a.sdk:
        sm = sdkmanager(a.sdkmanager)
        if not sm: sys.exit("no sdkmanager: give --sdkmanager or set ANDROID_HOME")
        install(sdk, sm, ["emulator", "platform-tools", img.replace("/", ";")])
    groups = [("emulator", "emulator"), ("platform-tools", "platform-tools"), (img, f"system-image-api{a.api}-{a.image}-x86_64")]
    for rel, _ in groups:
        if not os.path.isdir(os.path.join(sdk, rel)): sys.exit(f"missing in {sdk}: {rel}")
    files, notices, versions, licences = [], [], {}, {}
    for rel, name in groups:
        d = os.path.join(sdk, rel)
        versions[name] = revision(d)
        for n in ("NOTICE.txt", "NOTICE", "LICENSE", "LICENSE.txt"):
            if os.path.isfile(os.path.join(d, n)):
                dst = f"{'LICENSE' if n.startswith('LICENSE') else 'NOTICE'}-{name}.txt"
                shutil.copy(os.path.join(d, n), os.path.join(a.out, dst)); notices.append(dst)
        lid, text = license_text(d)
        if text:
            dst = f"LICENSE-{name}-{lid}.txt"
            open(os.path.join(a.out, dst), "w", encoding="utf-8").write(text + "\n"); notices.append(dst); licences[name] = lid
        files += pack(sdk, rel, name, a.out)
    man = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "apis": [a.api], "image_type": a.image, "abi": "x86_64",
           "restore": "for each name: cat NAME.tar.gz.part* | tar -xz -C <sdk_root>", "files": files,
           "versions": versions, "licences": licences, "notices": notices,
           "source": "Google's Android SDK repository, installed with sdkmanager"}
    json.dump(man, open(os.path.join(a.out, "android-manifest.json"), "w"), indent=1)
    label = {"default": "the default AOSP system image (no Google apps)", "google_apis": "the google_apis system image"}[a.image]
    open(os.path.join(a.out, "RELEASE_NOTES.md"), "w").write("\n".join([
        f"Android emulator files for apkrun: Android {'11' if a.api == 30 else a.api} (API {a.api}) x86_64, {label}.",
        "",
        "`apkrun android setup` downloads these files, checks their sha256 against android-manifest.json and unpacks them.",
        "",
        "| package | revision | licence |", "|---|---|---|",
        *[f"| {name} | {versions[name]} | {licences.get(name, 'see NOTICE')} |" for _, name in groups],
        "",
        "The packages are Google's, installed unchanged from the Android SDK repository with sdkmanager. They keep their own "
        "licence terms: the licence texts and NOTICE files are attached here and are also inside the archives.",
        ""]))
    log("done:", ", ".join(sorted(os.listdir(a.out))))
    return 0


if __name__ == "__main__":
    sys.exit(main())

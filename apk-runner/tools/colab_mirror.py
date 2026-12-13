#!/usr/bin/env python3
"""Mirror the downloads of `apkrun dev setup` into a release of this repository (default tag devkit-v1).

Only needed where a sandbox cannot reach dl.google.com, github.com/JetBrains or services.gradle.org (for example a
chat sandbox with a short list of allowed hosts). `apkrun dev setup` tries the original source first, then
https://github.com/<repo>/releases/download/devkit-v1/<file>, and checks the same sha256 either way.

Run it in Google Colab (or any machine with Python 3 and open internet):
    !curl -sLO https://raw.githubusercontent.com/nochem-fm/APK-Runner-tool/main/apk-runner/tools/colab_mirror.py
    !python3 colab_mirror.py                 # or: %run colab_mirror.py
The GitHub token (a fine-grained token with "Contents: read and write" on the repository) is read from
Colab Secrets (name GITHUB_TOKEN; enable "Notebook access" for it) or, if there is none, asked with getpass.
It is never printed, written to a file or put in a URL: it only goes in the Authorization header of api.github.com
and uploads.github.com requests.

What it does: downloads each file from its original source, checks the sha256 pinned in py/devkit.py (Gradle: the
.sha256 Gradle publishes), creates the release if it does not exist (not marked latest) and uploads the files it
does not have yet. It never deletes or replaces an asset. Stdlib only.
"""
import argparse, getpass, hashlib, json, os, sys, tempfile, urllib.error, urllib.request

# keep in step with DOWNLOADS in py/devkit.py
R8_VER, KOTLIN_VER, GRADLE_VER = "9.6.1", "2.5.0", "8.14.3"
FILES = [
    (f"r8-{R8_VER}.jar", f"https://dl.google.com/dl/android/maven2/com/android/tools/r8/{R8_VER}/r8-{R8_VER}.jar",
     "1067d4bb884a065f7a73119e8adbfecfe260d5c53018a4cb4f2592061cbf62a2"),
    (f"kotlin-compiler-{KOTLIN_VER}.zip", f"https://github.com/JetBrains/kotlin/releases/download/v{KOTLIN_VER}/kotlin-compiler-{KOTLIN_VER}.zip",
     "eed3e0c994d7588d27f74e80c5623a97118006d78ed2c5bb756af97903815a27"),
    (f"gradle-{GRADLE_VER}-bin.zip", f"https://services.gradle.org/distributions/gradle-{GRADLE_VER}-bin.zip",
     "bd71102213493060956ec229d946beee57158dbd89d0e62b91bca0fa2c5f3531"),
]
NOTES = ("Mirror of the tools `apkrun dev setup` downloads (py/devkit.py), unchanged and checked by sha256, for sandboxes "
         "that cannot reach the original hosts. r8: Google's Maven repository (BSD-3-Clause / Apache-2.0). Kotlin compiler: "
         "JetBrains (Apache-2.0). Gradle: Gradle Inc. (Apache-2.0). The Android SDK is NOT mirrored: its licence must be "
         "accepted by each user through sdkmanager.")


def token():
    t = None
    try:
        from google.colab import userdata   # Colab Secrets
        try: t = userdata.get("GITHUB_TOKEN")
        except Exception: t = None
    except ImportError:
        pass
    t = t or os.environ.get("GITHUB_TOKEN") or getpass.getpass("GitHub token (input hidden): ")
    if not t or not t.strip(): sys.exit("no token")
    return t.strip()


def api(method, url, tok, data=None, ctype="application/json"):
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "apkrun-colab-mirror", **({"Content-Type": ctype} if data is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as e:   # the message GitHub sends back; it never holds the token
        return e.code, {"message": e.read().decode(errors="replace")[:500]}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default="nochem-fm/APK-Runner-tool")
    ap.add_argument("--tag", default="devkit-v1")
    a, _ = ap.parse_known_args()   # Colab's %run passes its own arguments
    tok = token()
    st, rel = api("GET", f"https://api.github.com/repos/{a.repo}/releases/tags/{a.tag}", tok)
    if st == 404:
        st, rel = api("POST", f"https://api.github.com/repos/{a.repo}/releases", tok, json.dumps(
            {"tag_name": a.tag, "name": f"apkrun dev kit mirror ({a.tag})", "body": NOTES, "make_latest": "false"}).encode())
        if st != 201: sys.exit(f"cannot create release {a.tag}: HTTP {st} {rel.get('message', '')}")
        print("created release", a.tag)
    elif st != 200:
        sys.exit(f"cannot read release {a.tag}: HTTP {st} {rel.get('message', '')} (does the token have Contents: write on {a.repo}?)")
    have = {x["name"] for x in rel.get("assets", [])}
    upload = rel["upload_url"].split("{")[0]
    work = tempfile.mkdtemp()
    for name, url, want in FILES:
        if name in have:
            print(f"{name}: already in the release"); continue
        if want is None:
            want = urllib.request.urlopen(url + ".sha256", timeout=60).read().decode().split()[0]
        p = os.path.join(work, name)
        print(f"{name}: download {url}")
        with urllib.request.urlopen(url, timeout=600) as r, open(p, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b: break
                f.write(b)
        got = sha256(p)
        if got != want: sys.exit(f"{name}: sha256 {got} does not match {want}: not uploaded")
        print(f"{name}: sha256 OK, uploading {os.path.getsize(p) // (1 << 20)} MB")
        with open(p, "rb") as f:
            st, res = api("POST", f"{upload}?name={name}", tok, f.read(), "application/octet-stream")
        if st != 201: sys.exit(f"{name}: upload failed: HTTP {st} {res.get('message', '')}")
        os.remove(p)
    print(f"done: https://github.com/{a.repo}/releases/tag/{a.tag}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Screenshots through the job log, for a Claude session that can read GitHub Actions logs but cannot download
artifacts (its network blocks the artifact storage host).

  emit  <report-dir> [--max-kb N]        print every PNG under <report-dir>/screens as base64 lines in the log
  fetch <owner/repo> <run-id> <out-dir>  read that run's job logs with `gh api` and write the PNGs back,
                                         one folder per job: <out-dir>/<job name>/<file>.png

Each image becomes lines `APKRUN-SCREEN <job-tag>/<file> <part>/<parts> <base64>`; fetch joins the parts and checks
the sha256 printed with the first part, so a cut log never produces a broken picture.
"""
import base64, hashlib, json, os, re, subprocess, sys

TAG = "APKRUN-SCREEN"
CHUNK = 6000   # characters of base64 per log line


def emit(report_dir, max_kb=4000, job_tag=None):
    shots = os.path.join(report_dir, "screens")
    names = sorted(f for f in os.listdir(shots) if f.lower().endswith(".png")) if os.path.isdir(shots) else []
    tag = (job_tag or os.path.basename(os.path.normpath(report_dir)) or "report").replace(" ", "_")
    budget = max_kb * 1024
    sent = skipped = 0
    for n in names:
        data = open(os.path.join(shots, n), "rb").read()
        if len(data) > budget:
            skipped += 1
            continue
        budget -= len(data)
        b = base64.b64encode(data).decode()
        parts = [b[i:i + CHUNK] for i in range(0, len(b), CHUNK)] or [""]
        sha = hashlib.sha256(data).hexdigest()
        print(f"{TAG} {tag}/{n} sha256 {sha}")
        for i, p in enumerate(parts, 1):
            print(f"{TAG} {tag}/{n} {i}/{len(parts)} {p}")
        sent += 1
    print(f"{TAG}-DONE {tag} sent={sent}" + (f", {skipped} left out: over the {max_kb} KB budget" if skipped else ""))
    return sent


_line = re.compile(r"^(?:\S+Z )?" + TAG + r" (\S+) (\S+) (\S+)$")


def parse(log_text):
    """{name: bytes} from log text; images whose parts are missing or whose sha256 differs are left out"""
    parts, sha = {}, {}
    for raw in log_text.splitlines():
        m = _line.match(raw.rstrip("\r"))
        if not m:
            continue
        name, a, b = m.groups()
        if a == "sha256":
            sha[name] = b
            continue
        i, n = a.split("/")
        parts.setdefault(name, [None] * int(n))[int(i) - 1] = b
    out = {}
    for name, p in parts.items():
        if None in p:
            continue
        data = base64.b64decode("".join(p))
        if sha.get(name) and hashlib.sha256(data).hexdigest() != sha[name]:
            continue
        out[name] = data
    return out


def gh(path, must=True):
    r = subprocess.run(["gh", "api", path], capture_output=True)
    if r.returncode != 0:
        msg = f"gh api {path} failed: {r.stderr.decode(errors='replace')[-400:]}"
        if must:
            sys.exit(msg)
        print(msg.strip(), "(skipped; a job that has not finished has no log yet)")
        return None
    return r.stdout


def fetch(repo, run_id, out_dir):
    jobs = json.loads(gh(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"))["jobs"]
    got = 0
    for j in jobs:
        if j.get("conclusion") == "skipped":   # e.g. the Robolectric job of an emulator-only run: it has no log (HTTP 404)
            continue
        raw = gh(f"repos/{repo}/actions/jobs/{j['id']}/logs", must=False)
        if raw is None:
            continue
        text = raw.decode("utf-8", errors="replace")
        job = re.sub(r"[^A-Za-z0-9._-]+", "_", j["name"]).strip("_")   # two jobs may both print robolectric/1-Main.png
        for name, data in parse(text).items():
            p = os.path.join(out_dir, job, os.path.basename(name))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(data)
            got += 1
    print(f"{got} screenshots written under {out_dir}")
    return got


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["emit"] and len(a) >= 2:
        kb = int(a[a.index("--max-kb") + 1]) if "--max-kb" in a else 4000
        tag = a[a.index("--tag") + 1] if "--tag" in a else None
        emit(a[1], kb, tag)
    elif a[:1] == ["fetch"] and len(a) == 4:
        sys.exit(0 if fetch(a[1], a[2], a[3]) else 1)
    else:
        sys.exit(__doc__)

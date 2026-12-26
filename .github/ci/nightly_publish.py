"""Files for the branch nightly-results: the night's corpus summary and its numbers, readable signed out.

usage: nightly_publish.py SUMMARY_MD OUT_DIR   (env: RUN_URL, RUN_RESULT, EMU_RESULT)
Writes OUT_DIR/summary.md (the run's link, then the summary as is), OUT_DIR/latest.json and OUT_DIR/README.md.
"""
import datetime, json, os, re, sys


def numbers(md):
    """apps, pass, fail, warn, skip and tool-suspect count from corpus_summary.py's first lines"""
    out = {}
    m = re.search(r"## apkrun corpus: (\d+) apps, (\d+) pass, (\d+) fail, (\d+) warn, (\d+) skip", md)
    if m: out.update(zip(("apps", "pass", "fail", "warn", "skip"), map(int, m.groups())))
    m = re.search(r"^(\d+) result\(s\) point at the tool", md, re.M)
    if m: out["tool_suspect"] = int(m.group(1))
    return out


def main(src, out):
    md = open(src, encoding="utf-8").read() if os.path.exists(src) else ""
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    env = os.environ
    info = {"date": now, "run": env.get("RUN_URL", ""), "robolectric_jobs": env.get("RUN_RESULT", ""),
            "emulator_job": env.get("EMU_RESULT", ""), **numbers(md)}
    if not md: info["error"] = "no summary was written (no reports)"
    os.makedirs(out, exist_ok=True)
    json.dump(info, open(os.path.join(out, "latest.json"), "w"), indent=1)
    open(os.path.join(out, "summary.md"), "w", encoding="utf-8").write(
        f"Run: {info['run']}  \nWritten: {now}  \nRobolectric jobs: {info['robolectric_jobs']}, emulator job: {info['emulator_job']}\n\n"
        + (md or "No summary was written: the run produced no reports.\n"))
    open(os.path.join(out, "README.md"), "w").write(
        "The last scheduled run of the corpus workflow (.github/workflows/corpus.yml on main) writes this branch: one "
        "commit that replaces the previous one. summary.md is the run's summary, latest.json its numbers.\n")
    return info


if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit(__doc__)
    print(json.dumps(main(sys.argv[1], sys.argv[2])))

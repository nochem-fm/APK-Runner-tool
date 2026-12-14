"""Checks before the "Tool release" workflow publishes a release of apkrun (no network; the workflow checks GitHub itself).

usage: python3 .github/ci/release_check.py TAG NOTES_FILE
Exits 1 with a clear message when the tag is not V<version> / v<version>, when it does not match apk-runner/VERSION,
or when the notes file is missing, empty, outside the repository or does not mention the version.
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def check(tag, notes, root=ROOT):
    """list of problems (empty when the release may be published)"""
    problems = []
    m = re.fullmatch(r"[vV](\d+\.\d+\.\d+)", tag or "")
    if not m:
        problems.append(f"tag '{tag}' is not V<major>.<minor>.<patch>, for example V1.1.31")
    vf = os.path.join(root, "apk-runner", "VERSION")
    version = open(vf).read().strip() if os.path.exists(vf) else None
    if version is None:
        problems.append("apk-runner/VERSION is missing")
    elif m and m.group(1) != version:
        problems.append(f"tag {tag} does not match apk-runner/VERSION ({version}): bump VERSION first, or use tag V{version}")
    path = os.path.realpath(os.path.join(root, notes or ""))
    if not notes or not path.startswith(os.path.realpath(root) + os.sep):
        problems.append(f"notes file '{notes}' must be a path inside the repository, for example docs/releases/{tag}.md")
    elif not os.path.isfile(path):
        problems.append(f"notes file '{notes}' does not exist on this branch")
    else:
        text = open(path, encoding="utf-8").read()
        if not text.strip():
            problems.append(f"notes file '{notes}' is empty")
        elif m and m.group(1) not in text:
            problems.append(f"notes file '{notes}' does not mention version {m.group(1)}: is it the right file?")
    return problems


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2]); return 2
    problems = check(argv[1], argv[2])
    for p in problems:
        print(f"::error::{p}")
    if not problems:
        print(f"OK: {argv[1]} matches apk-runner/VERSION, notes {argv[2]}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

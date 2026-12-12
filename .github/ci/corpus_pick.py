#!/usr/bin/env python3
"""Pick a sample of apps from an F-Droid index (index-v2.json) for the corpus run.

usage: corpus_pick.py INDEX_JSON COUNT SEED OUT_JSON [--chunks N] [--max-mb 25] [--apps pkg1,pkg2]

--apps picks exactly those packages (to re-run apps a past run flagged) instead of a random sample.

Each pick is the newest version of a package: {"package", "name", "url", "sha256", "size", "native"}.
The same seed gives the same sample, so a run can be repeated; CI uses the date, so each night tests other apps.
"""
import json, random, sys

def newest(versions):
    best = None
    for v in (versions or {}).values():
        m = v.get("manifest") or {}
        key = (m.get("versionCode") or 0, v.get("added") or 0)
        if best is None or key > best[0]: best = (key, v)
    return best[1] if best else None

def pick(index, count, seed, max_mb=25, repo="https://f-droid.org/repo", only=None):
    cand = []
    for pkg, p in sorted((index.get("packages") or {}).items()):
        if only is not None and pkg not in only: continue
        v = newest(p.get("versions"))
        if not v: continue
        f = v.get("file") or {}; m = v.get("manifest") or {}
        size = f.get("size") or 0
        if not f.get("name") or not f.get("sha256") or not size or (only is None and size > max_mb * 1e6): continue
        if ((m.get("usesSdk") or {}).get("minSdkVersion") or 1) > 34: continue
        names = (p.get("metadata") or {}).get("name") or {}
        name = (names.get("en-US") or next(iter(names.values()), pkg)) if isinstance(names, dict) else str(names or pkg)
        cand.append({"package": pkg, "name": name, "url": repo + "/" + f["name"].lstrip("/"), "sha256": f["sha256"],
                     "size": size, "native": m.get("nativecode") or []})
    if only is not None: return cand
    random.Random(seed).shuffle(cand)
    return cand[:count]

def main():
    a = sys.argv[1:]
    if len(a) < 4: sys.exit(__doc__)
    chunks = int(a[a.index("--chunks") + 1]) if "--chunks" in a else 1
    max_mb = float(a[a.index("--max-mb") + 1]) if "--max-mb" in a else 25
    only = {x.strip() for x in a[a.index("--apps") + 1].split(",") if x.strip()} if "--apps" in a and a[a.index("--apps") + 1].strip() else None
    apps = pick(json.load(open(a[0], encoding="utf-8")), int(a[1]), a[2], max_mb, only=only)
    if only:
        for miss in sorted(only - {x["package"] for x in apps}): print(f"  not in the index: {miss}")
    for i, x in enumerate(apps): x["chunk"] = i % chunks
    json.dump(apps, open(a[3], "w"), indent=1, ensure_ascii=False)
    print(f"picked {len(apps)} apps in {chunks} chunk(s)")
    for x in apps: print(f"  [{x['chunk']}] {x['package']}  {x['size'] / 1e6:.1f} MB  {x['name']}")

if __name__ == "__main__":
    main()

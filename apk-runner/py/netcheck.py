"""Which download hosts this sandbox reaches. Used by `apkrun env` (NETWORK / GRADLE lines) and by `apkrun dev setup`
(skip a host that already failed, go straight to this repository's GitHub mirror).

A host counts as reachable when any HTTP answer comes back (even 404: the server was reached). A DNS failure, a refused
or cut connection, a proxy that refuses the tunnel or a timeout count as blocked. Stdlib only.
"""
import concurrent.futures, os, urllib.error, urllib.parse, urllib.request

# host -> a small URL on it. GitHub carries this project's releases (deps, devkit, android); the others are what Gradle
# and the Android SDK need (Google Maven, Maven Central, Gradle's plugin portal and distributions, dl.google.com).
HOSTS = {
    "github.com": "https://github.com/",
    "dl.google.com": "https://dl.google.com/android/repository/repository2-3.xml",
    "maven.google.com": "https://maven.google.com/web/index.html",
    "repo1.maven.org": "https://repo1.maven.org/maven2/",
    "plugins.gradle.org": "https://plugins.gradle.org/m2/",
    "services.gradle.org": "https://services.gradle.org/distributions/",
}
GRADLE_NEEDS = ("dl.google.com", "maven.google.com", "repo1.maven.org", "plugins.gradle.org")

_dead = set()    # hosts that failed in this process (dev setup: do not try them again)

def reach(url, timeout=6):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "apkrun"})
    try:
        urllib.request.urlopen(req, timeout=timeout).close(); return True
    except urllib.error.HTTPError:
        return True          # the server answered
    except Exception:
        return False

def check(hosts=None, timeout=6):
    """{host: True/False}, all hosts at once (a blocked sandbox answers in about `timeout` s at most).
    APKRUN_NO_NET_CHECK=1 skips it ({})."""
    if os.environ.get("APKRUN_NO_NET_CHECK"): return {}
    hosts = hosts or list(HOSTS)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(hosts)) as ex:
        res = dict(zip(hosts, ex.map(lambda h: reach(HOSTS[h], timeout), hosts)))
    _dead.update(h for h, ok in res.items() if not ok)
    return res

def host_of(url): return urllib.parse.urlsplit(url).hostname or ""
def mark_dead(url): _dead.add(host_of(url))
def is_dead(url): return host_of(url) in _dead

def gradle_ok(res):
    """None when not checked, else whether every host a Gradle build needs answered."""
    if not res: return None
    return all(res.get(h, False) for h in GRADLE_NEEDS)

def summary(res):
    """(NETWORK line, GRADLE line) for `apkrun env`."""
    if not res: return ("NETWORK: not checked (APKRUN_NO_NET_CHECK).", "")
    ok = [h for h, v in res.items() if v]; bad = [h for h, v in res.items() if not v]
    net = "NETWORK: reaches " + (", ".join(ok) or "none of the download hosts") + (f"; BLOCKED: {', '.join(bad)}" if bad else "")
    if not res.get("github.com"):
        net += "\n  github.com is blocked: the deps release cannot be downloaded, so `apkrun setup` (and every smoke/run) will fail."
    g = gradle_ok(res)
    if g:
        gl = "GRADLE: possible (Maven and dl.google.com answer). `dev new --ui views|compose` still needs the user's yes to the Android SDK licence."
    else:
        miss = ", ".join(h for h in GRADLE_NEEDS if not res.get(h))
        gl = (f"GRADLE: unavailable here (no access to {miss}). Do not try `dev new --ui`, `dev warm` or `--gradle`: use the light "
              "build (`apkrun dev new <dir> --lang kotlin|java`, plain android.* widgets) or build with Gradle on GitHub Actions.")
    return net, gl

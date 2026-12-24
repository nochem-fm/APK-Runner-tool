"""Download an F-Droid APK for the corpus runs, with retries and a mirror.

f-droid.org answered "HTTP Error 502: Bad Gateway" for 31 of 40 apps on 2026-12-18, so that night only 9 apps ran.
A server error, a rate limit or a dropped connection is tried again after a pause (5 s, 15 s, 45 s), then the same
file is fetched from a mirror of the repository. The caller still checks the SHA-256 from the index, so a mirror can't
change what runs.
"""
import time, urllib.error, urllib.request

REPO = "https://f-droid.org/repo"
MIRRORS = ["https://ftp.fau.de/fdroid/repo"]
PAUSES = (5, 15, 45)


def candidates(url):
    out = [url]
    if url.startswith(REPO + "/"):
        out += [m + url[len(REPO):] for m in MIRRORS]
    return out


def retryable(e):
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500 or e.code == 429
    return isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, OSError))


def fetch(url, opener=None, sleep=time.sleep, pauses=PAUSES, timeout=120):
    """the file's bytes; raises the last error when every try and every mirror failed"""
    opener = opener or (lambda u: urllib.request.urlopen(u, timeout=timeout).read())
    last = None
    for u in candidates(url):
        for k in range(len(pauses) + 1):
            try:
                return opener(u)
            except Exception as e:
                last = e
                if not retryable(e) or k == len(pauses): break
                sleep(pauses[k])
    raise last

"""Read the package name from an APK's binary AndroidManifest.xml without aapt2.

The emulator backend needs the package name when a reinstall adds no new package, and its own setup does not
download aapt2 (that comes with the Robolectric dependencies). The binary XML format is small: a string pool,
then start-element chunks whose attributes point into the pool.
"""
import struct, zipfile


def _strings(buf, off):
    count, _, flags, str_start = struct.unpack_from("<IIII", buf, off + 8)
    utf8 = bool(flags & 0x100)
    offsets = struct.unpack_from(f"<{count}I", buf, off + struct.unpack_from("<H", buf, off + 2)[0])
    base = off + str_start
    out = []
    for o in offsets:
        p = base + o
        if utf8:
            n = buf[p]; p += 2 if n & 0x80 else 1          # length in UTF-16 units, then in bytes
            n = buf[p]
            if n & 0x80: n = ((n & 0x7F) << 8) | buf[p + 1]; p += 2
            else: p += 1
            out.append(buf[p:p + n].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]; p += 2
            if n & 0x8000: n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]; p += 2
            out.append(buf[p:p + 2 * n].decode("utf-16-le", "replace"))
    return out


def manifest_attrs(buf, element="manifest"):
    """{attribute name: string value} of the first <element> in a binary XML file."""
    pos = struct.unpack_from("<H", buf, 2)[0]
    strings = []
    while pos + 8 <= len(buf):
        ctype, hsize, csize = struct.unpack_from("<HHI", buf, pos)
        if csize < 8: break
        if ctype == 0x0001:
            strings = _strings(buf, pos)
        elif ctype == 0x0102 and strings:
            name = struct.unpack_from("<I", buf, pos + 20)[0]
            if strings[name] == element:
                astart, asize, acount = struct.unpack_from("<HHH", buf, pos + 24)
                attrs = {}
                for i in range(acount):
                    a = pos + 16 + astart + i * asize
                    _, aname, raw = struct.unpack_from("<III", buf, a)
                    dtype, data = buf[a + 15], struct.unpack_from("<I", buf, a + 16)[0]
                    val = strings[raw] if raw != 0xFFFFFFFF else (strings[data] if dtype == 0x03 else data)
                    attrs[strings[aname]] = val
                return attrs
        pos += csize
    return {}


def package_name(apk):
    """package name of an .apk, or None"""
    try:
        with zipfile.ZipFile(apk) as z:
            return manifest_attrs(z.read("AndroidManifest.xml")).get("package") or None
    except Exception:
        return None

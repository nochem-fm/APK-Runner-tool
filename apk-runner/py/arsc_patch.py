#!/usr/bin/env python3
"""Rewrite language 'he' -> 'iw' in every ResTable_config of resources.arsc.

Why: Robolectric's native AssetManager canonicalises Hebrew to the legacy code 'iw',
while aapt2 writes 'he'. Without this patch an app's values-he/ resources are never
selected under Robolectric. Only a COPY of the APK used for the run is patched.
usage: arsc_patch.py in.apk out.apk
"""
import struct, sys, zipfile

def patch_arsc(data):
    b = bytearray(data); n = 0
    def walk(off, end):
        nonlocal n
        while off + 8 <= end:
            t, hs, sz = struct.unpack_from('<HHI', b, off)
            if sz < 8: break
            if t == 0x0002:   walk(off + hs, off + sz)          # table
            elif t == 0x0200: walk(off + hs, off + sz)          # package
            elif t == 0x0201:                                   # type -> ResTable_config at +20
                lang = off + 28
                if bytes(b[lang:lang+2]) == b'he':
                    b[lang:lang+2] = b'iw'; n += 1
            off += sz
    walk(0, len(b))
    return bytes(b), n

def raw_read(f, it):
    """read one entry straight from its local header, as Android's zip reader does. Python 3.12+ refuses entries
    whose data overlap ("possible zip bomb"); some APKs are packed that way on purpose (com.android.dialer from
    ogenplay.com, 2026-12-10: assets/0_rakp_0.zip) and Android installs them fine."""
    import zlib
    f.seek(it.header_offset)
    h = f.read(30)
    n, e = struct.unpack_from('<HH', h, 26)
    f.seek(it.header_offset + 30 + n + e)
    d = f.read(it.compress_size)
    if it.compress_type == zipfile.ZIP_STORED: return d
    if it.compress_type == zipfile.ZIP_DEFLATED: return zlib.decompressobj(-15).decompress(d)
    raise zipfile.BadZipFile(f"unsupported compression {it.compress_type} in {it.filename}")

def main(src, dst):
    total = 0
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zo, open(src, 'rb') as raw:
        for it in zi.infolist():
            try: d = zi.read(it.filename)
            except zipfile.BadZipFile: d = raw_read(raw, it)
            if it.filename == 'resources.arsc':
                d, total = patch_arsc(d)
            zo.writestr(it, d)
    print(f"patched {total} config(s) he->iw")

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

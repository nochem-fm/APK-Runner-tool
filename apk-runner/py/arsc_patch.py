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

def main(src, dst):
    total = 0
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zo:
        for it in zi.infolist():
            d = zi.read(it.filename)
            if it.filename == 'resources.arsc':
                d, total = patch_arsc(d)
            zo.writestr(it, d)
    print(f"patched {total} config(s) he->iw")

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

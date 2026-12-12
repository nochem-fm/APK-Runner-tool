"""Translate one share of one dex file with enjarify (run with the enjarify folder as the working directory):
    python3 enjarify_part.py <file.dex> <shares> <share> <out.jar>
The classes whose position in the dex is <share> modulo <shares> are written to <out.jar>. apkrun runs the shares at
the same time and merges the jars: enjarify itself is single-threaded, and one big dex file was most of a prepare."""
import os, sys, traceback
sys.path.insert(0, os.getcwd())
from enjarify import main as M


def run(dexf, k, i, out):
    data = open(dexf, "rb").read()
    dex = M.parsedex.DexFile(data)
    classes, errors = {}, {}
    for n, cls in enumerate(dex.classes):
        if n % k != i:
            continue
        name = M.decode(cls.name) + ".class"
        if name in classes or name in errors:
            continue
        try:
            classes[name] = M.writeclass.toClassFile(cls, M.options.PRETTY)
        except Exception:
            errors[name] = traceback.format_exc()
    M.writeToJar(out, classes)
    for name, err in sorted(errors.items()):
        print(name, err)
    print("{} classes translated successfully, {} classes had errors".format(len(classes), len(errors)))


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])

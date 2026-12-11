"""Shared paths for the unit tests: they run without downloads, an emulator or a JVM (python3 -m unittest)."""
import importlib.machinery, importlib.util, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
sys.path.insert(0, os.path.join(ROOT, "py"))


def load_apkrun():
    """apkrun is a script without .py: load it as a module (nothing runs, main() is guarded)."""
    loader = importlib.machinery.SourceFileLoader("apkrun_mod", os.path.join(ROOT, "apkrun"))
    spec = importlib.util.spec_from_loader("apkrun_mod", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m

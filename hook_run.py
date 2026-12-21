import builtins, traceback, sys
_orig = builtins.__import__
def _hook(name, *a, **k):
    if "bridge" in name:
        print("BRIDGE_IMPORT:", name, flush=True)
        traceback.print_stack(file=sys.stdout)
    return _orig(name, *a, **k)
builtins.__import__ = _hook
exec(open("agent.py").read().split("if __name__")[0])

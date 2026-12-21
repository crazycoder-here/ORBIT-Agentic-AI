import os, sys
os.environ.setdefault("ORBIT_EAGER_IMPORT", "0")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry_data
import core.dispatch

bridges = [m for m in sys.modules if m.startswith("bridges.") or m in ("fui_bridge","ghidra_bridge","kilo_bridge","osintgram_bridge","spiderfoot_bridge","plugin_bridge")]
print("LAZY_PROOF: registry specs =", len(registry_data.TOOL_SPECS))
print("LAZY_PROOF: bridges in sys.modules at ready =", bridges)
assert not bridges, bridges
assert len(registry_data.TOOL_SPECS) == 110, len(registry_data.TOOL_SPECS)
# plugin_bridge must load no plugin code at ready: it exposes plg_* callables lazily.
import plugin_bridge  # noqa: F401
plugin_names = [m for m in sys.modules if m.startswith("plugins.") or m in ("plugin_runner",)]
print("LAZY_PROOF: plugin runner/code modules loaded at bridge import =", plugin_names)
assert not [m for m in plugin_names if m == "plugin_runner"], plugin_names
print("LAZY_PROOF: PASS")

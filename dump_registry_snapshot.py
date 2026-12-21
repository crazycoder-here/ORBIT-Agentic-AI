"""Registry snapshot with a core / plugin split.

Core section = non-plg_* specs (stable across a plugin lifecycle).
Plugin section = plg_* specs (appear at approve, vanish at remove).
Across a full learn -> approve -> remove cycle the CORE section diff must be
EMPTY; plugin tool count goes 0 -> N -> 0.
"""
import json, os, sys, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry_data
from core.paths import OUTPUTS_DIR


def spec_entry(s):
    return {
        "name": s.name,
        "description": s.description,
        "parameters": s.parameters,
        "bridge_module": s.bridge_module,
        "entry": s.entry,
        "sync": s.sync,
    }


core_specs = [s for s in registry_data.TOOL_SPECS if not s.name.startswith("plg_")]
plugin_specs = [s for s in registry_data.TOOL_SPECS if s.name.startswith("plg_")]

core_payload = json.dumps([spec_entry(s) for s in core_specs], sort_keys=True, ensure_ascii=False)
plugin_payload = json.dumps([spec_entry(s) for s in plugin_specs], sort_keys=True, ensure_ascii=False)

snap = {
    "core": {
        "count": len(core_specs),
        "names": [s.name for s in core_specs],
        "sha256": hashlib.sha256(core_payload.encode("utf-8")).hexdigest(),
        "specs": [spec_entry(s) for s in core_specs],
    },
    "plugin": {
        "count": len(plugin_specs),
        "names": [s.name for s in plugin_specs],
        "sha256": hashlib.sha256(plugin_payload.encode("utf-8")).hexdigest(),
        "specs": [spec_entry(s) for s in plugin_specs],
    },
    "total": len(registry_data.TOOL_SPECS),
}

out = OUTPUTS_DIR / "registry_snapshot.json"
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    json.dump(snap, f, sort_keys=True, indent=2, ensure_ascii=False)
print("WROTE", out)
print("TOTAL", snap["total"])
print("CORE", snap["core"]["count"], snap["core"]["sha256"])
print("PLUGIN", snap["plugin"]["count"], snap["plugin"]["sha256"])

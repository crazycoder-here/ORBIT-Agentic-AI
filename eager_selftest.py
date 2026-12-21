import os, sys
os.environ["ORBIT_EAGER_IMPORT"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry_data
# import every bridge module
imported = []
for s in registry_data.TOOL_SPECS:
    if s.bridge_module:
        try:
            m = __import__(s.bridge_module, fromlist=[s.entry or "*"])
            imported.append(s.bridge_module)
        except Exception as e:
            print("EAGER IMPORT FAIL:", s.bridge_module, e)
print("EAGER_PROOF: imported", len(set(imported)), "bridge modules")
print("EAGER_PROOF: specs", len(registry_data.TOOL_SPECS))

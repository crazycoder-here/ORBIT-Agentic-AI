import json, os, sys, inspect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent
from google.genai import types

client = agent.client
lines = []
lines.append('"""Registration metadata for ORBIT tools (data only; no bridge imports)."""')
lines.append('from dataclasses import dataclass, field')
lines.append('from typing import Any, Dict, List, Optional')
lines.append('')
lines.append('@dataclass')
lines.append('class ToolSpec:')
lines.append('    name: str')
lines.append('    description: str')
lines.append('    parameters: Optional[Dict[str, Any]] = None')
lines.append('    bridge_module: Optional[str] = None')
lines.append('    entry: Optional[str] = None')
lines.append('    heavy_deps: List[str] = field(default_factory=list)')
lines.append('    sync: bool = True')
lines.append('')
lines.append('TOOL_SPECS: List[ToolSpec] = [')

for fn in agent.tools:
    fd = types.FunctionDeclaration.from_callable(client=client, callable=fn, use_json_schema=True)
    d = json.loads(fd.model_dump_json())
    desc = (fn.__doc__ or "").strip() if fn.__doc__ else (d.get("description") or "")
    desc = desc.replace('"""', "'''")
    params = d.get("parameters_json_schema")
    mod = getattr(fn, "__module__", None)
    is_async = inspect.iscoroutinefunction(fn)
    lines.append('    ToolSpec(')
    lines.append(f'        name={fn.__name__!r},')
    lines.append(f'        description={desc!r},')
    lines.append(f'        parameters={params!r},')
    lines.append(f'        bridge_module={mod!r},')
    lines.append(f'        entry={fn.__name__!r},')
    lines.append(f'        heavy_deps=[],')
    lines.append(f'        sync={not is_async},')
    lines.append('    ),')

lines.append(']')
lines.append('')
lines.append('TOOL_NAMES = [s.name for s in TOOL_SPECS]')
lines.append('')

with open('registry_data.py', 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print('WROTE registry_data.py')

backup = open(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT_backup_before_ghidra_2026-11-01\agent.py', encoding='utf-8').read()
orig_chars = set(c for c in backup if ord(c) > 127)
path = r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT\tests\f1_artifacts\baseline\agent.py'
src = open(path, encoding='utf-8').read()
replaced = 0
for ch in orig_chars:
    moji = ch.encode('utf-8').decode('cp1252')
    n = src.count(moji)
    if n:
        src = src.replace(moji, ch)
        replaced += n
open(path, 'w', encoding='utf-8').write(src)
with open('baseline_repair_status.txt','w',encoding='utf-8') as f:
    f.write(f'replaced {replaced}\n')

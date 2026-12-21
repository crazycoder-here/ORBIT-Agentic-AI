# Build mapping from backup original non-ascii chars
backup = open(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT_backup_before_ghidra_2026-11-01\agent.py', encoding='utf-8').read()
orig_chars = set(c for c in backup if ord(c) > 127)

src = open('agent.py', encoding='utf-8').read()
replaced = 0
for ch in orig_chars:
    moji = ch.encode('utf-8').decode('cp1252')
    n = src.count(moji)
    if n:
        src = src.replace(moji, ch)
        replaced += n
open('agent.py', 'w', encoding='utf-8').write(src)
with open('repair_status.txt','w',encoding='utf-8') as f:
    f.write(f'replaced {replaced} occurrences\n')
    # verify no mojibake left for known chars
    for ch in orig_chars:
        moji = ch.encode('utf-8').decode('cp1252')
        if moji in src:
            f.write(f'REMAINING: {hex(ord(ch))}\n')

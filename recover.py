src = open('agent.py', encoding='utf-8').read()
try:
    recovered = src.encode('cp1252').decode('utf-8')
    with open('agent_recovered.py', 'w', encoding='utf-8') as f:
        f.write(recovered)
    with open('recover_status.txt','w') as f:
        f.write('OK ' + str(len(recovered)))
except Exception as e:
    with open('recover_status.txt','w') as f:
        f.write('ERROR: ' + repr(e))

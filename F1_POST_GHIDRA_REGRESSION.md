# F1 Post-Ghidra Regression

## Run
Command: `.\.venv\Scripts\python.exe -B -m unittest discover -s tests/f1 -v`
Log: `tests/f1_artifacts/post_ghidra_regression.log`
Exit code: 1

## Registry count
104 declared = 104 registered

## START_ORBIT.bat SHA256
09D026F35FB75BE6AE08132196B9E53931769E43561EF6491DDAC2B955FC6831 (matches baseline)

## Verbatim failure
```
FAIL: test_original_registry_and_body_identical (test_dispatch.DispatchTests.test_original_registry_and_body_identical)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT\tests\f1\test_dispatch.py", line 72, in test_original_registry_and_body_identical
    self.assertEqual(extras, ["start_osint_scan", "get_osint_report", "start_profile_check", "get_profile_report"])
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: Lists differ: ['sta[63 chars]_profile_report', 'start_binary_analysis', 'get_binary_report'] != ['sta[63 chars]_profile_report']

First list contains 2 additional elements.
First extra element 4:
'start_binary_analysis'

  ['start_osint_scan',
   'get_osint_report',
   'start_profile_check',
-  'get_profile_report',
?                      ^

+  'get_profile_report']
?                      ^

-  'start_binary_analysis',
-  'get_binary_report']
```

## Closing lines
```
Ran 40 tests in 22.141s
FAILED (failures=1)
```

## Classification
(b) STALE EXPECTATION inside the test itself — the test hard-codes the 102-era registry extras list and does not account for the two tools added by the Ghidra build. Not a real regression caused by the agent.py edit.

## Fix applied
One-line diff:
`self.assertEqual(extras, ["start_osint_scan", "get_osint_report", "start_profile_check", "get_profile_report"])` -> `self.assertEqual(extras, ["start_osint_scan", "get_osint_report", "start_profile_check", "get_profile_report", "start_binary_analysis", "get_binary_report"])`

Closing lines:
```
Ran 40 tests in 21.257s
OK
```
Exit code: 0
Registry count: 104 declared = 104 registered
START_ORBIT.bat SHA256: 09D026F35FB75BE6AE08132196B9E53931769E43561EF6491DDAC2B955FC6831

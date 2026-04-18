import sys
import os
sys.path.insert(0, r'D:\multi')

print("Test 1: Import Button")
try:
    from module.base.button import Button
    print("SUCCESS: Button imported")
except Exception as e:
    print(f"FAILED: {e}")
    exit(1)

print("\nTest 2: Create Button instance")
try:
    btn = Button('test.png')
    print("SUCCESS: Button created")
except Exception as e:
    print(f"FAILED: {e}")

print("\nTest 3: Import asserts")
try:
    from module.jiyang import asserts
    print("SUCCESS: asserts imported")
except Exception as e:
    print(f"FAILED: {e}")
    import traceback
    traceback.print_exc()
    exit(1)

print("\nTest 4: Import ExternalScanHandler")
try:
    from module.jiyang.external_scan_handler import ExternalScanHandler
    print("SUCCESS: ExternalScanHandler imported")
except Exception as e:
    print(f"FAILED: {e}")
    import traceback
    traceback.print_exc()
"""Prints the identifier of the newest available iPhone 17 simulator, for `xcodebuild test`.

Used by .github/workflows/build.yml. Exits with an error when no such simulator exists.
"""

import json
import subprocess
import sys

listing = subprocess.run(
    ["xcrun", "simctl", "list", "devices", "available", "-j"], check=True, capture_output=True, text=True
).stdout
devices = json.loads(listing)["devices"]
for runtime in sorted(devices, reverse=True):
    for device in devices[runtime]:
        if device["name"].startswith("iPhone 17"):
            print(device["udid"])
            sys.exit(0)
sys.exit("simulator not found: iPhone 17")

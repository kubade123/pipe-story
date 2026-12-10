"""CI gate (ci.yml, android.yml): fail unless every job the plan expected succeeded and
no job failed or was cancelled. Env: NEEDS = toJSON(needs), EXPECT = job ids, space-separated.
A job the plan left out (path filter, FAST tier) may be skipped; an expected one may not."""

import json
import os
import sys

needs, expect = json.loads(os.environ["NEEDS"]), os.environ["EXPECT"].split()
bad = []
for job, v in needs.items():
    r = v["result"]
    print(f"{job:18} {r}" + ("  (expected to run)" if job in expect else ""))
    if r in ("failure", "cancelled") or (job in expect and r != "success"):
        bad.append(f"{job}: {r}")
missing = [j for j in expect if j not in needs]
if missing:
    bad.append(f"expected but not a dependency of this gate: {' '.join(missing)}")
if bad:
    sys.exit("not green: " + ", ".join(bad))
print("green")

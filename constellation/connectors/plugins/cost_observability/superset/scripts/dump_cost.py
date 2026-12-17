#!/usr/bin/env python3
"""Print cost. Usage: dump_cost.py ENDPOINT_ENV SINCE UNTIL [GROUP_BY] ['{"app": "x"}']
SINCE/UNTIL are first-of-month dates (UNTIL exclusive). Anonymous read, no token. Copy and adapt for other queries."""
import json
import sys
from datetime import date

from constellation.connectors.plugins.cost_observability.superset.plugin import SupersetCost

env, since, until = sys.argv[1:4]
group_by = sys.argv[4] if len(sys.argv) > 4 else None
scope = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}
print(json.dumps(SupersetCost(env).cost(scope, date.fromisoformat(since), date.fromisoformat(until), group_by), indent=2))

"""Optional helper: print alerts as JSON. Needs a Kerberos ticket (kinit).
Usage: poll_alerts.py APP [SINCE_ISO] [--pods a,b] [--stabilities uat,prod]"""
import argparse
import json
from datetime import datetime

from constellation.connectors.plugins.alerting.radar.plugin import RadarError, RadarPlugin

ap = argparse.ArgumentParser()
ap.add_argument("app")
ap.add_argument("since", nargs="?")
ap.add_argument("--pods", default="")
ap.add_argument("--stabilities", default="")
a = ap.parse_args()
since = datetime.fromisoformat(a.since.replace("Z", "+00:00")) if a.since else None
try:
    print(json.dumps(RadarPlugin("RADAR_URL").poll(
        {"app": a.app, "pods": a.pods, "stabilities": a.stabilities}, since), indent=2))
except (RadarError, ValueError) as exc:
    raise SystemExit(str(exc))

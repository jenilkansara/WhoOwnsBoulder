"""City of Boulder open GIS: zoning districts, public tree inventory, (canopy: fetch_canopy.py). Polite: sequential, small sleeps."""
import json, time, urllib.parse, subprocess, os
UA = "Mozilla/5.0"
S1 = "https://gis.bouldercolorado.gov/ags_svr1/rest/services"; S2 = "https://gis.bouldercolorado.gov/ags_svr2/rest/services"
def get(url, out=None):
    for i in range(4):
        r = subprocess.run(["curl", "-s", "-f", "-A", UA, "--max-time", "180"] + (["-o", out] if out else []) + [url], capture_output=True)
        if r.returncode == 0: return r.stdout
        time.sleep(2 ** i)
    raise RuntimeError(url)
def features(layer, n_hint=None):
    out = []; off = 0
    while True:
        q = urllib.parse.urlencode({"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson", "resultOffset": off, "resultRecordCount": 2000, "orderByFields": "OBJECTID"})
        fs = json.loads(get(f"{layer}/query?{q}"))["features"]; out += fs; off += len(fs)
        if len(fs) < 2000: break
        time.sleep(0.3)
    return {"type": "FeatureCollection", "features": out}
if not os.path.exists("../raw/zoning/zoning.geojson"):
  z = features(f"{S1}/plan/ZoningDistricts/MapServer/0"); json.dump(z, open("../raw/zoning/zoning.geojson", "w")); print("zoning", len(z["features"]))
if not os.path.exists("../raw/trees/trees.geojson"):
  t = features(f"{S2}/parks/TreesOpenData/FeatureServer/0"); json.dump(t, open("../raw/trees/trees.geojson", "w")); print("trees", len(t["features"]))

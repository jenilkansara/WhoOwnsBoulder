"""M4d: City of Boulder zoning capacity (ESTIMATE), tree canopy per parcel, public tree inventory.
Zoning rules (Boulder Revised Code 9-8-1 Table 8-1 intensity standards as amended by Ord. 8666, Feb 2025; state ADU law HB24-1152):
- Districts with a lot-area-per-unit or open-space-per-unit standard: allowed = floor(lot / sq ft per unit), at least 1 on a residential lot.
- Districts limited only by floor area ratio (FAR): allowed = floor(lot x FAR / 1,000 sq ft per home).
- Low-density residential lots (RR, RE, RL, RMX-1) also get one accessory dwelling unit.
- Industrial, public, agricultural, flex and enclave districts: no by-right housing estimate.
It ignores height, setbacks, parking, historic districts, site review bonuses and the duplex-near-transit rule."""
import duckdb, json, math, collections, os
import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
con = duckdb.connect("../wob.duckdb")
UNIT_SF = 1000  # assumed gross floor area per home when only FAR limits density

# sq ft of lot per home ("lot"), sq ft of open space per home ("os", used as an upper bound), or FAR
RULES = {
    "RR-1": ("lot", 30000), "RR-2": ("lot", 30000), "RE": ("lot", 7500), "RL-1": ("lot", 7000), "RL-2": ("os", 6000),
    "RMX-1": ("lot", 2500), "RMX-2": ("du_ac", 10), "RM-1": ("os", 2000), "RM-2": ("lot", 3500), "RM-3": ("lot", 3500),
    "RH-6": ("lot", 1800), "MH": ("lot", 4000),
    "RH-1": ("far", 0.67), "RH-2": ("far", 0.67), "RH-3": ("far", 1.0), "RH-4": ("far", 1.0), "RH-5": ("far", 1.5), "RH-7": ("far", 1.0),
    "BT-1": ("far", 1.0), "BT-2": ("far", 0.5), "BC-1": ("far", 1.5), "BC-2": ("far", 1.5), "BCS": ("far", 1.0),
    "BR-1": ("far", 2.0), "BR-2": ("far", 1.0), "BMS": ("far", 0.67),
    "MU-1": ("far", 0.6), "MU-2": ("far", 0.6), "MU-3": ("far", 1.0), "MU-4": ("far", 2.0), "IMS": ("far", 0.6),
    "DT-1": ("far", 1.0), "DT-2": ("far", 1.5), "DT-3": ("far", 1.7), "DT-4": ("far", 1.7), "DT-5": ("far", 1.7),
}
ADU_ZONES = {"RR-1", "RR-2", "RE", "RL-1", "RL-2", "RMX-1"}
ASSUMED = {"RH-3", "RH-7", "BR-2", "BCS"}  # no FAR in Table 8-1; 1.0 assumed
GROUP = {}  # 1 low-density residential, 2 medium/mixed residential, 3 high-density residential, 4 business/mixed use/downtown, 5 industrial, 6 public/agricultural/other
for z in ["RR-1", "RR-2", "RE", "RL-1", "RL-2"]: GROUP[z] = 1
for z in ["RMX-1", "RMX-2", "RM-1", "RM-2", "RM-3", "MH"]: GROUP[z] = 2
for z in ["RH-1", "RH-2", "RH-3", "RH-4", "RH-5", "RH-6", "RH-7"]: GROUP[z] = 3
for z in ["BT-1", "BT-2", "BC-1", "BC-2", "BCS", "BR-1", "BR-2", "BMS", "MU-1", "MU-2", "MU-3", "MU-4", "DT-1", "DT-2", "DT-3", "DT-4", "DT-5"]: GROUP[z] = 4
for z in ["IS-1", "IS-2", "IG", "IM", "IMS"]: GROUP[z] = 5
for z in ["P", "A", "E", "F"]: GROUP[z] = 6

def allowed(zone, lot, res):
    r = RULES.get(zone)
    if not r or not lot: return None, "No by-right housing estimate for this district"
    k, v = r
    if k == "lot": n = math.floor(lot / v); why = f"{v:,} sq ft of lot per home"
    elif k == "os": n = math.floor(lot / v); why = f"{v:,} sq ft of open space per home (upper bound)"
    elif k == "du_ac": n = math.floor(lot / 43560 * v); why = f"{v} homes per acre"
    else: n = math.floor(lot * v / UNIT_SF); why = f"floor area ratio {v}{' (assumed)' if zone in ASSUMED else ''} at {UNIT_SF:,} sq ft per home"
    if res and GROUP.get(zone) in (1, 2, 3): n = max(n, 1)
    if zone in ADU_ZONES and n >= 1: n += 1; why += ", plus 1 ADU"
    return n, why

# ---- parcels -> zoning district (representative point)
zf = json.load(open("../raw/zoning/zoning.geojson"))["features"]
zg = [shape(f["geometry"]).buffer(0) for f in zf]; zt = STRtree(zg)
gj = json.load(open("../raw/parcels.geojson"))["features"]
lot = dict(con.sql("select parcelno, max(lot_sqft) from prop group by 1").fetchall())
units = dict(con.sql("select parcelno, sum(coalesce(units,0)) from prop group by 1").fetchall())
isres = dict(con.sql("select parcelno, bool_or(is_res) from prop group by 1").fetchall())
rows, polys = [], {}
groups = collections.defaultdict(list)  # stacked condo parcels share one footprint: zone them once
for f in gj:
    pn = (f["properties"].get("PARCEL_NO") or "").strip(); g = f.get("geometry")
    if not pn or pn in polys or not g or not g["coordinates"]: continue
    try: s_ = shape(g).buffer(0)
    except Exception: continue
    if s_.is_empty: continue
    polys[pn] = s_
    c = s_.centroid; groups[(round(c.x, 5), round(c.y, 5), round(s_.area * 1e10))].append(pn)
# condo plats: small unit/building polygons drawn inside a common-area parcel belong to that lot
keys = list(groups.keys()); kpoly = [polys[groups[k][0]] for k in keys]; ktree = STRtree(kpoly)
parent = {}
for i, k in enumerate(keys):
    pt = kpoly[i].representative_point()
    cands = [j for j in ktree.query(pt, predicate="within") if j != i and kpoly[j].area > kpoly[i].area * 1.5]
    if cands: parent[k] = keys[max(cands, key=lambda j: kpoly[j].area)]
def root(k):
    seen = 0
    while k in parent and seen < 10: k = parent[k]; seen += 1
    return k
members = collections.defaultdict(list)
for k in keys: members[root(k)].append(k)
for key, ks in members.items():
    pns = [x for k in ks for x in groups[k]]
    s_ = polys[groups[key][0]]; pt = s_.representative_point()
    hit = [i for i in zt.query(pt, predicate="within")]
    if not hit: continue
    p = zf[hit[0]]["properties"]; z = p["ZONING"]
    area = s_.area * (111320 * math.cos(math.radians(pt.y))) * 110540 * 10.7639
    n, why = allowed(z, area, any(isres.get(x) for x in pns))
    ex = int(sum(units.get(x) or 0 for x in pns))
    for i, x in enumerate(pns):  # the whole footprint's numbers on every stacked parcel; totals count the first only
        rows.append((x, z, p["ZNDESC"], GROUP.get(z, 6), round(area), n, ex, None if n is None else max(n - ex, 0), why, i == 0, len(pns)))
_z = __import__("pandas").DataFrame(rows, columns=["parcelno", "zone", "zdesc", "zgroup", "lot_sf", "allowed", "existing", "gap", "rule", "is_primary", "n_stacked"])
con.execute("create or replace table p_zone as select * from _z")
print(con.sql("select zgroup, count(*), sum(allowed), sum(existing), sum(gap) from p_zone where is_primary group by 1 order by 1"))

# ---- canopy: share of each zoned parcel under tree canopy (2021 NAIP land cover classes 5 and 7)
meta = json.load(open("../raw/canopy/meta.json")); PX = meta["px"]; X0 = meta["x0"]; Y1 = meta["y1"]
can = np.load("../raw/canopy/canopy_z16.npy"); H, W = can.shape  # 0 no data, 1 other cover, 2 canopy
def merc(lon, lat): return lon * 20037508.34 / 180, math.log(math.tan((90 + lat) * math.pi / 360)) * 6378137
crow = []
for pn, z, *_r in rows:
    s = polys[pn]; geoms = getattr(s, "geoms", [s])
    xs, ys = [], []; rings = []
    for gg in geoms:
        ring = [merc(x, y) for x, y in gg.exterior.coords]; rings.append(ring)
    allp = [p for r in rings for p in r]
    cx0 = int((min(p[0] for p in allp) - X0) / PX); cx1 = int((max(p[0] for p in allp) - X0) / PX) + 1
    ry0 = int((Y1 - max(p[1] for p in allp)) / PX); ry1 = int((Y1 - min(p[1] for p in allp)) / PX) + 1
    if cx0 < 0 or ry0 < 0 or cx1 > W or ry1 > H or cx1 <= cx0 or ry1 <= ry0: continue
    m = Image.new("1", (cx1 - cx0, ry1 - ry0), 0); dr = ImageDraw.Draw(m)
    for r in rings: dr.polygon([((x - X0) / PX - cx0, (Y1 - y) / PX - ry0) for x, y in r], fill=1)
    mk = np.asarray(m, bool); sub = can[ry0:ry1, cx0:cx1][mk]
    n = (sub > 0).sum()
    if n >= 3: crow.append((pn, round(100 * (sub == 2).sum() / n, 1)))
_c = __import__("pandas").DataFrame(crow, columns=["parcelno", "canopy"])
con.execute("create or replace table p_canopy as select * from _c")
print(con.sql("select count(*), avg(canopy), median(canopy) from p_canopy"))

# ---- public tree inventory: points for the map + count per nearest parcel within 20 m
tf = json.load(open("../raw/trees/trees.geojson"))["features"]
pl = list(polys.keys()); ptree = STRtree([polys[k] for k in pl])
cnt = collections.Counter(); pts = []
for f in tf:
    g = f.get("geometry")
    if not g: continue
    p = f["properties"]; x, y = g["coordinates"][:2]; pt = Point(x, y)
    i = ptree.query_nearest(pt, max_distance=0.00025)
    if len(i): cnt[pl[int(i[0])]] += 1
    nm = (p.get("COMMONNAME") or "").strip()
    if "," in nm: a, b = nm.split(",", 1); nm = f"{b.strip()} {a.strip().lower()}"
    pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]},
                "properties": {k: v for k, v in {"n": nm, "l": p.get("LATINNAME") or "", "cv": p.get("CULTIVAR") or "", "g": p.get("GENUSCOM") or "",
                    "d": int(p.get("DBHINT") or 0), "lc": p.get("LEAFCYCLE") or "", "st": p.get("SITETYPE") or "", "lt": p.get("LOCTYPE") or "",
                    "o": p.get("OWNEDBY") or "", "mb": p.get("MAINTBY") or "", "nt": "" if (p.get("NOTETREE") or "Not Applicable") == "Not Applicable" else p["NOTETREE"],
                    "pj": p.get("PROJECT") or "", "id": p.get("FACILITYID") or "", "pk": p.get("PROPNAME") or ""}.items() if v not in ("", 0, None)}})
json.dump({"type": "FeatureCollection", "features": pts}, open("../raw/trees/tree_points.geojson", "w"))
_t = __import__("pandas").DataFrame(list(cnt.items()), columns=["parcelno", "n_trees"])
con.execute("create or replace table p_trees as select * from _t")
print("tree points", len(pts), "parcels with a nearby public tree", len(cnt))

"""Affordable-housing flag per account: assessor AFFORDABLE RES (deed-restricted), HUD LIHTC projects, or a nonprofit/public provider owner."""
import duckdb, json, re, sys
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
sys.path.insert(0, "."); from common import AFF_PROVIDER, norm_address
con = duckdb.connect("../wob.duckdb")
P = con.sql("select strap, parcelno, owner_name, owner_type, account_type, situs, situs_city from parcels").df().fillna("")
# 1. LIHTC (HUD Low-Income Housing Tax Credit database, Boulder County): match by address, else by point-in-parcel
L = json.load(open("../raw/lihtc_boulder.json"))
def skey(addr, city):
    k = norm_address(addr, "", city, "CO", "")[0]
    return k.split("|")[0] + "|" + city.upper() if k else None
P["skey"] = [skey(re.sub(r"\s#.*$", "", a), c) if a else None for a, c in zip(P.situs, P.situs_city)]
by_key = P.groupby("skey").parcelno.apply(set).to_dict()
gj = json.load(open("../raw/parcels.geojson"))
geoms, pns = [], []
for f in gj["features"]:
    if f.get("geometry") and f["geometry"]["coordinates"]:
        try: geoms.append(shape(f["geometry"])); pns.append(f["properties"]["PARCEL_NO"].strip())
        except Exception: pass
tree = STRtree(geoms)
lihtc_parcels = {}
for hid, name, addr, city, n, li, yr, lat, lon in L:
    hits = set()
    for part in re.split(r",| AND ", addr):
        part = part.strip()
        if re.match(r"^\d", part): hits |= by_key.get(skey(part.split("-")[0] if re.match(r"^\d+-\d+", part) else part, city), set())
    if not hits and lat:
        pt = Point(lon, lat)
        hits = {pns[i] for i in tree.query(pt, predicate="intersects")}
    for pn in hits: lihtc_parcels.setdefault(pn, []).append(name.title())
print("LIHTC projects", len(L), "matched parcels", len(lihtc_parcels))
rows = []
for r in P.itertuples():
    src = []
    if r.account_type == "AFFORDABLE RES": src.append("deed_restricted")
    # tax-credit projects are held by partnerships/LLCs/providers; never tag individually owned condos on a matched lot
    if r.parcelno in lihtc_parcels and r.owner_type not in ("person", "trust", "unknown"): src.append("lihtc")
    if AFF_PROVIDER.search(r.owner_name.upper()): src.append("provider")
    if src: rows.append((r.strap, ",".join(src), "; ".join(sorted(set(lihtc_parcels.get(r.parcelno, []))))))
import pandas as pd
A = pd.DataFrame(rows, columns=["strap", "aff_src", "lihtc_name"])
con.register("A", A); con.execute("create or replace table affordable as select * from A")
print(con.sql("""select a.aff_src, p.owner_type, count(*) n, sum(p.units) u from affordable a join parcels p using(strap) where p.is_res group by all order by 3 desc"""))

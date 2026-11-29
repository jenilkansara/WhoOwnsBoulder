"""M4/M5 build: parcel tiles (PMTiles via tippecanoe) + portfolio/leaderboard/timeline JSON for the web map."""
import duckdb, json, re, subprocess, collections, math, os
con = duckdb.connect("../wob.duckdb")
OUT = "../web"; os.makedirs(OUT, exist_ok=True)
TYPES = ["person", "trust", "llc", "partnership", "corporation", "nonprofit_hoa", "government", "unknown"]
PERSONAL_TRUST = re.compile(r"(REVOCABLE|LIVING|FAMILY|IRREVOCABLE|ESTATE OF|TRUSTEE|\bTRS?\b|\bTR\b)")

# displayed portfolios: >=3 residential parcels, at least one company owner, not homebuilder inventory
con.execute("""create or replace table shown as select * from portfolios
  where res_parcels>=3 and n_entities>=1 and not any_builder""")
shown = {r[0] for r in con.sql("select cluster from shown").fetchall()}
po = con.sql("""select strap, parcelno, owner_name, owner_type, is_res, units, total_val, acq_date, acq_price, acq_deed,
   coalesce(acq_quitclaim,false) acq_quitclaim, coalesce(acq_nominal,false) acq_nominal, cluster, situs, situs_city, mcity, mstate, account_type, a.aff_src, a.lihtc_name from parcel_owner left join affordable a using(strap)""").df()
for _c in ["situs", "situs_city", "mcity", "mstate", "acq_deed", "owner_name", "aff_src", "lihtc_name"]: po[_c] = po[_c].fillna("")

def display_name(r):
    if r.owner_type == "person": return None
    if r.owner_type == "trust" and PERSONAL_TRUST.search(r.owner_name.upper()): return None
    return r.owner_name

# ---- per-parcel attributes for tiles (one feature per parcel polygon)
by_parcel = collections.defaultdict(list)
for r in po.itertuples(): by_parcel[r.parcelno].append(r)
def pick(rs):
    rs = sorted(rs, key=lambda r: (not r.is_res, -(r.units or 0)))
    c = next((r.cluster for r in rs if r.cluster in shown), -1)
    return rs[0], c
gj = json.load(open("../raw/parcels.geojson"))
feats = []
for f in gj["features"]:
    pn = (f["properties"].get("PARCEL_NO") or "").strip()
    if not f.get("geometry") or pn not in by_parcel: continue
    r, c = pick(by_parcel[pn])
    y = r.acq_date.year if r.acq_date is not None and not (isinstance(r.acq_date, float)) and str(r.acq_date) != "NaT" else 0
    feats.append({"type": "Feature", "geometry": f["geometry"],
                  "properties": {"t": 8 if r.aff_src else TYPES.index(r.owner_type), "r": int(bool(r.is_res)), "c": int(c), "y": int(y)}})
print("tile features", len(feats))
json.dump({"type": "FeatureCollection", "features": feats}, open("/tmp/tiles_in.geojson", "w"))
subprocess.run(["tippecanoe", "-o", f"{OUT}/parcels.pmtiles", "-f", "-l", "p", "-Z", "10", "-z", "15",
                "--coalesce-densest-as-needed", "--detect-shared-borders", "--simplification=4",
                "--no-tile-size-limit", "-q", "/tmp/tiles_in.geojson"], check=True)
print("pmtiles MB", os.path.getsize(f"{OUT}/parcels.pmtiles") / 1e6)

# centroids for portfolio parcels (for bounds + list)
cent = {}
for f in gj["features"]:
    pn = (f["properties"].get("PARCEL_NO") or "").strip()
    g = f.get("geometry")
    if not g or not g["coordinates"] or not g["coordinates"][0]: continue
    ring = g["coordinates"][0] if g["type"] == "Polygon" else g["coordinates"][0][0]
    if not ring: continue
    xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
    cent[pn] = (round(sum(xs) / len(xs), 5), round(sum(ys) / len(ys), 5))

# ---- portfolios
meta = con.sql("select * from shown").df().set_index("cluster")
ev = con.sql("""select c.cluster, e.why from owner_edges e join owner_cluster c on c.owner_key=e.a
                join owner_cluster c2 on c2.owner_key=e.b where c.cluster=c2.cluster""").df()
evc = collections.defaultdict(collections.Counter)
for r in ev.itertuples():
    for t in r.why.split(","): evc[r.cluster][t] += 1
EVLABEL = {"mail": "Same tax-bill mailing address", "street": "Same mailing street address", "sosprin": "State filing principal address",
           "sosmail": "State filing mailing address", "agent_person": "Same registered agent (a person)", "agent_org": "Same registered-agent firm",
           "co": "Same 'care of' contact", "co_mgr": "Same property manager on tax bill", "deed": "Bought on the same deed", "name": "Same entity name"}
rl = con.sql("""select BOCOTAX strap, count(*) n from raw_rental where LICENSESTATUS ilike 'issued%' group by 1""").df().set_index("strap").n.to_dict()
ports = []
for cid, g in po[po.cluster.isin(shown)].groupby("cluster"):
    m = meta.loc[cid]
    names = collections.Counter()
    for r in g.itertuples():
        dn = display_name(r)
        if dn: names[dn] += 1
    if not names: continue
    title = names.most_common(1)[0][0]
    parcels = []
    for r in g.sort_values("acq_date").itertuples():
        dn = display_name(r)
        c = cent.get(r.parcelno)
        parcels.append({"s": r.strap, "a": (r.situs.title() + (", " + r.situs_city.title() if r.situs_city else "")) if dn else None,
                        "o": dn, "u": int(r.units or 0), "v": int(r.total_val or 0) if r.total_val == r.total_val else 0,
                        "d": str(r.acq_date)[:10] if str(r.acq_date) not in ("NaT", "None") else None,
                        "p": int(r.acq_price) if r.acq_price == r.acq_price and r.acq_price is not None else None,
                        "k": r.acq_deed, "q": bool(r.acq_quitclaim) or bool(r.acq_nominal), "res": bool(r.is_res),
                        "x": c[0] if c else None, "y": c[1] if c else None, "rl": int(rl.get(r.strap, 0)), "af": r.aff_src or None, "lh": r.lihtc_name or None})
    hq = collections.Counter(f"{r.mcity.title()}, {r.mstate}" for r in g.itertuples() if r.mcity)
    ports.append({"id": int(cid), "name": title.title() if title.isupper() else title, "names": [n for n, _ in names.most_common()],
                  "n_names": int(m.n_names), "n_person": int(m.n_person_names),
                  "parcels": int(m.res_parcels), "units": int(m.res_units or 0), "value": int(m.res_value or 0),
                  "conf": round(float(m.confidence), 2), "qc": round(float(m.share_qc_nominal or 0), 2),
                  "first": str(m.first_acq)[:10], "last": str(m.last_acq)[:10], "city": m.main_city.title() if m.main_city else "",
                  "hq": hq.most_common(1)[0][0] if hq else "", "evidence": {EVLABEL[k]: v for k, v in evc[cid].most_common()},
                  "rentals": int(sum(p["rl"] for p in parcels)),
                  "aff": sum(1 for p in parcels if p["af"] and p["res"]), "lihtc": sorted({n for p in parcels if p["lh"] for n in p["lh"].split("; ")}),
                  "list": parcels})
ports.sort(key=lambda p: (-p["units"], -p["parcels"]))
def _clean(o):
    if isinstance(o, float) and o != o: return None
    if isinstance(o, dict): return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list): return [_clean(v) for v in o]
    return o
ports = _clean(ports)
json.dump(ports, open(f"{OUT}/portfolios.json", "w"), separators=(",", ":"), allow_nan=False)
print("portfolios", len(ports), "json MB", os.path.getsize(f"{OUT}/portfolios.json") / 1e6)

# ---- timeline: homes bought each year 2010+ (still held today) by current owner type
tl = con.sql("""select year(acq_date) y, owner_type, count(*) n from parcels where is_res and acq_date>='2010-01-01'
   and account_type in ('RESIDENTIAL','RESIDENTIAL CONDO') group by all order by 1""").df()
T = collections.defaultdict(dict)
for r in tl.itertuples(): T[int(r.y)][r.owner_type] = int(r.n)
# share of quitclaim/nominal acquisitions into entities (portfolio restructuring signal)
qc = con.sql("""select year(acq_date) y, count(*) filter (where owner_type in ('llc','partnership','corporation') and (acq_quitclaim or acq_nominal)) n
   from parcels where is_res and acq_date>='2010-01-01' group by 1""").df()
for r in qc.itertuples(): T[int(r.y)]["entity_quitclaim_or_nominal"] = int(r.n)
bd = con.sql("select owner_type, parcels, units from read_csv('../out/m1_owner_type_breakdown_residential.csv')").df()
# breakdown with affordable housing split out of every owner type
bd2 = con.sql("""select case when a.strap is not null then 'affordable' else p.owner_type end grp, count(*) parcels, sum(p.units)::int units
   from parcels p left join affordable a using(strap) where p.is_res group by 1 order by 2 desc""").df()
tr = con.sql("""select case when a.strap is not null then 'affordable' when regexp_matches(upper(owner_name), '(REVOCABLE|LIVING|FAMILY|IRREVOCABLE|ESTATE OF|TRUSTEE|\\bTRS?\\b|\\bTR\\b|REV TR|LIV TR)') then 'family' else 'other' end k,
   count(*) parcels, sum(units)::int units from parcels p left join affordable a using(strap) where p.is_res and p.owner_type='trust' group by 1""").df()
aff_src = con.sql("""select aff_src, count(*) parcels, sum(units)::int units from affordable a join parcels p using(strap) where p.is_res group by 1 order by 2 desc""").df()
summary = {"breakdown": bd.to_dict("records"), "breakdown2": bd2.to_dict("records"), "trusts": tr.to_dict("records"),
           "affordable_sources": aff_src.to_dict("records"), "lihtc_projects": 60, "timeline": T,
           "validation": json.load(open("../out/m3_validation.json")),
           "n_portfolios": len(ports), "portfolio_parcels": sum(p["parcels"] for p in ports), "portfolio_units": sum(p["units"] for p in ports),
           "hidden": sum(1 for p in ports if p["n_names"] > 1),
           "data_date": "2026-11-28"}
json.dump(summary, open(f"{OUT}/summary.json", "w"), default=str)
print(json.dumps({k: v for k, v in summary.items() if k != "timeline"}, default=str)[:1500])

# ---- address index for search (owner names only for companies / non-family trusts; individuals never named)
cl_shown = shown
addr = {"a": [], "x": [], "y": [], "t": [], "c": [], "n": [], "f": []}; names_tab = []; nidx = {}
seen = set()
for r in po.itertuples():
    if not r.situs or not re.match(r"^\d", r.situs): continue
    c = cent.get(r.parcelno)
    if not c: continue
    a = re.sub(r"\s+", " ", r.situs.upper()).strip() + ("|" + r.situs_city.upper().strip() if r.situs_city else "")
    if a in seen: continue
    seen.add(a)
    dn = display_name(r)
    if dn and dn not in nidx: nidx[dn] = len(names_tab); names_tab.append(dn)
    addr["a"].append(a); addr["x"].append(c[0]); addr["y"].append(c[1]); addr["t"].append(TYPES.index(r.owner_type)); addr["f"].append(r.aff_src or 0)
    addr["c"].append(int(r.cluster) if r.cluster in cl_shown else -1); addr["n"].append(nidx[dn] if dn else -1)
addr["names"] = names_tab
json.dump(addr, open(f"{OUT}/addresses.json", "w"), separators=(",", ":"))
print("addresses", len(addr["a"]), "MB", os.path.getsize(f"{OUT}/addresses.json") / 1e6)

"""M4/M5 build: parcel tiles (PMTiles via tippecanoe) + portfolio/leaderboard/timeline JSON for the web map."""
import duckdb, json, re, subprocess, collections, math, os
con = duckdb.connect("../wob.duckdb")
PRIVATE = bool(os.environ.get("PRIVATE"))  # private local build: owner names not withheld; never publish
OUT = "../web_private" if PRIVATE else "../web"; os.makedirs(OUT, exist_ok=True)
TYPES = ["person", "trust", "llc", "partnership", "corporation", "nonprofit_hoa", "government", "unknown"]
UNIV = re.compile(r"REGENTS OF (THE )?UNIVERSITY|^UNIVERSITY OF COLORADO( FOUNDATION| REGENTS|$)|^NAROPA UNIVERSITY|^COLORADO STATE BOARD OF AGRICULTURE")
is_univ = lambda r: bool(UNIV.search((r.owner_name or "").upper()))
PERSONAL_TRUST = re.compile(r"(REVOCABLE|LIVING|FAMILY|IRREVOCABLE|ESTATE OF|TRUSTEE|\bTRS?\b|\bTR\b)")

# displayed portfolios: >=3 residential parcels, at least one company owner, not homebuilder inventory
con.execute("""create or replace table shown as select * from portfolios
  where res_parcels>=3 and n_entities>=1 and not any_builder""")
shown = {r[0] for r in con.sql("select cluster from shown").fetchall()}
po = con.sql("""select strap, parcelno, owner_name, owner_type, is_res, units, total_val, acq_date, acq_price, acq_deed,
   coalesce(acq_quitclaim,false) acq_quitclaim, coalesce(acq_nominal,false) acq_nominal, cluster, situs, situs_city, mcity, mstate, account_type, a.aff_src, a.lihtc_name from parcel_owner left join affordable a using(strap)""").df()
for _c in ["situs", "situs_city", "mcity", "mstate", "acq_deed", "owner_name", "aff_src", "lihtc_name"]: po[_c] = po[_c].fillna("")
# ---- public owners by kind and agency (owner name + tax-bill mailing address); on-campus business leases (possessory interests) never define a parcel's owner
PUBK = ["", "City or town", "County", "State", "Federal", "University", "School district", "Special district or authority", "Ditch or reservoir company"]
def pub_kind(name, mail):
    n = (name or "").upper(); m = (mail or "").upper()
    if UNIV.search(n) or (re.search(r"^STATE OF COLO|^STATE BOARD", n) and re.search(r"UNIV|REGENTS|\bUCB\b|CAMPUS", m)): return 5, "Naropa University" if "NAROPA" in n else "Colorado State University" if "BOARD OF AGRICULTURE" in n else "University of Colorado"
    if re.search(r"SCHOOL DIST|\bRE-?\s?\d|SCHOOL DISTRICT", n): return 6, ""
    if re.search(r"DITCH|IRRIGAT|RESERVOIR (CO|COMPANY)|RESERVOIR & IRRIG|LAND & RESERVOIR", n): return 8, ""
    if re.search(r"\b(LLC|INC|CORP|CORPORATION|LTD|LP|CREDIT UNION|MORTGAGE|SAVINGS|BANK)\b", n): return 0, ""
    if re.search(r"^UNITED STATES|^U ?S ?A\b|^U S |^USA$|DEPT OF (THE )?INTERIOR|DEPARTMENT OF (THE )?INTERIOR|DEPARTMENT OF COMMERCE|NATIONAL (INSTITUTE|OCEANIC|PARK|FOREST)|BUREAU OF", n): return 4, ""
    if re.search(r"TRANSPORTATION|HIGHWAY", n + " " + m) and re.search(r"^STATE|^COLORADO DEP|^DEPARTMENT OF TRANSP|^COLORADO DEPT|DEPT OF TRANSP|^STATE DEP", n): return 3, "Colorado Dept. of Transportation"
    if re.search(r"^STATE OF COLO|^STATE |^COLORADO STATE|^COLORADO DEP|^COLORADO DIV|^STATE BOARD", n):
        if re.search(r"LAND COMMISSIONERS", n): return 3, "State Land Board"
        if re.search(r"HIGHWAY|TRANSPORTATION", m): return 3, "Colorado Dept. of Transportation"
        if re.search(r"PARKS|WILDLIFE|NATURAL RESOURCES|6060 BROADWAY|1313 SHERMAN", m): return 3, "Colorado Parks and Wildlife / Natural Resources"
        if re.search(r"LAND COMMISSIONERS", m): return 3, "State Land Board"
        return 3, ""
    if re.search(r"HOUSING AUTHORITY|METRO(POLITAN)? DIST|\bDIST\b|DISTRICT|AUTHORITY|REGIONAL TRANSPORTATION|SANITATION|FIRE PROT|WATER (DIST|&)|LIBRARY", n): return 7, ""
    if re.search(r"^COUNTY OF|COUNTY COMMISSIONERS|^BOULDER COUNTY$|^BOULDER COUNTY ", n): return 2, ""
    if re.search(r"^CITY OF|^CITY &|^TOWN OF|MUNICIPAL", n): return 1, ""
    return 0, ""
_pm = con.sql("select strap, owner_name, concat_ws(' ', mail_to, m1, m2) mail, account_type from accounts").df()
_pm["k"] = [pub_kind(n, m) for n, m in zip(_pm.owner_name, _pm.mail)]
PUB = {r.strap: r.k for r in _pm.itertuples() if r.k[0]}
POSS = set(_pm.strap[_pm.account_type == "POSS INTEREST"])
LUSE = dict(con.sql("""select strap, arg_max(trim(landClassDscr), try_cast(GIS_sqft as double)) from raw_land where status_cd like 'A%' and landClassDscr is not null group by 1""").fetchall())
print("public accounts", collections.Counter(PUBK[v[0]] for v in PUB.values()))

def display_name(r):
    if PRIVATE: return r.owner_name or None
    if r.owner_type == "person": return None
    if r.owner_type == "trust" and PERSONAL_TRUST.search(r.owner_name.upper()): return None
    return r.owner_name

# ---- per-parcel attributes for tiles (one feature per parcel polygon)
by_parcel = collections.defaultdict(list)
for r in po.itertuples(): by_parcel[r.parcelno].append(r)
def pick(rs):
    rs = sorted(rs, key=lambda r: (r.strap in POSS, not r.is_res, -(r.units or 0), -(r.total_val or 0) if r.total_val == r.total_val else 0))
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
                  "properties": {"t": 9 if PUB.get(r.strap, (0,))[0] == 5 else 8 if r.aff_src else TYPES.index(r.owner_type), "pk": PUB.get(r.strap, (0,))[0], "r": int(bool(r.is_res)), "c": int(c), "y": int(y)}, "_pn": pn, "_strap": r.strap})
print("tile features", len(feats))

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
           "co": "Same 'care of' contact", "co_mgr": "Same property manager on tax bill", "deed": "Bought on the same deed", "name": "Same entity name",
           "batch": "Formed within a week by the same registered agent"}
rl = con.sql("""select BOCOTAX strap, count(*) n from raw_rental where LICENSESTATUS ilike 'issued%' group by 1""").df().set_index("strap").n.to_dict()
def ymd(x): return None if x is None or str(x) in ("NaT", "None", "nan", "<NA>") else str(x)[:10]
# ---- state business filings (Colorado SOS) per matched entity; agent names that are individuals are withheld publicly
ent = con.sql("""select e.*, (select first(owner_key) from owner_sos_ok o where o.entityid=e.entityid) owner_key from sos_ent e""").df()
ENTS = {}
for r in ent.itertuples():
    person_agent = isinstance(r.agent_person, str) and r.agent_person.strip()
    ag = (r.agent_person.title() if person_agent else None) if PRIVATE else ("An individual (name withheld)" if person_agent else None)
    if not ag and isinstance(r.agent_org, str): ag = r.agent_org
    ENTS[r.entityid] = {k: v for k, v in {"n": r.entityname, "ty": r.entitytype, "s": r.entitystatus, "f": ymd(r.formdate), "j": r.juris if isinstance(r.juris, str) else None,
        "ag": ag, "aa": (r.agent_addr.title() if isinstance(r.agent_addr, str) and (PRIVATE or not person_agent) else None),
        "lr": ymd(r.last_report), "ac": int(r.agent_changes or 0), "dq": int(r.delinq_events or 0), "dz": ymd(r.dissolved), "nf": int(r.n_filings or 0)}.items() if v not in (None, "", 0)}
ent_of_owner = dict(con.sql("select owner_key, first(entityid) from owner_sos_ok group by 1").fetchall())
ent_of_strap = {s_: ent_of_owner[o] for s_, o in con.sql("select strap, owner_key from strap_owner").fetchall() if o in ent_of_owner}
ents_of_cluster = collections.defaultdict(list)
for k_, c_ in con.sql("select owner_key, cluster from owner_cluster").fetchall():
    if k_ in ent_of_owner and ent_of_owner[k_] in ENTS: ents_of_cluster[c_].append(ent_of_owner[k_])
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
                  "n_names": int(m.n_names), "n_person": 0 if PRIVATE else int(m.n_person_names),
                  "parcels": int(m.res_parcels), "units": int(m.res_units or 0), "value": int(m.res_value or 0),
                  "conf": round(float(m.confidence), 2), "qc": round(float(m.share_qc_nominal or 0), 2),
                  "first": str(m.first_acq)[:10], "last": str(m.last_acq)[:10], "city": m.main_city.title() if m.main_city else "",
                  "hq": hq.most_common(1)[0][0] if hq else "", "evidence": {EVLABEL[k]: v for k, v in evc[cid].most_common()},
                  "rentals": int(sum(p["rl"] for p in parcels)),
                  "ents": sorted(set(ents_of_cluster.get(cid, [])), key=lambda e: ENTS[e].get("f") or "")[:60],
                  "aff": sum(1 for p in parcels if p["af"] and p["res"]), "lihtc": sorted({n for p in parcels if p["lh"] for n in p["lh"].split("; ")}),
                  "list": parcels})
ports.sort(key=lambda p: (-p["units"], -p["parcels"]))
def _clean(o):
    if isinstance(o, float) and o != o: return None
    if isinstance(o, dict): return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list): return [_clean(v) for v in o]
    return o
ports = _clean(ports)
json.dump(_clean(ENTS), open(f"{OUT}/entities.json", "w"), separators=(",", ":"), default=str)
print("entities", len(ENTS), "MB", os.path.getsize(f"{OUT}/entities.json") / 1e6)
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
seen = set(); addr_of_strap = {}
for r in po.assign(_poss=po.strap.isin(POSS)).sort_values("_poss", kind="stable").itertuples():
    if not r.situs or not re.match(r"^\d", r.situs): continue
    c = cent.get(r.parcelno)
    if not c: continue
    a = re.sub(r"\s+", " ", r.situs.upper()).strip() + ("|" + r.situs_city.upper().strip() if r.situs_city else "")
    if a in seen: continue
    seen.add(a)
    dn = display_name(r)
    if dn and dn not in nidx: nidx[dn] = len(names_tab); names_tab.append(dn)
    addr["a"].append(a); addr["x"].append(c[0]); addr["y"].append(c[1]); addr["t"].append(9 if PUB.get(r.strap, (0,))[0] == 5 else TYPES.index(r.owner_type)); addr["f"].append(r.aff_src or 0)
    addr["c"].append(int(r.cluster) if r.cluster in cl_shown else -1); addr["n"].append(nidx[dn] if dn else -1)
    addr_of_strap[r.strap] = len(addr["a"]) - 1
addr["names"] = names_tab
json.dump(addr, open(f"{OUT}/addresses.json", "w"), separators=(",", ":"))
print("addresses", len(addr["a"]), "MB", os.path.getsize(f"{OUT}/addresses.json") / 1e6)

# ---- property layers (assessor facts, permits, rental licenses, wildfire hazard) + street labels -> one PMTiles
import pandas as pd, numpy as np
pr = con.sql("""select p.*, a.owner_name, f.fire, l.lst from prop p join accounts a on a.strap=p.strap left join p_fire f on f.parcelno=p.parcelno left join p_permit_list l on l.strap=p.strap""").df()
CODE = con.sql("select * from p_code").df().set_index("parcelno").to_dict("index")
ZONE = con.sql("select * from p_zone").df().set_index("parcelno").to_dict("index")
CANOPY = dict(con.sql("select parcelno, canopy from p_canopy").fetchall())
NTREE = dict(con.sql("select parcelno, n_trees from p_trees").fetchall())
DEEDS = {s_: (n_, list(l_)) for s_, n_, l_ in con.sql("select strap, n_deeds, deeds from p_sales_hist").fetchall()}
for _c in ["built", "lic_units", "units", "sqft", "beds", "baths", "stories", "lot_sqft", "acres", "land_val", "bld_val", "total_val", "tax_est",
           "tax_yr", "sale_price", "fire", "pm", "n_permits", "rent", "absentee", "in_city"]:
    pr[_c] = pd.to_numeric(pr[_c].astype(object).where(pr[_c].notna(), None), errors="coerce").astype(float)
pr["pm"] = pr.pm.fillna(0); pr["rent"] = pr.rent.fillna(0); pr["in_city"] = pr.in_city.fillna(0)
pr["priv"] = (pr.owner_type == "person") | ((pr.owner_type == "trust") & pr.owner_name.fillna("").str.upper().str.contains(PERSONAL_TRUST.pattern.replace("(", "(?:", 1), regex=True))
FAMILY = PERSONAL_TRUST
def is_private_person(r):  # individuals and family trusts: never flagged or profiled on the public site
    return r.owner_type == "person" or (r.owner_type == "trust" and FAMILY.search(owner_of.get(r.strap, "").upper() or "TRUST"))
owner_of = dict(zip(po.strap, po.owner_name))
def num(x, d=0):
    try:
        return d if x is None or x != x else x
    except Exception: return d
def ymd(x): return None if x is None or str(x) in ("NaT", "None", "nan") else str(x)[:10]
pr["flag"] = (pr.rent == 4) & (PRIVATE | ~pr.priv)
pr["builtv"] = pr.built.where(pr.built > 1800)
pr["lic_exp_s"] = pr.lic_exp.astype(str).where(pr.lic_exp.notna(), None)
gb = pr.groupby("parcelno")
AG = gb.agg(n=("strap", "size"), un=("units", "sum"), sf=("sqft", "sum"), bd=("beds", "sum"), ba=("baths", "sum"), lot=("lot_sqft", "max"),
            ac=("acres", "max"), lv=("land_val", "sum"), bv=("bld_val", "sum"), tv=("total_val", "sum"), tx=("tax_est", "sum"), np_=("n_permits", "sum"),
            lic=("rent", lambda x: int((x == 1).sum())), lpr=("rent", lambda x: int((x == 2).sum())), lex=("rent", lambda x: int((x == 3).sum())),
            flg=("flag", "sum"), lu=("lic_units", "sum"), le=("lic_exp_s", "max"), yb=("builtv", "min"), fh=("fire", "max"),
            pm=("pm", lambda x: int(np.bitwise_or.reduce(x.astype(int).values))),
            pb=("bld_last", "max"), pr_=("rem_last", "max"), ps=("solar_last", "max"), pa=("adu_last", "max")).to_dict("index")
sale_last = pr.dropna(subset=["sale_date"]).sort_values("sale_date").groupby("parcelno").tail(1).set_index("parcelno")[["sale_date", "sale_price"]].to_dict("index")
ltypes = pr.dropna(subset=["lic_type"]).groupby("parcelno").lic_type.agg(lambda x: "; ".join(sorted({t for v in x for t in v.split("; ")}))).to_dict()
perm_of = collections.defaultdict(list)
for pn, l in zip(pr.parcelno, pr.lst):
    if isinstance(l, (list, np.ndarray)): perm_of[pn].extend(l)
ROW = pr.set_index("strap").to_dict("index")
first_of = pr.groupby("parcelno").strap.first().to_dict()
details = []
for k, f in enumerate(feats):
    pn = f["_pn"]; A = AG.get(pn); P = f["properties"]
    if A is None: P.update(yb=0, v=0, rs=0, pm=0, fh=0, ce=0, zc=0, zg=0, cp=0); continue
    main = ROW.get(f["_strap"]) or ROW[first_of[pn]]; mstrap = f["_strap"] if f["_strap"] in ROW else first_of[pn]
    rs = 4 if A["flg"] else 1 if A["lic"] else 2 if A["lpr"] else 3 if A["lex"] else 0
    tv = float(num(A["tv"]))
    vpu = tv / max(num(A["un"]), 1) if num(A["un"]) else tv  # assessed value per home, bucketed for styling (exact value is in layer d)
    vc = 0 if not tv else 1 + sum(vpu >= b for b in (250e3, 500e3, 750e3, 1e6, 1.5e6, 2.5e6))
    C = CODE.get(pn)
    ce = 0 if not C else (1 if C["n_code"] == 1 else 2 if C["n_code"] <= 4 else 3) + (4 if C["n_open"] else 0)
    Z = ZONE.get(pn); cv = CANOPY.get(pn)
    gap = None if not Z or Z["allowed"] != Z["allowed"] else int(Z["gap"])
    zc = 0 if gap is None else 1 if gap == 0 else 2 if gap == 1 else 3 if gap == 2 else 4 if gap <= 5 else 5 if gap <= 20 else 6
    cp = 0 if cv is None else 1 + sum(cv >= b for b in (10, 20, 35, 50))
    P.update(yb=int(num(A["yb"])), v=int(vc), rs=rs, pm=int(A["pm"]), fh=int(num(A["fh"])), ce=int(ce), zc=zc, zg=int(Z["zgroup"]) if Z else 0, cp=int(cp))
    DH = DEEDS.get(mstrap)
    sale = sale_last.get(pn)
    perms_all = sorted(perm_of.get(pn, []), key=lambda p: p["d"], reverse=True)
    show_abs = PRIVATE or not main["priv"]
    d = {"ai": addr_of_strap.get(mstrap, -1), "n": int(A["n"]), "un": int(num(A["un"])),
         "sf": int(num(A["sf"])), "bd": int(num(A["bd"])), "ba": round(float(num(A["ba"])), 2), "st": float(num(main["stories"])),
         "lot": int(num(A["lot"])), "ac": round(float(num(A["ac"])), 2), "ds": main["design"].strip().title() if isinstance(main["design"], str) else "",
         "lv": int(num(A["lv"])), "bv": int(num(A["bv"])), "tv": int(tv), "tx": int(num(A["tx"])), "ty": int(num(main["tax_yr"])),
         "sd": int(ymd(sale["sale_date"]).replace("-", "")) if sale else None, "sp": int(sale["sale_price"]) if sale else None,
         **{code: (int(str(A[col])[:4]) if ymd(A[col]) else 0) for col, code in (("pb", "pb"), ("pr_", "pr"), ("ps", "ps"), ("pa", "pa"))},
         "np": int(num(A["np_"])), "lic": int(A["lic"]), "lpr": int(A["lpr"]), "lex": int(A["lex"]), "flg": int(A["flg"]),
         "lu": int(num(A["lu"])), "le": int(ymd(A["le"]).replace("-", "")) if ymd(A["le"]) else None, "lt": ltypes.get(pn, ""),
         "nd": DH[0] if DH else 0, "sh": ";".join(DH[1]) if DH else "",
         "cn": int(C["n_code"]) if C else 0, "co": int(C["n_open"]) if C else 0, "cl": "~".join(C["code_lst"]) if C else "",
         "zn": Z["zone"] if Z else "", "za": (int(Z["allowed"]) if Z and Z["allowed"] == Z["allowed"] else -1) if Z else None, "zr": Z["rule"] if Z else "",
         "zl": int(Z["lot_sf"]) if Z else 0, "cv": cv, "nt": int(NTREE.get(pn, 0)),
         "en": ent_of_strap.get(mstrap, ""), "lc": (LUSE.get(mstrap) or "").title(), "ag": PUB.get(mstrap, (0, ""))[1],
         "ic": int(bool(main["in_city"])), "ab": int(bool(main["absentee"])) if show_abs and main["absentee"] == main["absentee"] else -1}
    d = {a: b for a, b in d.items() if b not in (None, "", 0, 0.0, "[]") or a == "ai"}
    details.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(cent.get(pn, (0, 0)))}, "properties": d})
for f in feats: f.pop("_pn", None); f.pop("_strap", None)
json.dump({"type": "FeatureCollection", "features": feats}, open("/tmp/tiles_in.geojson", "w"))
json.dump({"type": "FeatureCollection", "features": [d for d in details if d["geometry"]["coordinates"] != [0, 0]]}, open("/tmp/tiles_d.geojson", "w"))
# streets (BRETSA centerlines via Boulder County): class 1 highway, 2 arterial, 3 local, 4 other
st = json.load(open("../raw/streets.geojson")); sf = []
for f in st["features"]:
    p = f["properties"]; code = p.get("FEATURETYPECODE") or ""
    if not f.get("geometry") or code == "ROW": continue
    cls = 1 if code[:2] in ("A1", "A2") else 2 if code[:2] == "A3" else 3 if code[:2] == "A4" else 4
    sf.append({"type": "Feature", "geometry": f["geometry"], "properties": {"n": (p.get("LABELNAME") or "").strip(), "k": cls}})
json.dump({"type": "FeatureCollection", "features": sf}, open("/tmp/tiles_s.geojson", "w"))
subprocess.run(["tippecanoe", "-o", "/tmp/t_ps.pmtiles", "-f", "-Z", "10", "-z", "15",
                "-L", json.dumps({"file": "/tmp/tiles_in.geojson", "layer": "p"}), "-L", json.dumps({"file": "/tmp/tiles_s.geojson", "layer": "s"}),
                "-j", json.dumps({"s": ["any", ["<=", "k", 1], ["all", ["<=", "k", 2], [">=", "$zoom", 11]], ["all", ["<=", "k", 3], [">=", "$zoom", 13]], [">=", "$zoom", 14]]}),
                "--detect-shared-borders", "--simplification=4", "--no-feature-limit", "--no-tile-size-limit", "-q"], check=True)
subprocess.run(["tippecanoe", "-o", "/tmp/t_d.pmtiles", "-f", "-Z", "15", "-z", "15", "-r1", "-l", "d",
                "--no-feature-limit", "--no-tile-size-limit", "-q", "/tmp/tiles_d.geojson"], check=True)
subprocess.run(["tippecanoe", "-o", "/tmp/t_tr.pmtiles", "-f", "-Z", "14", "-z", "15", "-r1", "-l", "tr",
                "--no-feature-limit", "--no-tile-size-limit", "-q", "../raw/trees/tree_points.geojson"], check=True)
# three archives so the map downloads only what it draws: parcels (p, s) paint the map; details (d, the property card's
# records, 70% of street-level bytes) are read one tile at a time when a parcel is opened; trees load only when that layer is on
for src, name in (("/tmp/t_ps.pmtiles", "parcels"), ("/tmp/t_d.pmtiles", "details"), ("/tmp/t_tr.pmtiles", "trees")):
    subprocess.run(["tile-join", "-o", f"{OUT}/{name}.pmtiles", "-f", "--no-tile-size-limit", "-q", src], check=True)
    print(name, "pmtiles MB", os.path.getsize(f"{OUT}/{name}.pmtiles") / 1e6)
# legend counts for the layer panel
cnt = collections.Counter()
for f in feats:
    P = f["properties"]
    cnt[("pk", P["pk"])] += 1; cnt[("zg", P["zg"])] += 1; cnt[("cp", P["cp"])] += 1
    if not P["r"]: continue
    cnt[("ce", P["ce"])] += 1; cnt[("zc", P["zc"])] += 1; cnt[("rs", P["rs"])] += 1; cnt[("fh", P["fh"])] += 1; cnt[("v", P["v"])] += 1
    import bisect
    cnt[("yb", 0 if not P["yb"] else bisect.bisect_right([1940, 1960, 1980, 2000, 2015], P["yb"]) + 1)] += 1
    cnt[("y", 0 if not P["y"] else bisect.bisect_right([1990, 2000, 2010, 2015, 2020, 2023], P["y"]) + 1)] += 1
    top = 8 if P["pm"] & 8 else 4 if P["pm"] & 4 else 1 if P["pm"] & 1 else 2 if P["pm"] & 2 else 0
    cnt[("pmtop", top)] += 1
    for b in (1, 2, 4, 8):
        if P["pm"] & b: cnt[("pm", b)] += 1
summary["univ_parcels"] = sum(1 for f in feats if f["properties"]["t"] == 9)
summary["layer_counts"] = {f"{a}{b}": n for (a, b), n in cnt.items()}
summary["tile_parts"] = [f"tiles-{i + 1}.txt" for i in range(math.ceil(os.path.getsize(f"{OUT}/parcels.pmtiles") * 4 / 3 / 12_000_000))]
json.dump(summary, open(f"{OUT}/summary.json", "w"), default=str)
print(summary["layer_counts"])

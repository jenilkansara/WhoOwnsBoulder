"""M4b: per-account property facts for the map's property card and layers.
Assessor (buildings, land, values, sales, permits, mill levy), City of Boulder rental licenses, Boulder County wildfire hazard raster."""
import duckdb, sys, re, json
import numpy as np
from PIL import Image
sys.path.insert(0, ".")
from common import norm_address
con = duckdb.connect("../wob.duckdb")
# con.create_function("street_key", lambda l, c, st: norm_address(l or "", "", c or "", st or "", "")[0], ["VARCHAR", "VARCHAR", "VARCHAR"], "VARCHAR", null_handling="special")

# ---- buildings: finished sq ft, beds, baths (3/4 bath = 0.75), stories, year built (oldest main section)
con.execute("""create or replace table p_bld as select strap,
  sum(try_cast(TotalFinishedSF as double)) sqft, sum(try_cast(nbrBedRoom as double)) beds,
  sum(coalesce(try_cast(nbrFullBaths as double),0) + 0.75*coalesce(try_cast(nbrThreeQtrBaths as double),0) + 0.5*coalesce(try_cast(nbrHalfBaths as double),0)) baths,
  max(try_cast(Stories as double)) stories, min(nullif(try_cast(builtYear as int),0)) built,
  max(nullif(try_cast(EffectiveYear as int),0)) eff_year, first(trim(designCodeDscr)) design
  from (select distinct strap, bld_num, section_num, * exclude (strap, bld_num, section_num) from raw_buildings where status_cd like 'A%') group by 1""")
con.execute("""create or replace table p_land as select strap, max(try_cast(GIS_sqft as double)) lot_sqft, max(try_cast(GIS_acreage as double)) acres
  from raw_land where status_cd like 'A%' group by 1""")
con.execute("""create or replace table p_val as select * exclude rn from (select strap, try_cast(tax_yr as int) tax_yr,
  try_cast(LandAcutalVal as double) land_val, try_cast(bldAcutalVal as double) bld_val, try_cast(totalActualVal as double) total_val,
  try_cast(totalAssessedVal as double) assessed, row_number() over (partition by strap order by try_cast(tax_yr as int) desc) rn
  from raw_values where status_cd like 'A%') where rn=1""")
# estimated tax = assessed value x mill levy / 1000 (before credits and exemptions such as senior homestead)
con.execute("""create or replace table p_mill as select strap, max(try_cast(mill_levy as double)) mill, max(taxArea) tax_area
  from raw_owner_address where status_cd like 'A%' group by 1""")
con.execute("""create or replace table p_sale as select * exclude rn from (select strap, sale_date, price,
  row_number() over (partition by strap order by sale_date desc) rn from sales where price > 100 and sale_date is not null) where rn=1""")

# ---- permits -> four layers (building, remodel, solar, ADU)
con.execute(r"""create or replace table p_permit as select strap, issued_by, permit_num, upper(trim(permit_category)) cat,
  try_strptime(issue_dt,'%m/%d/%Y %I:%M:%S %p')::date d, try_cast(estimated_value as double) val, trim(coalesce(description,'')) descr,
  regexp_matches(upper(coalesce(description,'')||' '||permit_category), '(SOLAR|PHOTOVOLT|\bPV\b|P\.V\.)') is_solar,
  regexp_matches(upper(coalesce(description,'')), '(\bADU\b|\bOAU\b|ACCESSORY DWELLING|ACCESSORY UNIT|ACCESSORY APARTMENT|GRANNY|CARRIAGE HOUSE)') is_adu,
  upper(trim(permit_category)) in ('NEW CONSTRUCTION','ADDITION','DEMOLITION','GARAGE') is_bld,
  upper(trim(permit_category)) in ('REMODEL','BASEMENT FINISH','BATHROOM','KITCHEN','REPAIRS STRUCTURAL','REPAIRS FIRE','TENANT FINISH','PORCH','DECK') is_rem
  from raw_permits""")
con.execute("""create or replace table p_permits as select strap,
  (max(is_bld::int) + 2*max(is_rem::int) + 4*max(is_solar::int) + 8*max(is_adu::int))::int pm,
  max(d) filter (where is_bld) bld_last, max(d) filter (where is_rem) rem_last, max(d) filter (where is_solar) solar_last, max(d) filter (where is_adu) adu_last,
  count(*) n_permits
  from p_permit group by 1""")

# ---- rental licenses (City of Boulder). Status: issued > in process > expired/enforcement
con.execute("""create or replace table p_rent as select BOCOTAX strap,
  max(case when LICENSESTATUS='Issued' then 3 when LICENSESTATUS in ('Pending at Applicant','In Renewal','New','Received') then 2
           when LICENSESTATUS in ('Expired','Enforcement','Required') then 1 else 0 end) lic_rank,
  sum(coalesce(try_cast(DWELLINGUNITSONCASE as double),0)+coalesce(try_cast(ROOMINGUNITSONCASE as double),0))::int lic_units,
  max(to_timestamp(try_cast(EXPIRATIONDATE as bigint)/1000)::date) filter (where LICENSESTATUS='Issued') lic_exp,
  string_agg(distinct RENTALTYPE, '; ') lic_type, count(*) n_lic
  from raw_rental group by 1""")
# in-city tax areas: where licensed rentals actually occur (>=3% of residential accounts licensed)
con.execute("""create or replace table city_ta as select m.tax_area from accounts a join p_mill m using(strap) left join p_rent r using(strap)
  where a.is_res group by 1 having count(r.strap)::double/count(*) >= 0.03 and count(*) >= 50""")
print("in-city tax areas", con.sql("select list(tax_area) from city_ta").fetchall())

# ---- absentee owner: tax-bill address is not the property itself (house number + first 4 letters of street name, on either mailing line).
# Conservative: a PO box in the same city counts as owner-occupied (unknown), so it is never flagged.
def _k(s):
    m = re.match(r"\s*(\d+)\s*(?:[NSEW]\.?\s+)?(.*)", (s or "").upper())
    if not m: return None
    return m.group(1) + re.sub(r"[^A-Z0-9]", "", m.group(2))[:4]
acc = con.sql("select strap, situs, situs_city, m1, m2, mcity from accounts").fetchall()
ab = []
for strap, situs, sc, m1, m2, mc in acc:
    k = _k(situs)
    if not k: ab.append((strap, None)); continue
    num = re.match(r"\d+", k).group(0)
    same = k in (_k(m1), _k(m2)) or ((mc or "").upper() == (sc or "").upper() and any((_k(m) or "x").startswith(num) and len(_k(m)) > len(num) and (_k(m)[len(num)].isalpha() == k[len(num)].isalpha() if len(k) > len(num) else True) and re.match(r"\d+", _k(m)).group(0) == num for m in (m1, m2) if _k(m)))
    pobox = bool(re.search(r"\b(P\.?\s*O\.?\s*BOX|BOX)\b", f"{m1} {m2}".upper())) and (mc or "").upper() == (sc or "").upper()
    ab.append((strap, not (same or pobox)))
import pandas as pd
_ab = pd.DataFrame(ab, columns=["strap", "absentee"]); con.execute("create or replace table p_abs as select * from _ab")

con.execute("""create or replace table prop as
select a.strap, a.parcelno, a.is_res, a.owner_type, a.account_type, b.sqft, b.beds, b.baths, b.stories, coalesce(b.built, p.built) built, b.design,
  l.lot_sqft, l.acres, v.tax_yr, v.land_val, v.bld_val, coalesce(v.total_val, p.total_val) total_val, v.assessed, m.mill, m.tax_area,
  round(v.assessed*m.mill/1000) tax_est, s.sale_date, s.price sale_price,
  coalesce(pm.pm,0) pm, pm.bld_last, pm.rem_last, pm.solar_last, pm.adu_last, coalesce(pm.n_permits,0) n_permits,
  coalesce(r.lic_rank,0) lic_rank, r.lic_units, r.lic_exp, r.lic_type, ab.absentee, m.tax_area in (select tax_area from city_ta) in_city, p.units
from accounts a left join parcels p using(strap) left join p_bld b using(strap) left join p_land l using(strap) left join p_val v using(strap)
left join p_mill m using(strap) left join p_sale s using(strap) left join p_permits pm using(strap) left join p_rent r using(strap) left join p_abs ab using(strap)""")

# rental status code for the map:
# 1 licensed (issued), 2 license in process, 3 license expired/enforcement,
# 4 likely unlicensed (ESTIMATE: in city, residential home with a building, absentee owner, private owner, no license record), 0 none / not applicable
con.execute("""alter table prop add column rent int""")
con.execute("""update prop set rent = case when lic_rank=3 then 1 when lic_rank=2 then 2 when lic_rank=1 then 3
  when in_city and is_res and absentee and coalesce(built,0)>0 and account_type in ('RESIDENTIAL','RESIDENTIAL CONDO','APARTMENT','MIXED USE')
       and owner_type in ('person','trust','llc','partnership','corporation','unknown')
       and strap not in (select strap from affordable) then 4 else 0 end""")
print(con.sql("select rent, count(*) n from prop where is_res group by 1 order by 1"))
print(con.sql("select pm&1>0 bld, pm&2>0 rem, pm&4>0 solar, pm&8>0 adu, count(*) from prop group by all order by 5 desc limit 12"))

# ---- recent permits per account for the card (latest 6)
con.execute("""create or replace table p_permit_list as select strap, list({'d': strftime(d,'%Y-%m-%d'), 'c': cat, 'b': issued_by, 'v': val,
   'k': case when is_adu then 'ADU' when is_solar then 'Solar' when is_bld then 'Building' when is_rem then 'Remodel' else 'Other' end} order by d desc)[1:6] lst
   from p_permit where d is not null group by 1""")

# ---- wildfire hazard (Boulder County Land Use, 1 low .. 4 very high) sampled at parcel centroids
img = np.array(Image.open("../raw/fire/hazard.tif")); meta = json.load(open("../raw/fire/meta.json"))["extent"]
H, W = img.shape
gj = json.load(open("../raw/parcels.geojson"))
rows = []
for f in gj["features"]:
    pn = (f["properties"].get("PARCEL_NO") or "").strip(); g = f.get("geometry")
    if not pn or not g or not g["coordinates"]: continue
    ring = g["coordinates"][0] if g["type"] == "Polygon" else g["coordinates"][0][0]
    if not ring: continue
    x = sum(p[0] for p in ring) / len(ring); y = sum(p[1] for p in ring) / len(ring)
    c = int((x - meta["xmin"]) / (meta["xmax"] - meta["xmin"]) * W); r = int((meta["ymax"] - y) / (meta["ymax"] - meta["ymin"]) * H)
    v = int(img[r, c]) if 0 <= r < H and 0 <= c < W else 0
    rows.append((pn, v))
_fi = pd.DataFrame(rows, columns=["parcelno", "fire"])
con.execute("create or replace table p_fire as select parcelno, max(fire) fire from _fi group by 1")
print(con.sql("select fire, count(*) from p_fire group by 1 order by 1"))

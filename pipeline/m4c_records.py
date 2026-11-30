"""M4c: public records per parcel / entity.
- City of Boulder code enforcement cases (CC0 open data) -> parcel by point-in-polygon, address-key fallback.
- Full deed history per account from the Assessor sales file (deed type, date, price). Lender, loan amount and liens are NOT in any open source.
- Colorado SOS business filing history (casm-dbbj) -> per-entity summary (formed, status, agent, reports, agent changes, delinquency, dissolution)."""
import duckdb, json, re, collections, datetime as dt
import pandas as pd
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
con = duckdb.connect("../wob.duckdb")

# ---------------- code enforcement
ce = json.load(open("../raw/code/code_enforcement.geojson"))["features"]
gj = json.load(open("../raw/parcels.geojson"))["features"]
polys, pns = [], []
for f in gj:
    pn = (f["properties"].get("PARCEL_NO") or "").strip()
    if pn and f.get("geometry") and f["geometry"]["coordinates"]:
        try: polys.append(shape(f["geometry"]).buffer(0)); pns.append(pn)
        except Exception: pass
tree = STRtree(polys)
def _k(s):
    m = re.match(r"\s*(\d+)\s*(?:[NSEW]\.?\s+)?(.*)", (s or "").upper())
    return m.group(1) + re.sub(r"[^A-Z0-9]", "", re.sub(r"\s+(APT|UNIT|STE|#).*$", "", m.group(2)))[:6] if m else None
akey = collections.defaultdict(set)
for strap, pn, situs in con.sql("select strap, parcelno, situs from accounts where upper(situs_city)='BOULDER'").fetchall():
    k = _k(situs)
    if k and pn: akey[k].add(pn)
rows, how = [], collections.Counter()
for f in ce:
    p = f["properties"]; pt = Point(f["geometry"]["coordinates"])
    hit = [pns[i] for i in tree.query(pt, predicate="within")]
    k = _k(p.get("ADDRESS"))
    if not hit and k and k in akey: hit = sorted(akey[k])[:1]; how["address"] += 1
    elif hit: how["point"] += 1
    else: how["unmatched"] += 1; continue
    od = dt.datetime.fromtimestamp(p["OPENDATE"] / 1000, dt.UTC).date() if p.get("OPENDATE") else None
    rows.append((hit[0], p.get("WORKORDERNUMBER"), od, p.get("CATEGORY") or "Other", (p.get("SHORTDESCRIPTION") or "").strip(), p.get("STATUS") or ""))
print("code cases matched", dict(how))
_ce = pd.DataFrame(rows, columns=["parcelno", "case_no", "d", "cat", "descr", "status"])
con.execute("create or replace table p_code_case as select * from _ce")
con.execute("""create or replace table p_code as select parcelno, count(*) n_code, count(*) filter (where status='Open') n_open, max(d) code_last,
  string_agg(distinct cat, '; ' order by cat) code_cats,
  list(coalesce(strftime(d,'%Y%m%d'),'') || '|' || cat || '|' || replace(replace(descr,'|','/'),'~','-') || '|' || case when status='Open' then 'O' else 'C' end order by d desc)[1:5] code_lst
  from p_code_case group by 1""")
print(con.sql("select count(*), sum(n_code), sum(n_open) from p_code"))

# ---------------- deed history (assessor sales): last 8 conveyances per account, plats/death certificates excluded
con.execute("""create or replace table p_sales_hist as select strap, count(*) n_deeds,
  list(strftime(sale_date,'%Y%m%d') || '|' || coalesce(nullif(deed_type,''),'?') || '|' || cast(round(coalesce(price,0)) as bigint) order by sale_date desc, deed_num desc)[1:8] deeds
  from sales where sale_date is not null and coalesce(deed_type,'') not in ('PL','DC') group by 1""")
print(con.sql("select count(*), avg(n_deeds) from p_sales_hist"))

# ---------------- SOS filing history -> entity summary
h = pd.read_json("../raw/sos_hist/history.json", dtype={"entityid": str, "transactionid": str})
h["d"] = pd.to_datetime(h.effectivedate.fillna(h.receiveddate), errors="coerce").dt.date
con.execute("create or replace table sos_hist as select entityid, d, historydes, comment from h")
con.execute("""create or replace table sos_ent as
select s.entityid, s.entityname, s.entitytype, s.entitystatus, s.formdate, s.juris, s.agent_person, s.agent_org,
  trim(concat_ws(', ', s.ag1, s.agcity, s.agstate)) agent_addr,
  max(h.d) filter (where h.historydes in ('File Report','Statement of Older Periodic Report')) last_report,
  count(*) filter (where h.historydes ilike '%Registered Agent%') agent_changes,
  count(*) filter (where h.historydes ilike '%Delinquen%' or h.historydes ilike '%Reinstate%') delinq_events,
  max(h.d) filter (where h.historydes ilike 'Dissolve%' or h.historydes ilike '%Withdraw%') dissolved,
  count(h.d) n_filings
from sos s join (select distinct entityid from owner_sos_ok) o using(entityid) left join sos_hist h using(entityid)
group by all""")
print(con.sql("select entitystatus, count(*), count(last_report), sum(agent_changes>0::int) from sos_ent group by 1 order by 2 desc limit 6"))

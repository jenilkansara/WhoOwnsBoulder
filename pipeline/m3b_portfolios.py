import duckdb, re, sys
sys.path.insert(0,"."); from common import classify
con = duckdb.connect("../wob.duckdb")
from common import norm_address
import pandas as pd
P = con.sql("select strap, owner_name, m1, m2, mcity, mstate, mzip from parcels").df()
P["owner_key"] = [n.upper().strip()+"||"+(norm_address(a,b,c,d,e)[1] or "") for n,a,b,c,d,e in zip(P.owner_name,P.m1,P.m2,P.mcity,P.mstate,P.mzip)]
con.register("so", P[["strap","owner_key"]]); con.execute("create or replace table strap_owner as select * from so")
BUILDER = r"(RICHMOND AMERICAN|KB HOME|TRI POINTE|LENNAR|TAYLOR MORRISON|MERITAGE|D R HORTON|DR HORTON|PULTE|TOLL BROS|TOLL BROTHERS|CENTURY COMMUNITIES|THISTLE|BOULDER CREEK NEIGHBORHOODS|MCSTAIN|REMINGTON HOMES|DREAM FINDERS|CLAYTON PROPERTIES|NVR|BROOKFIELD RESIDENTIAL|HOMEBUILD|BUILDERS|DEVELOPMENT CORP|DEVELOPMENT INC)"
con.execute(f"""
create or replace table parcel_owner as
select p.*, o.owner_key, c.cluster, c.confidence,
  regexp_matches(upper(p.owner_name), '{BUILDER}') is_builder
from parcels p join strap_owner o using(strap)
left join owner_cluster c using(owner_key)
""")
print(con.sql("select count(*), count(cluster) from parcel_owner"), con.sql("select count(*) from parcels"))
con.execute("""
create or replace table portfolios as
select cluster, any_value(confidence) confidence,
  count(*) filter (where is_res) res_parcels, sum(units) filter (where is_res) res_units, count(*) parcels,
  sum(total_val) filter (where is_res) res_value,
  count(distinct owner_name) n_names,
  count(distinct owner_name) filter (where owner_type in ('llc','partnership','corporation')) n_entities,
  count(distinct owner_name) filter (where owner_type='person') n_person_names,
  count(*) filter (where owner_type in ('llc','partnership','corporation','trust')) entity_parcels,
  bool_or(is_builder) any_builder,
  avg((acq_quitclaim or acq_nominal)::int) filter (where is_res) share_qc_nominal,
  min(acq_date) first_acq, max(acq_date) last_acq,
  mode(situs_city) main_city
from parcel_owner where cluster is not null and owner_type not in ('government','nonprofit_hoa')
group by 1
""")
print(con.sql("""select cluster, res_parcels, res_units, n_names, n_entities, n_person_names, round(confidence,2) conf, any_builder, round(share_qc_nominal,2) qc
  from portfolios where res_parcels>=3 order by res_units desc limit 30"""))
print(con.sql("select count(*) n, sum(res_parcels), sum(res_units) from portfolios where res_parcels>=3 and (n_entities>0) and not any_builder"))

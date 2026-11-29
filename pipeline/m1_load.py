"""M1: assessor tables -> DuckDB, owner classification, owner-type breakdown."""
import duckdb, sys
sys.path.insert(0, ".")
from common import classify, norm_address, norm_entity_name
con = duckdb.connect("../wob.duckdb")
con.create_function("classify", classify, ["VARCHAR"], "VARCHAR")
con.create_function("norm_name", norm_entity_name, ["VARCHAR"], "VARCHAR")
RES = "('RESIDENTIAL','RESIDENTIAL CONDO','APARTMENT','MANUFACTURED HOME','AFFORDABLE RES','MIXED USE','AG WITH NON-INTEGRAL RES','BED & BREAK')"
con.execute(f"""
create or replace table accounts as
with o as (
  select *, row_number() over (partition by strap order by role_cd nulls last, try_cast(pct_own as double) desc) rn
  from raw_owner_address where status_cd like 'A%'
)
select strap, folio as parcelno, trim(owner_name) owner_name, trim(coalesce(mail_to,'')) mail_to,
  trim(coalesce(mailingAddr1,'')) m1, trim(coalesce(mailingAddr2,'')) m2, trim(coalesce(mailingCity,'')) mcity,
  trim(coalesce(mailingState,'')) mstate, trim(coalesce(mailingZip,'')) mzip,
  trim(concat_ws(' ', nullif(trim(str_num),''), nullif(trim(str_pfx),''), nullif(trim(str),''), nullif(trim(str_sfx),''), case when trim(coalesce(str_unit,''))<>'' then '#'||trim(str_unit) end)) situs,
  trim(city) situs_city, account_type, account_type in {RES} is_res, classify(owner_name) owner_type
from o where rn=1
""")
con.execute("""create or replace table values_ as select strap, try_cast(totalActualVal as double) total_val from raw_values""") if 'totalActualVal' in [c[0] for c in con.execute("describe raw_values").fetchall()] else None
print(con.execute("describe raw_values").fetchall())
con.execute("""create or replace table bld as select strap, sum(u) units, min(built) built from (
  select strap, bld_num, section_num, max(case when bldgClassDscr ilike '%MERCHANDIS%' or bldgClassDscr ilike '%OFFICE%' or bldgClassDscr ilike '%INDUSTR%' then 0
     else greatest(coalesce(try_cast(UnitCount as double),1),1) end) u, min(try_cast(builtYear as int)) built
  from raw_buildings where status_cd like 'A%' group by 1,2,3) group by 1""")
# Sales: parse, flag nominal / quitclaim
con.execute("""
create or replace table sales as
select strap, deedNum deed_num, try_strptime(Tdate,'%m/%d/%Y %I:%M:%S %p')::date sale_date, sales_cd, trim(deed_type) deed_type,
  try_cast(price as double) price,
  trim(deed_type) in ('QD','QJ','QC') as quitclaim,
  coalesce(try_cast(price as double),0) <= 100 as nominal
from raw_sales where status_cd like 'A%'
""")
# acquisition deed of current owner = latest deed that is not a plat / death cert / misc record
con.execute("""
create or replace table acq as
select * exclude rn from (
 select *, row_number() over (partition by strap order by sale_date desc, price desc nulls last) rn
 from sales where deed_type not in ('PL','DC','AF','CE','MT','') and sale_date is not null) where rn=1
""")
con.execute("""
create or replace table parcels as
select a.*, v.total_val, coalesce(b.units, case when a.is_res then 1 else 0 end) units, b.built,
  q.sale_date acq_date, q.price acq_price, q.deed_type acq_deed, q.deed_num acq_deed_num, q.quitclaim acq_quitclaim, q.nominal acq_nominal
from accounts a left join values_ v using(strap) left join bld b using(strap) left join acq q using(strap)
""")
bd = con.sql("""select owner_type, count(*) parcels, sum(units)::int units, round(100*count(*)/sum(count(*)) over(),1) pct_parcels,
   round(100*sum(units)/sum(sum(units)) over(),1) pct_units
   from parcels where is_res group by 1 order by 2 desc""")
print(bd); bd.write_csv("../out/m1_owner_type_breakdown_residential.csv")
con.sql("select owner_type, count(*) n from parcels group by 1 order by 2 desc").write_csv("../out/m1_owner_type_breakdown_all.csv")
print(con.sql("select owner_name, count(*) n from parcels where owner_type='person' and regexp_matches(owner_name,'(LLC|INC|TRUST|CORP|HOLDINGS|PROPERT|INVEST)') group by 1 order by 2 desc limit 10"))
print(con.sql("select owner_name, count(*) n from parcels where owner_type in ('corporation','partnership') group by 1 order by 2 desc limit 40"))

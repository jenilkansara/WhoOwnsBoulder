"""M2: address normalization (USPS Pub 28 via usaddress/scourgify) + Splink owner->SOS entity linkage."""
import duckdb, sys, re, pandas as pd
sys.path.insert(0, ".")
from common import norm_address, norm_entity_name, classify
import splink.comparison_library as cl
from splink import Linker, SettingsCreator, block_on, DuckDBAPI

con = duckdb.connect("../wob.duckdb")
con.create_function("norm_name", norm_entity_name, ["VARCHAR"], "VARCHAR")
SOS = sys.argv[1] if len(sys.argv) > 1 else "../raw/sos_entities_full.csv"

# ---- 1. Owner records (distinct owner name + mailing address) with normalized addresses
own = con.sql("select distinct owner_name, mail_to, m1, m2, mcity, mstate, mzip, owner_type from parcels").df()
na = [norm_address(r.m1, r.m2, r.mcity, r.mstate, r.mzip) for r in own.itertuples()]
own["addr_street"] = [a[0] for a in na]; own["addr_full"] = [a[1] for a in na]
own["zip5"] = own.mzip.str[:5]
own["name_norm"] = [norm_entity_name(n) for n in own.owner_name]
own["owner_key"] = own.owner_name.str.upper().str.strip() + "||" + own.addr_full.fillna("")
con.register("own_df", own); con.execute("create or replace table owners as select * from own_df")
print("owner records", len(own))

# ---- 2. SOS entities into DuckDB
con.execute(f"""create or replace table sos as select entityid::varchar entityid, entityname, norm_name(entityname) name_norm,
  principaladdress1 p1, principaladdress2 p2, principalcity pcity, principalstate pstate, principalzipcode pzip,
  mailingaddress1 ma1, mailingaddress2 ma2, mailingcity macity, mailingstate mastate, mailingzipcode mazip,
  entitystatus, entitytype, jurisdictonofformation juris,
  nullif(trim(concat_ws(' ', agentfirstname, agentmiddlename, agentlastname)),'') agent_person,
  nullif(trim(agentorganizationname),'') agent_org,
  agentprincipaladdress1 ag1, agentprincipaladdress2 ag2, agentprincipalcity agcity, agentprincipalstate agstate, agentprincipalzipcode agzip,
  try_cast(entityformdate as timestamp)::date formdate
  from read_csv('{SOS}', all_varchar=true, header=true, ignore_errors=true, strict_mode=false)""")
print("sos", con.sql("select count(*) from sos").fetchall())

# candidate SOS subset: names sharing first 2 tokens with an entity owner, or Boulder County zip / cities
con.execute("""create or replace table ent_owners as select * from owners where owner_type in ('llc','partnership','corporation','nonprofit_hoa')""")
con.execute("""create or replace table sos_cand as
 with k as (select distinct array_to_string(list_slice(string_split(name_norm,' '),1,2),' ') k2 from ent_owners where name_norm<>'')
 select s.* from sos s where array_to_string(list_slice(string_split(s.name_norm,' '),1,2),' ') in (select k2 from k)
 union
 select s.* from sos s where left(coalesce(s.pzip,''),5) in (select distinct zip5 from ent_owners) and s.entitytype not in ('DNC','FNC')
""")
sc = con.sql("select * from sos_cand").df()
print("sos candidates", len(sc))
def addr_cols(df, a1, a2, c, s, z, pre):
    r = [norm_address(*t) for t in zip(df[a1].fillna(''), df[a2].fillna(''), df[c].fillna(''), df[s].fillna(''), df[z].fillna(''))]
    df[pre+"_street"] = [x[0] for x in r]; df[pre+"_full"] = [x[1] for x in r]
addr_cols(sc, "p1","p2","pcity","pstate","pzip","p"); addr_cols(sc, "ma1","ma2","macity","mastate","mazip","ma"); addr_cols(sc, "ag1","ag2","agcity","agstate","agzip","ag")
con.register("sc_df", sc); con.execute("create or replace table sos_cand as select * from sc_df")

# ---- 3. Splink link_only: assessor entity owners  <->  SOS candidates
L = con.sql("select owner_key unique_id, name_norm, addr_street, addr_full, zip5 from ent_owners where name_norm<>''").df()
R = con.sql("""select entityid unique_id, name_norm, coalesce(ma_street,p_street) addr_street, coalesce(ma_full,p_full) addr_full,
              left(coalesce(mazip,pzip,''),5) zip5, p_street alt_street from sos_cand where name_norm<>''""").df()
L["alt_street"] = L["addr_street"]
db = DuckDBAPI(connection=duckdb.connect())
settings = SettingsCreator(
    link_type="link_only",
    comparisons=[
        cl.JaroWinklerAtThresholds("name_norm", [0.97, 0.92, 0.85]).configure(term_frequency_adjustments=True),
        cl.CustomComparison(output_column_name="address", comparison_levels=[
            {"sql_condition": "addr_street_l IS NULL OR addr_street_r IS NULL", "is_null_level": True, "label_for_charts": "null"},
            {"sql_condition": "addr_full_l = addr_full_r", "label_for_charts": "exact incl unit"},
            {"sql_condition": "addr_street_l = addr_street_r OR addr_street_l = alt_street_r", "label_for_charts": "same street address"},
            {"sql_condition": "ELSE", "label_for_charts": "different"}]),
        cl.ExactMatch("zip5"),
    ],
    blocking_rules_to_generate_predictions=[
        block_on("addr_street"),                     # normalized mailing address
        "l.addr_street = r.alt_street",              # mailing vs SOS principal
        block_on("name_norm"),
        "substr(l.name_norm,1,8) = substr(r.name_norm,1,8) and l.zip5 = r.zip5",
    ],
    retain_intermediate_calculation_columns=False,
    additional_columns_to_retain=[],
)
Ls = db.register(L, dataset_display_name="assessor"); Rs = db.register(R, dataset_display_name="sos")
linker = Linker([Ls, Rs], settings)
linker.training.estimate_probability_two_random_records_match([block_on("name_norm")], recall=0.8)
linker.training.estimate_u_using_random_sampling(max_pairs=3e6)
linker.training.estimate_parameters_using_expectation_maximisation(block_on("addr_street"))
linker.training.estimate_parameters_using_expectation_maximisation(block_on("name_norm"))
pred = linker.inference.predict(threshold_match_probability=0.5).as_pandas_dataframe()
pred = pred.rename(columns={"unique_id_l": "owner_key", "unique_id_r": "entityid"})
lk=set(L.unique_id)
if not pred.owner_key.astype(str).isin(lk).any():
    pred = pred.rename(columns={"owner_key": "entityid", "entityid": "owner_key"})
pred["entityid"]=pred.entityid.astype(str)
pred = pred[["owner_key", "entityid", "match_probability", "match_weight"]]
linker.misc.save_model_to_json("../out/m2_splink_model.json", overwrite=True)
con.register("pred_df", pred)
# best SOS entity per owner (ties -> active, newest)
con.execute("""create or replace table owner_sos as
 select * exclude rn from (select p.*, s.entityname, s.entitystatus, s.formdate,
   row_number() over (partition by owner_key order by match_probability desc, (s.entitystatus in ('Good Standing','Exists','Noncompliant')) desc, s.formdate desc) rn
   from pred_df p join sos_cand s using(entityid)) where rn=1""")
print(con.sql("""select count(*) owners, sum((match_probability>=0.9)::int) p90, sum((match_probability>=0.99)::int) p99 from owner_sos"""))
print(con.sql("""select count(*) from ent_owners"""))
con.sql("select * from owner_sos order by random() limit 25").show(max_width=250)

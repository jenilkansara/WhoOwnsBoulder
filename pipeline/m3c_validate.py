"""M3 validation: held-out name-family recall, evidence-supported precision sample, rental-license coherence."""
import duckdb, re, random, itertools, collections, pandas as pd, json
con = duckdb.connect("../wob.duckdb")
res = {}
o = con.sql("""select o.owner_key, o.name_norm, o.owner_type, c.cluster from owners o join owner_cluster c using(owner_key)
               where o.owner_type in ('llc','partnership','corporation')""").df().drop_duplicates("owner_key")
ROMAN = r"\b(I{1,3}|IV|V|VI{1,3}|IX|X|XI{1,3})\b"
def stem(n):
    if not n or re.match(r"^\d", n): return None
    s = re.sub(ROMAN, " ", n); s = re.sub(r"\b\d+[A-Z]{0,2}\b", " ", s); s = re.sub(r"\b(ET AL|SERIES|FUND|PHASE|NO)\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s.split()) >= 2 and s != n else None
o["stem"] = o.name_norm.map(stem)
fam = o.dropna(subset=["stem"]).groupby("stem").filter(lambda g: 2 <= g.name_norm.nunique() <= 10)
pairs = same = 0
for s, g in fam.groupby("stem"):
    g = g.drop_duplicates("name_norm")
    for a, b in itertools.combinations(g.itertuples(), 2):
        pairs += 1; same += a.cluster == b.cluster
res["name_family_pairs"] = pairs; res["name_family_recall"] = round(same / pairs, 3) if pairs else None
print("held-out name-family recall", same, "/", pairs)

# precision proxy on a 200-cluster stratified sample
cl = con.sql("""select c.cluster, count(*) n_owner_records, any_value(c.confidence) conf from owner_cluster c group by 1 having count(*)>1""").df()
port = con.sql("select cluster, res_parcels from portfolios").df()
cl = cl.merge(port, on="cluster", how="left")
cl = cl[cl.res_parcels >= 2]
random.seed(7)
bins = [(2, 2), (3, 4), (5, 9), (10, 10**6)]
parts=[]; left=200
for i,(lo,hi) in enumerate(bins[::-1]):
    pool=cl[(cl.n_owner_records >= lo) & (cl.n_owner_records <= hi)]
    k=min(len(pool), left//(len(bins)-i)); parts.append(pool.sample(k, random_state=7)); left-=k
samp = pd.concat(parts)
e = con.sql("select e.*, ca.cluster ca, cb.cluster cb from owner_edges e join owner_cluster ca on ca.owner_key=e.a join owner_cluster cb on cb.owner_key=e.b where ca.cluster=cb.cluster").df()
STRONG = {"deed", "co", "name", "sosmail", "agent_person"}
rows = []
for r in samp.itertuples():
    ee = e[e.ca == r.cluster]
    types = [set(w.split(",")) for w in ee.why]
    tier = ["strong" if (len(t - {"street"}) >= 2 or bool(t & STRONG)) else "address" if "mail" in t else "weak" for t in types]
    names = con.sql(f"select string_agg(distinct case when o.owner_type='person' then '[person]' when o.owner_type='trust' then '[trust]' else o.owner_name end, ' ; ') from owners o join owner_cluster c using(owner_key) where c.cluster={r.cluster}").fetchall()[0][0]
    rows.append(dict(cluster=r.cluster, owner_records=r.n_owner_records, res_parcels=r.res_parcels, confidence=round(r.conf, 3),
                     edges=len(types), edge_evidence="|".join(sorted(set(ee.why))),
                     auto_label=("strong" if all(x=="strong" for x in tier) else "address" if all(x in ("strong","address") for x in tier) else "weak"),
                     names=names[:500], human_label="", notes=""))
lab = pd.DataFrame(rows); lab.to_csv("../out/m3_labeled_sample_200.csv", index=False)
res["sample_clusters"] = len(lab)
res["sample_evidence_tiers"] = lab.auto_label.value_counts(normalize=True).round(3).to_dict()
print("evidence tiers in sample:", res["sample_evidence_tiers"])

# rental-license coherence: do licensed rentals in one portfolio share a professional licence holder (property manager)?
rl = con.sql("""select r.BOCOTAX strap, upper(coalesce(nullif(PROFESSIONALLICENSEHOLDERCMPNY,''), PROFESSIONALLICENSEHOLDERNAME)) pm, p.cluster
   from raw_rental r join parcel_owner p on p.strap=r.BOCOTAX where r.LICENSESTATUS ilike 'issued%' and p.cluster is not null""").df().dropna(subset=["pm"])
def share_same(df):
    # cluster-level: share of portfolios (>=2 licensed rentals) whose most common manager handles >=50% of its rentals
    t = s = 0
    for c, g in df.groupby("cluster"):
        if len(g) < 2: continue
        t += 1; s += g.pm.value_counts().iloc[0] / len(g) >= 0.5
    return s, t
s, t = share_same(rl)
shuf = rl.copy(); shuf["pm"] = shuf.pm.sample(frac=1, random_state=1).values; s0, t0 = share_same(shuf)
res["rental_pairs"] = t; res["rental_same_manager"] = round(s / t, 3) if t else None; res["rental_same_manager_random_baseline"] = round(s0 / t0, 3) if t0 else None
print("rental pairs within portfolios sharing a manager:", res["rental_same_manager"], "baseline", res["rental_same_manager_random_baseline"])
json.dump(res, open("../out/m3_validation.json", "w"), indent=1); print(res)

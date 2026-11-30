"""M3: evidence graph -> weighted owner graph -> Leiden (CPM) clusters with confidence."""
import duckdb, math, re, sys, collections, json
import igraph as ig, leidenalg as la
import pandas as pd
sys.path.insert(0, "."); from common import norm_address
con = duckdb.connect("../wob.duckdb")

BASE = {"deed": 3.0, "co": 2.0, "mail": 2.0, "sosmail": 2.0, "sosprin": 1.5, "agent_person": 1.2, "agent_org": 0.5, "name": 3.0, "street": 0.6}
MAXDEG = {"agent_org": 25, "agent_person": 60, "co": 150, "mail": 150, "sosmail": 150, "sosprin": 150, "street": 80, "deed": 400, "name": 400}
GENERIC_CO = re.compile(r"TAX (DEPT|DEPARTMENT|SERVICE)|PROPERTY TAX|ATTN|ACCOUNTS PAYABLE|^C/O$|CORELOGIC|LERETA|RYAN LLC|DUCHARME|ASSESSMENT|ESCROW")
MGR_CO = re.compile(r"MANAGEMENT|MGMT|REALTY|PROPERTY SERVICES|PROPERTIES INC")

own = con.sql("""select o.owner_key, o.owner_name, o.owner_type, o.name_norm, o.addr_full, o.addr_street, o.mail_to
                 from owners o""").df()
# owner records that hold >=1 parcel; government/HOA excluded from portfolios but kept out of graph entirely
own = own.drop_duplicates("owner_key")
own = own[~own.owner_type.isin(["government", "nonprofit_hoa", "unknown"])].reset_index(drop=True)
ev = collections.defaultdict(set)   # node -> set(owner_key)
for r in own.itertuples():
    k = r.owner_key
    if r.owner_type != "person":
        ev[("name", r.name_norm)].add(k)                  # same entity, different mailing addresses
    if r.addr_full: ev[("mail", r.addr_full)].add(k)
    if r.addr_street: ev[("street", r.addr_street)].add(k)
    co = re.sub(r"^(C/O|ATTN:?)\s*", "", (r.mail_to or "").upper()).strip()
    if co and not GENERIC_CO.search(r.mail_to.upper()):
        ev[("co_mgr" if MGR_CO.search(co) else "co", re.sub(r"[^A-Z0-9 ]", "", co))].add(k)
BASE["co_mgr"] = 0.8; MAXDEG["co_mgr"] = 60

# SOS evidence (only for confidently matched owners)
sos = con.sql("""select m.owner_key, s.p_full, s.ma_full, s.agent_person, s.agent_org, s.ag_full
                 from owner_sos_ok m join sos_cand s using(entityid)""").df().astype(object).where(lambda d: d.notna(), None)
for r in sos.itertuples():
    if r.p_full: ev[("mail", r.p_full)].add(r.owner_key) if False else ev[("sosprin", r.p_full)].add(r.owner_key)
    if r.ma_full: ev[("sosmail", r.ma_full)].add(r.owner_key)
    if r.agent_person: ev[("agent_person", r.agent_person.upper() + "|" + (r.ag_full or ""))].add(r.owner_key)
    elif r.agent_org: ev[("agent_org", r.agent_org.upper())].add(r.owner_key)
# batch formation: entities registered by the same agent within 7 days of each other (one organizer setting up several LLCs)
bf = con.sql("""select m.owner_key, s.formdate, coalesce(upper(s.agent_person) || '|' || coalesce(upper(s.ag1),''), upper(s.agent_org)) ag
                from owner_sos_ok m join sos s using(entityid) where s.formdate is not null
                  and coalesce(s.agent_person, s.agent_org) is not null""").df().sort_values(["ag", "formdate"])
_prev = (None, None); _bid = 0
for r in bf.itertuples():
    if r.ag != _prev[0] or (r.formdate - _prev[1]).days > 7: _bid += 1
    ev[("batch", f"{r.ag}#{_bid}")].add(r.owner_key); _prev = (r.ag, r.formdate)
BASE["batch"] = 1.0; MAXDEG["batch"] = 20
# SOS principal/mailing address equal to another owner's assessor mailing address -> same node
for (t, v), ks in list(ev.items()):
    if t in ("sosprin", "sosmail") and ("mail", v) in ev:
        ev[("mail", v)] |= ks

# multi-parcel acquisition deeds: one instrument conveying several parcels to the current owner(s)
deeds = con.sql("""select p.acq_deed_num, o.owner_key from parcels p
   join owners o on o.owner_name=p.owner_name and o.m1=p.m1 and coalesce(o.m2,'')=coalesce(p.m2,'') and o.mzip=p.mzip
   where p.acq_deed_num<>'' and p.acq_deed not in ('PL')""").df()
for d, g in deeds.groupby("acq_deed_num"):
    ks = set(g.owner_key)
    if len(ks) > 1: ev[("deed", d)] |= ks

# ---- project to owner-owner graph with IDF-style hub damping
idx = {k: i for i, k in enumerate(own.owner_key)}
W = collections.defaultdict(float); WHY = collections.defaultdict(set)
dropped = collections.Counter()
for (t, v), ks in ev.items():
    ks = [k for k in ks if k in idx]
    n = len(ks)
    if n < 2: continue
    if n > MAXDEG[t]: dropped[t] += 1; continue
    w = BASE[t] / math.log2(1 + n) * (1.0 if n < 4 else 0.9)
    ks = sorted(ks)
    if n > 60:   # star-ify big hubs to keep edge count linear (anchor = first key)
        pairs = [(ks[0], k) for k in ks[1:]]
    else:
        pairs = [(a, b) for i, a in enumerate(ks) for b in ks[i+1:]]
    for a, b in pairs:
        W[(idx[a], idx[b])] += w; WHY[(idx[a], idx[b])].add(t)
print("evidence nodes", len(ev), "dropped hubs", dict(dropped))
# an edge needs >=1.0 total weight; a single weak street/agent_org co-occurrence is not enough
E = [(a, b, w) for (a, b), w in W.items() if w >= 1.0 and not (WHY[(a, b)] <= {"street", "agent_org", "batch"})]
g = ig.Graph(n=len(own), edges=[(a, b) for a, b, _ in E]); g.es["weight"] = [w for *_, w in E]
g.es["p"] = [1 - math.exp(-w) for *_, w in E]
print("graph", g.vcount(), g.ecount())
part = la.find_partition(g, la.CPMVertexPartition, weights="weight", resolution_parameter=0.15, n_iterations=10, seed=42)
own["cluster"] = part.membership
cc = g.connected_components(); own["component"] = cc.membership

# cluster confidence = geometric mean of max-spanning-tree edge probabilities (1.0 for singletons)
conf = {}
for cid, members in enumerate(part):
    if len(members) == 1: conf[cid] = 1.0; continue
    sg = g.subgraph(members)
    if sg.ecount() == 0: conf[cid] = 0.0; continue
    mst = sg.spanning_tree(weights=[-w for w in sg.es["weight"]])
    ps = mst.es["p"]
    conf[cid] = math.exp(sum(math.log(max(p, 1e-6)) for p in ps) / len(ps)) if ps else 0.0
own["confidence"] = own.cluster.map(conf)
con.register("own_cl", own[["owner_key", "cluster", "component", "confidence"]])
con.execute("create or replace table owner_cluster as select * from own_cl")
# edges table for evidence display
ed = pd.DataFrame([(own.owner_key[a], own.owner_key[b], w, ",".join(sorted(WHY[(a, b)]))) for a, b, w in E], columns=["a", "b", "w", "why"])
con.register("ed", ed); con.execute("create or replace table owner_edges as select * from ed")
print(con.sql("""select n, count(*) clusters from (select cluster, count(*) n from owner_cluster group by 1) group by 1 order by 1 limit 12"""))
print("components>1:", sum(1 for c in cc if len(c) > 1), "clusters>1:", sum(1 for c in part if len(c) > 1), "largest cc:", max(len(c) for c in cc), "largest cluster:", max(len(c) for c in part))

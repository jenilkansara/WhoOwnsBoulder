"""Colorado SOS Business Entity Transaction History (data.colorado.gov casm-dbbj, public domain) for the entities matched to Boulder owners.
Batches of 150 entity ids, one request at a time (well under Socrata's limits)."""
import duckdb, json, time, urllib.request, urllib.parse
con = duckdb.connect("../wob.duckdb", read_only=True)
ids = [r[0] for r in con.sql("select distinct entityid::varchar from owner_sos_ok").fetchall()]
out = []
for i in range(0, len(ids), 150):
    w = "entityid in (" + ",".join(f"'{x}'" for x in ids[i:i + 150]) + ")"
    q = urllib.parse.urlencode({"$where": w, "$limit": 50000, "$select": "entityid,transactionid,historydes,comment,receiveddate,effectivedate,name"})
    for t in range(4):
        try: out += json.load(urllib.request.urlopen("https://data.colorado.gov/resource/casm-dbbj.json?" + q, timeout=120)); break
        except Exception as e: time.sleep(3 * (t + 1))
    time.sleep(0.3)
json.dump(out, open("../raw/sos_hist/history.json", "w"))
print(len(ids), "entities", len(out), "transactions")

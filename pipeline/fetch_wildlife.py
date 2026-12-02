"""Raw inputs for the wildlife layer (m4f_wildlife.py) -> ../raw/wildlife/.
1. City of Boulder boundary (Boulder County GIS, municipal zoning layer XBO).
2. iNaturalist: research-grade animal observations in place 8547 (City of Boulder), CC0/CC-BY/CC-BY-NC, via the v1 API.
3. eBird: the eBird Basic Dataset as published on GBIF (dataset 4fa7b334-ce0d-4e88-aaae-2e0c138d049e, CC-BY), scanned from
   GBIF's monthly Parquet snapshot on AWS Open Data (s3://gbif-open-data-us-east-1/occurrence/<snapshot>/) for the city bbox.
   Cite the snapshot per its citation.txt. ~10k files; ~25 min with 24 threads.
4. Taxa: common names, order and a CC-licensed default photo per species from iNaturalist; GBIF vernacular names as fallback.
Usage: python3 fetch_wildlife.py [snapshot=2026-12-01]"""
import json, os, sys, time, glob, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
R = "../raw/wildlife"; os.makedirs(R, exist_ok=True)
SNAP = sys.argv[1] if len(sys.argv) > 1 else "2026-12-01"
UA = {"User-Agent": "whoownsboulder-pipeline"}
EBIRD = "4fa7b334-ce0d-4e88-aaae-2e0c138d049e"
S, N, W, E = 39.94, 40.11, -105.32, -105.16
ICON = "Aves,Amphibia,Reptilia,Mammalia,Actinopterygii,Mollusca,Arachnida,Insecta,Animalia"
def get(url, tries=5):
    for a in range(tries):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60))
        except Exception as e: err = e; time.sleep(5 * (a + 1))
    raise RuntimeError(f"{url}: {err}")

# 1. boundary
if not os.path.exists(f"{R}/boulder_city.geojson"):
    q = urllib.parse.urlencode({"where": "ZONECLASS='XBO'", "outFields": "ZONECLASS", "outSR": 4326, "f": "geojson"})
    json.dump(get(f"https://maps.bouldercounty.org/arcgis/rest/services/PLANNING/LUC_ZoningDistricts_DQMunicipalities/MapServer/0/query?{q}"), open(f"{R}/boulder_city.geojson", "w"))

# 2. iNaturalist
if not os.path.exists(f"{R}/inat_obs.json"):
    B = (f"https://api.inaturalist.org/v1/observations?place_id=8547&quality_grade=research&license=cc0,cc-by,cc-by-nc"
         f"&iconic_taxa={ICON}&per_page=200&order_by=id&order=asc")
    keep, last = [], 0
    while True:
        Rs = get(B + f"&id_above={last}")["results"]
        if not Rs: break
        for o in Rs:
            t = o.get("taxon") or {}
            keep.append({"id": o["id"], "loc": o.get("location"), "obscured": o.get("obscured"), "geoprivacy": o.get("geoprivacy"),
                "taxon_geoprivacy": o.get("taxon_geoprivacy"), "acc": o.get("public_positional_accuracy"), "license": o.get("license_code"),
                "date": o.get("observed_on"), "taxon_id": t.get("id"), "rank": t.get("rank"), "name": t.get("name"),
                "common": t.get("preferred_common_name"), "iconic": t.get("iconic_taxon_name"), "captive": o.get("captive")})
        last = Rs[-1]["id"]; time.sleep(1.0)  # iNat asks for <= 1 request/s
    json.dump(keep, open(f"{R}/inat_obs.json", "w")); print("iNat", len(keep))

# 3. eBird via GBIF snapshot on S3
if not os.path.exists(f"{R}/ebird.parquet"):
    import pyarrow as pa, pyarrow.parquet as pq, pyarrow.fs as pafs, pyarrow.compute as pc
    fs = pafs.S3FileSystem(anonymous=True, region="us-east-1")
    base = f"gbif-open-data-us-east-1/occurrence/{SNAP}/occurrence.parquet/"
    cols = ["gbifid", "datasetkey", "decimallatitude", "decimallongitude", "coordinateuncertaintyinmeters", "specieskey", "species",
            "class", "order", "family", "year", "month", "day", "basisofrecord", "occurrencestatus", "license"]
    tmp = f"{R}/_gbif_parts"; os.makedirs(tmp, exist_ok=True)
    def one(name):
        o = f"{tmp}/{name}.parquet"
        if os.path.exists(o) or os.path.exists(o + ".none"): return
        for a in range(4):
            try:
                pf = pq.ParquetFile(base + name, filesystem=fs)
                t = pf.read(columns=["datasetkey", "decimallatitude", "decimallongitude"])
                la, lo = t["decimallatitude"], t["decimallongitude"]
                m = pc.and_(pc.equal(t["datasetkey"], EBIRD), pc.and_(pc.and_(pc.greater_equal(la, S), pc.less_equal(la, N)), pc.and_(pc.greater_equal(lo, W), pc.less_equal(lo, E))))
                if not (pc.sum(m).as_py() or 0): open(o + ".none", "w").close(); return
                pq.write_table(pf.read(columns=cols).filter(m), o); return
            except Exception as e: err = e; time.sleep(2 * (a + 1))
        raise RuntimeError(f"{name}: {err}")
    names = sorted(i.base_name for i in fs.get_file_info(pafs.FileSelector(base)))
    with ThreadPoolExecutor(24) as ex: list(ex.map(one, names))
    pq.write_table(pa.concat_tables([pq.read_table(f) for f in sorted(glob.glob(f"{tmp}/*.parquet"))]), f"{R}/ebird.parquet")

# 4. taxa: names, order, CC photo
if not os.path.exists(f"{R}/taxa.json"):
    import pandas as pd
    TX = {}
    def add(t, order=None):
        ph = t.get("default_photo") or {}
        ok = (ph.get("license_code") or "").startswith("cc")
        TX[t["name"]] = {"c": t.get("preferred_common_name"), "g": t.get("iconic_taxon_name"), "tid": t["id"],
                         "o": order or ("Strigiformes" if 19350 in (t.get("ancestor_ids") or []) else None),
                         "ph": (ph.get("medium_url") or (ph.get("url") or "").replace("/square.", "/medium.")) if ok else None,
                         "cr": ph.get("attribution") if ok else None}
    def counts(q):
        page = 1
        while True:
            d = get(f"https://api.inaturalist.org/v1/observations/species_counts?{q}&per_page=500&page={page}")
            for r in d["results"]:
                if r["taxon"]["name"] not in TX: add(r["taxon"])
            print("taxa", q[:40], page, len(TX), flush=True)
            if page * 500 >= d["total_results"]: break
            page += 1; time.sleep(1.0)
    counts(f"place_id=8547&quality_grade=research&iconic_taxa={ICON}")           # every species in the iNat records
    counts("lat=40.015&lng=-105.27&radius=40&iconic_taxa=Aves&quality_grade=research")  # the Front Range bird list, for eBird-only species
    eb = pd.read_parquet(f"{R}/ebird.parquet", columns=["species", "order"]).dropna().drop_duplicates("species")
    for s, o in zip(eb.species, eb.order):
        if s in TX: TX[s]["o"] = o; continue
        r = get("https://api.inaturalist.org/v1/taxa?" + urllib.parse.urlencode({"q": s, "per_page": 5}))["results"]
        hit = next((t for t in r if t["name"] == s), None) or next((t for t in r if t.get("matched_term") == s), None)
        if hit:
            add(hit, o); TX[s] = TX.pop(hit["name"])
        else:
            g = get("https://api.gbif.org/v1/species/match?" + urllib.parse.urlencode({"name": s}))
            vn = get(f"https://api.gbif.org/v1/species/{g['usageKey']}/vernacularNames?limit=50")["results"] if g.get("usageKey") else []
            TX[s] = {"c": next((v["vernacularName"] for v in vn if v.get("language") == "eng"), None), "g": "Aves", "o": o, "ph": None, "cr": None, "tid": 0}
        print("lookup", s, "->", TX[s]["c"], flush=True); time.sleep(1.0)
    json.dump(TX, open(f"{R}/taxa.json", "w")); print("taxa", len(TX))
# 4b. species whose default photo is not CC-licensed: take the first CC-licensed photo from the taxon's photo set
TX = json.load(open(f"{R}/taxa.json"))
need = [v["tid"] for v in TX.values() if v.get("tid") and not v.get("ph") and not v.get("ph_tried")]
by = {v["tid"]: v for v in TX.values() if v.get("tid")}
for i in range(0, len(need), 30):
    for t in get("https://api.inaturalist.org/v1/taxa/" + ",".join(map(str, need[i:i + 30])))["results"]:
        v = by.get(t["id"]); v["ph_tried"] = 1
        ph = next((x["photo"] for x in t.get("taxon_photos") or [] if (x["photo"].get("license_code") or "").startswith("cc")), None)
        if ph: v["ph"] = ph.get("medium_url") or ph["url"].replace("/square.", "/medium."); v["cr"] = ph.get("attribution")
    time.sleep(1.0)
json.dump(TX, open(f"{R}/taxa.json", "w"))
print("fetch_wildlife done", sum(1 for v in TX.values() if v.get("ph")), "of", len(TX), "with a CC photo")

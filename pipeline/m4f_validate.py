"""Check the wildlife inputs against the live iNaturalist and GBIF APIs -> ../out/wildlife_validation.json.
1. iNat total for the same query (research grade, CC0/BY/BY-NC, animals, place 8547) vs records fetched.
2. iNat counts inside 6 hex bounding boxes (what iNaturalist's own map shows for that box) vs our raw records in the same box.
3. iNat top-15 species counts vs ours.
4. GBIF eBird dataset count for the city bbox (live index) vs our snapshot scan, by year."""
import json, time, urllib.request, urllib.parse, random
import h3, pandas as pd
R = "../raw/wildlife"; UA = {"User-Agent": "whoownsboulder-pipeline"}
ICON = "Aves,Amphibia,Reptilia,Mammalia,Actinopterygii,Mollusca,Arachnida,Insecta,Animalia"
Q = f"place_id=8547&quality_grade=research&license=cc0,cc-by,cc-by-nc&iconic_taxa={ICON}"
def get(u):
    for a in range(5):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60))
        except Exception as e: err = e; time.sleep(5 * (a + 1))
    raise RuntimeError(err)
inat = json.load(open(f"{R}/inat_obs.json"))
out = {}
api_total = get(f"https://api.inaturalist.org/v1/observations?{Q}&per_page=0")["total_results"]
out["inat_total"] = {"api_now": api_total, "fetched": len(inat)}; time.sleep(1)

# 2. boxes: busiest iNat hexes plus random ones
pts = [(o, *map(float, o["loc"].split(","))) for o in inat if o["loc"]]
cnt = pd.Series([h3.latlng_to_cell(la, lo, 9) for _, la, lo in pts]).value_counts()
random.seed(1); cells = list(cnt.index[:3]) + random.sample(list(cnt.index[3:200]), 3)
boxes = []
for c in cells:
    b = h3.cell_to_boundary(c); s, n = min(x[0] for x in b), max(x[0] for x in b); w, e = min(x[1] for x in b), max(x[1] for x in b)
    ours = sum(1 for _, la, lo in pts if s <= la <= n and w <= lo <= e)
    api = get(f"https://api.inaturalist.org/v1/observations?{Q}&swlat={s}&swlng={w}&nelat={n}&nelng={e}&per_page=0")["total_results"]
    boxes.append({"hex": c, "ours": ours, "inat_api": api}); time.sleep(1)
out["inat_boxes"] = boxes

# 3. species
sc = get(f"https://api.inaturalist.org/v1/observations/species_counts?{Q}&per_page=15")["results"]
ours = pd.Series([" ".join(o["name"].split()[:2]) for o in inat if o["rank"] in ("species", "subspecies", "variety", "hybrid")]).value_counts()  # subspecies folded, as in m4f
out["inat_top_species"] = [{"species": r["taxon"]["name"], "inat_api": r["count"], "ours": int(ours.get(r["taxon"]["name"], 0))} for r in sc]

# 4. GBIF eBird
eb = pd.read_parquet(f"{R}/ebird.parquet", columns=["datasetkey", "decimallatitude", "decimallongitude", "year"])
eb = eb[eb.datasetkey == "4fa7b334-ce0d-4e88-aaae-2e0c138d049e"]
S, N, W, E = 39.95, 40.10, -105.31, -105.17
box = eb[(eb.decimallatitude >= S) & (eb.decimallatitude <= N) & (eb.decimallongitude >= W) & (eb.decimallongitude <= E)]
rows = []
for y in (None, 2015, 2020, 2024, 2025):
    u = f"https://api.gbif.org/v1/occurrence/search?datasetKey=4fa7b334-ce0d-4e88-aaae-2e0c138d049e&decimalLatitude={S},{N}&decimalLongitude={W},{E}&limit=0" + (f"&year={y}" if y else "")
    rows.append({"year": y or "all", "gbif_api": get(u)["count"], "ours": int(len(box) if y is None else (box.year == y).sum())}); time.sleep(0.5)
out["gbif_ebird_bbox"] = rows
json.dump(out, open("../out/wildlife_validation.json", "w"), indent=1)
print(json.dumps(out, indent=1))

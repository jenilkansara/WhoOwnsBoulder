"""M4f: wildlife sightings layer -> web/wildlife.json (copied to docs/).

Inputs (made by fetch_wildlife.py into ../raw/wildlife/):
  inat_obs.json      iNaturalist research-grade animal observations in Boulder city (place 8547), CC0 / CC-BY / CC-BY-NC
  ebird.parquet      eBird Basic Dataset records from the GBIF snapshot on AWS (dataset 4fa7b334..., CC-BY), city bbox
  taxa.json          common names and a CC-licensed photo per species (iNaturalist taxa, GBIF vernacular names)
  boulder_city.geojson  City of Boulder municipal boundary (Boulder County GIS)

Rules: obscured or private iNat records are dropped; no point is published, only H3 res-9 hexes (~0.1 km2, edge ~175 m)
with at least 3 records; only the month is kept, never the date. Bears and mountain lions are never placed more
precisely than a hex. Colour = species expected per 100 records (rarefaction / extrapolation, Chao et al. 2014, as in iNEXT)
so busy trails and eBird hotspots don't look richer just because they get more visits.
"""
import json, math, os, sys
from collections import Counter, defaultdict
import h3, pandas as pd
from shapely.geometry import shape, Point, Polygon
from shapely.prepared import prep

RAW = os.environ.get("WILD_RAW", "../raw/wildlife")
OUT = os.environ.get("WILD_OUT", "../web/wildlife.json")
RES, MIN_REC, M, Y0 = 9, 3, 100, 2000  # H3 res, min records per hex, rarefy to M records, first year kept
EBIRD = "4fa7b334-ce0d-4e88-aaae-2e0c138d049e"

city = shape(json.load(open(f"{RAW}/boulder_city.geojson"))["features"][0]["geometry"])
cityp = prep(city)

# ---------- records: (species key, lat, lon, month, source) ----------
rec = []
DOMESTIC = {"Felis catus", "Canis familiaris", "Canis lupus", "Equus caballus", "Bos taurus", "Capra hircus", "Ovis aries", "Gallus gallus", "Sus scrofa"}  # pets and livestock (Canis lupus here = dogs)
inat = json.load(open(f"{RAW}/inat_obs.json"))
drop = Counter()
for o in inat:
    if o["obscured"] or o["geoprivacy"] in ("obscured", "private") or o["taxon_geoprivacy"] in ("obscured", "private"): drop["obscured"] += 1; continue
    if o["captive"]: drop["captive"] += 1; continue
    if o["license"] not in ("cc0", "cc-by", "cc-by-nc"): drop["license"] += 1; continue
    if not o["loc"] or not o["date"] or o["rank"] not in ("species", "subspecies", "variety", "hybrid"): drop["rank/date"] += 1; continue
    if int(o["date"][:4]) < Y0: drop["before %d" % Y0] += 1; continue
    if o["acc"] and o["acc"] > 500: drop["accuracy>500m"] += 1; continue
    la, lo = map(float, o["loc"].split(","))
    if not cityp.contains(Point(lo, la)): drop["outside city"] += 1; continue
    name = " ".join(o["name"].split()[:2])  # fold subspecies into species
    if name in DOMESTIC: drop["domestic"] += 1; continue
    rec.append((name, la, lo, int(o["date"][5:7]), 0))
n_inat = len(rec)
eb = pd.read_parquet(f"{RAW}/ebird.parquet")
eb = eb[~eb.species.isin(DOMESTIC) & (eb.datasetkey == EBIRD) & eb.species.notna() & eb.month.notna() & (eb.occurrencestatus != "ABSENT") & (eb.year >= Y0)]
pts = [cityp.contains(Point(x, y)) for x, y in zip(eb.decimallongitude, eb.decimallatitude)]
eb = eb[pts]
for s, la, lo, m in zip(eb.species, eb.decimallatitude, eb.decimallongitude, eb.month):
    rec.append((s, la, lo, int(m), 1))
n_ebird = len(rec) - n_inat
print("iNat kept", n_inat, dict(drop), "eBird kept", n_ebird, "years", int(eb.year.min()), int(eb.year.max()))

# ---------- taxa ----------
TX = json.load(open(f"{RAW}/taxa.json"))  # sci -> {c: common, g: group, ph: photo url, cr: credit, lic, tid}
SENS = {"Ursus americanus", "Puma concolor"}
# focus toggles: key -> test on (sci, taxon record)
FOCUS = [("bear", "Black bear", lambda s, t: s == "Ursus americanus"),
         ("lion", "Mountain lion", lambda s, t: s == "Puma concolor"),
         ("owl", "Owls", lambda s, t: t.get("o") == "Strigiformes"),
         ("fox", "Foxes", lambda s, t: s in ("Vulpes vulpes", "Urocyon cinereoargenteus", "Vulpes velox")),
         ("coyote", "Coyote", lambda s, t: s == "Canis latrans"),
         ("bobcat", "Bobcat", lambda s, t: s == "Lynx rufus")]

# ---------- rarefaction / extrapolation (abundance-based, iNEXT formulas) ----------
def lchoose(n, k): return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
def s_at(counts, m):
    n = sum(counts); sobs = len(counts)
    if n == 0: return None
    if m <= n:
        lc = lchoose(n, m)
        return sum(1 - (math.exp(lchoose(n - x, m) - lc) if n - x >= m else 0) for x in counts)
    f1 = sum(1 for x in counts if x == 1); f2 = sum(1 for x in counts if x == 2)
    f0 = (n - 1) / n * (f1 * f1 / (2 * f2) if f2 else f1 * (f1 - 1) / 2)
    if f0 == 0: return float(sobs)
    return sobs + f0 * (1 - (1 - f1 / (n * f0 + f1)) ** (m - n))

# ---------- hexes ----------
cells = defaultdict(lambda: {"sp": Counter(), "mo": [0] * 12, "spm": [Counter() for _ in range(12)], "src": [0, 0]})
for s, la, lo, m, src in rec:
    c = cells[h3.latlng_to_cell(la, lo, RES)]
    c["sp"][s] += 1; c["mo"][m - 1] += 1; c["spm"][m - 1][s] += 1; c["src"][src] += 1
keep = {k: v for k, v in cells.items() if sum(v["mo"]) >= MIN_REC}
print("hexes", len(cells), "kept (>=3 records)", len(keep))

species = sorted({s for v in keep.values() for s in v["sp"]}, key=lambda s: -sum(v["sp"].get(s, 0) for v in keep.values()))
sidx = {s: i for i, s in enumerate(species)}
hexes = []
for h, v in sorted(keep.items()):
    n = sum(v["mo"])
    r = s_at(list(v["sp"].values()), M) if n >= M / 2 else None
    rm = []
    for mi in range(12):
        cm = list(v["spm"][mi].values()); nm = sum(cm)
        rm.append(round(s_at(cm, M), 1) if nm >= M / 2 else None)
    f = {}
    for key, _, test in FOCUS:
        mo = [sum(c for s, c in v["spm"][mi].items() if test(s, TX.get(s, {}))) for mi in range(12)]
        if sum(mo): f[key] = mo
    top = sorted(v["sp"].items(), key=lambda kv: -kv[1])[:40]
    ring = [[round(lo, 5), round(la, 5)] for la, lo in h3.cell_to_boundary(h)]
    hexes.append({"h": h, "n": n, "s": len(v["sp"]), "r": round(r, 1) if r is not None else None, "rm": rm, "mo": v["mo"],
                  "src": v["src"], "f": f, "top": [[sidx[s], c] for s, c in top], "g": ring + [ring[0]]})
kh = {x["h"] for x in hexes}
for x in hexes: x["nb"] = [y for y in h3.grid_disk(x["h"], 1) if y != x["h"] and y in kh]

GROUP = {"Aves": "Bird", "Mammalia": "Mammal", "Reptilia": "Reptile", "Amphibia": "Amphibian", "Insecta": "Insect",
         "Arachnida": "Spider & kin", "Actinopterygii": "Fish", "Mollusca": "Snail & kin"}
sp_meta = []
for s in species:
    t = TX.get(s, {})
    sp_meta.append([t.get("c") or s, s, GROUP.get(t.get("g"), "Other animal"), 1 if s in SENS else 0, t.get("ph") or "", t.get("cr") or "", t.get("tid") or 0])
rs = sorted(x["r"] for x in hexes if x["r"] is not None)
q = lambda p: rs[int(p * (len(rs) - 1))]
out = {"meta": {"res": RES, "min_records": MIN_REC, "m": M, "n_inat": n_inat, "n_ebird": n_ebird, "n_hex": len(hexes),
                "years": [int(eb.year.min()), int(eb.year.max())], "breaks": [round(q(p), 1) for p in (0.2, 0.4, 0.6, 0.8)],
                "focus": [[k, l] for k, l, _ in FOCUS], "dropped_inat": dict(drop),
                "species_fields": ["common", "scientific", "group", "sensitive", "photo", "credit", "inat_taxon_id"]},
       "species": sp_meta, "hexes": hexes}
json.dump(out, open(OUT, "w"), separators=(",", ":"))
print(OUT, os.path.getsize(OUT), "species", len(species), "breaks", out["meta"]["breaks"])

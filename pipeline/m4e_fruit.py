"""M4e: Fruit to forage. Edible fruit and nut trees from the City of Boulder public tree inventory (live, CC0)
plus Falling Fruit's community map (bulk locations.csv, CC BY-NC-SA). Writes ../web/fruit.json (GeoJSON) for the map.

Privacy: Falling Fruit points marked Private, owner-added or Community Fruit Rescue (private yards, often with a home
address in the text) are dropped, and no Falling Fruit free text is copied; each point links back to its Falling Fruit page.
Falling Fruit's 2013 import of the city inventory (import 86) is dropped in favor of the live city layer."""
import csv, json, math, os, subprocess, time, urllib.parse, collections
UA = "Mozilla/5.0"
LAYER = "https://gis.bouldercolorado.gov/ags_svr2/rest/services/parks/TreesOpenData/FeatureServer/0"
BBOX = (39.90, -105.36, 40.13, -105.14)  # Boulder city and fringe
os.makedirs("../raw/ff", exist_ok=True); os.makedirs("../raw/trees", exist_ok=True)

def get(url, out=None):
    for i in range(4):
        r = subprocess.run(["curl", "-s", "-f", "-A", UA, "--max-time", "300"] + (["-o", out] if out else []) + [url], capture_output=True)
        if r.returncode == 0: return r.stdout
        time.sleep(2 ** i)
    raise RuntimeError(url)

# ---- groups: id, label, color var. Ripe months are for Boulder's ~5,400 ft and vary a few weeks by year.
GROUPS = ["Apple", "Crabapple", "Pear", "Plum", "Cherry", "Chokecherry", "Peach & apricot", "Berries", "Nuts", "Wild & minor"]
M = lambda *ms: sum(1 << (m - 1) for m in ms)
# key -> (group, display name, ripe-month mask, note)
KIND = {
  "apple": (0, "Apple", M(8, 9, 10), "Eating apple."),
  "crab": (1, "Crabapple", M(9, 10, 11), "Mostly ornamental crabapples: small and tart, good for jelly, cider or sauce."),
  "pear": (2, "Pear", M(8, 9, 10), "Pick firm and let ripen indoors."),
  "asianpear": (2, "Ussurian pear", M(8, 9), "Small, hard pears; best cooked."),
  "plum": (3, "Plum", M(8, 9), ""),
  "amplum": (3, "American plum", M(8, 9), "Native wild plum."),
  "cherryplum": (3, "Cherry plum", M(7, 8), "Small red or yellow plums."),
  "cherry": (4, "Sweet cherry", M(6, 7), ""),
  "sourcherry": (4, "Sour cherry", M(6, 7), "Tart: pie cherry."),
  "blackcherry": (4, "Black cherry", M(8, 9), "Small, bitter-sweet; pits and leaves are toxic."),
  "choke": (5, "Chokecherry", M(8, 9), "Native. Astringent raw, great as syrup or jelly. Pits and leaves are toxic."),
  "amurchoke": (5, "Amur chokecherry", M(7, 8), "Small black cherries. Pits are toxic."),
  "peach": (6, "Peach", M(8, 9), ""),
  "apricot": (6, "Apricot", M(7,), "Crops only after a frost-free spring."),
  "service": (7, "Serviceberry", M(6, 7), "Sweet, blueberry-like; birds get there first."),
  "mulberry": (7, "Mulberry", M(6, 7), "Messy and sweet."),
  "elder": (7, "Elderberry", M(8, 9), "Cook before eating."),
  "rasp": (7, "Raspberry", M(7, 8), ""),
  "grape": (7, "Grape", M(8, 9), ""),
  "currant": (7, "Currant", M(7,), ""),
  "walnut": (8, "Black walnut", M(9, 10), "Hulls stain everything."),
  "hazel": (8, "Turkish hazel", M(8, 9), "Small hazelnuts in spiky husks."),
  "pinyon": (8, "Pinyon pine", M(9, 10), "Pine nuts in good cone years only."),
  "hackberry": (9, "Hackberry", M(9, 10, 11, 12, 1, 2), "Thin, sugary flesh around a hard seed; hangs on all winter."),
  "hawthorn": (9, "Hawthorn", M(9, 10, 11), "Haws for jelly; don't eat the seeds."),
  "rolive": (9, "Russian olive", M(9, 10), "Edible but mealy; invasive in Colorado."),
}
CITY = {  # LATINNAME -> kind. Callery pear, ornamental cherries and "Prunus spp" are left out on purpose.
  "Malus pumila": "apple", "Prunus americana": "amplum", "Prunus domestica": "plum", "Prunus nigra": "amplum",
  "Prunus cerasifera": "cherryplum", "Prunus avium": "cherry", "Prunus cerasus": "sourcherry", "Prunus serotina": "blackcherry",
  "Prunus virginiana": "choke", "Prunus maackii": "amurchoke", "Prunus persica": "peach", "Prunus armeniaca": "apricot",
  "Pyrus communis": "pear", "Pyrus ussuriensis": "asianpear", "Juglans nigra": "walnut", "Corylus colurna": "hazel",
}
def city_kind(latin, genus):
    if latin in CITY: return CITY[latin]
    if genus == "Malus": return "crab"
    if genus == "Amelanchier": return "service"
    if genus == "Morus": return "mulberry"
    if genus == "Celtis": return "hackberry"
    if genus == "Crataegus": return "hawthorn"
    if genus == "Elaeagnus": return "rolive"
    if genus == "Juglans": return "walnut"
    return None
FF = {  # Falling Fruit en_name -> kind
  "Apple": "apple", "common apple": "apple", "Crabapple": "crab", "Pear": "pear", "common pear": "pear", "Asian pear": "asianpear",
  "Plum": "plum", "European plum": "plum", "American plum": "amplum", "Cherry plum": "cherryplum", "Cherry": "cherry", "sweet cherry": "cherry",
  "sour cherry": "sourcherry", "black cherry": "blackcherry", "chokecherry": "choke", "peach": "peach", "apricot": "apricot",
  "Serviceberry": "service", "Mulberry": "mulberry", "white mulberry": "mulberry", "red mulberry": "mulberry", "elderberry": "elder",
  "Raspberry": "rasp", "Grape": "grape", "Currant": "currant", "eastern American black walnut": "walnut", "Walnut": "walnut",
  "Turkish hazel": "hazel", "Pinyon pine": "pinyon", "hackberry": "hackberry", "Hawthorn": "hawthorn", "Downy hawthorn": "hawthorn",
  "Russian hawthorn": "hawthorn", "Russian-olive": "rolive",
}
def feat(x, y, kind, props):
    g, name, mask, _ = KIND[kind]
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]},
            "properties": {"g": g, "k": kind, "m": mask, **{k: v for k, v in props.items() if v not in ("", None, 0)}}}

# ---- 1. city inventory (only the genera we keep)
cf = "../raw/trees/fruit_city.geojson"
if not os.path.exists(cf):
    where = "GENUS IN ('Malus','Prunus','Pyrus','Juglans','Morus','Amelanchier','Corylus','Celtis','Crataegus','Elaeagnus')"
    fs, off = [], 0
    while True:
        q = urllib.parse.urlencode({"where": where, "outFields": "LATINNAME,GENUS,CULTIVAR,COMMONNAME,DBHINT,LOCTYPE,OWNEDBY,PROPNAME,FACILITYID",
                                    "outSR": 4326, "f": "geojson", "resultOffset": off, "resultRecordCount": 2000, "orderByFields": "OBJECTID"})
        b = json.loads(get(f"{LAYER}/query?{q}"))["features"]; fs += b; off += len(b)
        if len(b) < 2000: break
        time.sleep(0.3)
    json.dump({"type": "FeatureCollection", "features": fs}, open(cf, "w"))
out, skipped = [], collections.Counter()
for f in json.load(open(cf))["features"]:
    p, g = f["properties"], f.get("geometry")
    if not g: continue
    k = city_kind((p.get("LATINNAME") or "").strip(), p.get("GENUS"))
    if not k: skipped[p.get("LATINNAME")] += 1; continue
    x, y = g["coordinates"][:2]
    out.append(feat(x, y, k, {"s": 0, "d": int(p.get("DBHINT") or 0), "cv": (p.get("CULTIVAR") or "").strip() if (p.get("CULTIVAR") or "").strip() not in ("Not Applicable", "Unknown") else "",
                              "lt": "Park" if p.get("LOCTYPE") == "Park" else "Street", "pk": p.get("PROPNAME") or "", "o": p.get("OWNEDBY") or "", "id": p.get("FACILITYID") or ""}))
n_city = len(out)
print("city fruit trees", n_city, "left out:", skipped.most_common(6))

# ---- 2. Falling Fruit bulk download
lf = "../raw/ff/locations.csv"
if not os.path.exists(lf):
    for n in ("locations", "types"):
        get(f"https://fallingfruit.org/{n}.csv.bz2", f"../raw/ff/{n}.csv.bz2"); subprocess.run(["bunzip2", "-kf", f"../raw/ff/{n}.csv.bz2"], check=True)
tname = {r["id"]: r["en_name"] for r in csv.DictReader(open("../raw/ff/types.csv", encoding="utf-8"))}
# grid index of city points for de-duplication (same kind within ~10 m)
cell = lambda x, y: (int(x / 1e-4), int(y / 1e-4))
grid = collections.defaultdict(list)
for i, f in enumerate(out): x, y = f["geometry"]["coordinates"]; grid[cell(x, y)].append(i)
drop, ff_n, dup = collections.Counter(), 0, 0
ACCESS = {"Public": "Public", "Private but overhanging": "Overhanging", "": ""}
for r in csv.DictReader(open(lf, encoding="utf-8")):
    try: y, x = float(r["lat"]), float(r["lng"])
    except ValueError: continue
    if not (BBOX[0] <= y <= BBOX[2] and BBOX[1] <= x <= BBOX[3]): continue
    if r["hidden"] == "true": drop["hidden"] += 1; continue
    if r["import_link"].endswith("/imports/86"): drop["2013 copy of city inventory"] += 1; continue
    names = [tname.get(t.strip(), "") for t in r["type_ids"].split(",") if t.strip()]
    if "Community Fruit Rescue" in names: drop["private yard (Fruit Rescue)"] += 1; continue
    if r["access"] not in ACCESS: drop["private yard"] += 1; continue
    kinds = list(dict.fromkeys(FF[n] for n in names if n in FF))
    if not kinds: drop["not a fruit or nut"] += 1; continue
    for k in kinds:
        cx, cy = cell(x, y); near = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in grid.get((cx + dx, cy + dy), []):
                    o = out[i]; ox, oy = o["geometry"]["coordinates"]
                    if KIND[o["properties"]["k"]][0] == KIND[k][0] and math.hypot((ox - x) * 85000, (oy - y) * 111000) < 10:
                        o["properties"]["ff"] = int(r["id"]); near = True
        if near: dup += 1; continue
        out.append(feat(x, y, k, {"s": 1, "ff": int(r["id"]), "a": ACCESS[r["access"]], "u": 1 if r["unverified"] == "true" else 0,
                                  "yr": int(r["updated_at"][:4]) if r["updated_at"][:4].isdigit() else 0}))
        ff_n += 1
print("falling fruit kept", ff_n, "merged into city trees", dup, "dropped", dict(drop))
cnt = collections.Counter(f["properties"]["g"] for f in out)
summary = {"groups": GROUPS, "kinds": {k: [v[0], v[1], v[2], v[3]] for k, v in KIND.items()}, "count": [cnt[i] for i in range(len(GROUPS))],
           "n_city": n_city, "n_ff": ff_n, "built": time.strftime("%Y-%m-%d")}
os.makedirs("../web", exist_ok=True)
json.dump({"type": "FeatureCollection", "meta": summary, "features": out}, open("../web/fruit.json", "w"), separators=(",", ":"))
print("fruit.json", len(out), "points", os.path.getsize("../web/fruit.json"), "bytes;", dict(zip(GROUPS, summary["count"])))

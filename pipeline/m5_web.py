"""M5: assemble the web page from template.html: MapLibre CSS + embedded label glyphs, byte-range tile pieces for the
artifact host (web/tiles/), and whole-archive tile parts for the single-file offline HTML. Usage: python3 m5_web.py"""
import base64, hashlib, json, os, sys, math
W = "../web"
CHUNK = 128 * 1024  # bytes per tile piece: a street-level view pulls ~0.4 MB; ~270 files in all (publish in two batches of <255)
page = open(f"{W}/template.html", encoding="utf-8").read()
page = page.replace("/*MAPLIBRE_CSS*/", open(f"{W}/maplibre.css", encoding="utf-8").read(), 1)
g = {k: base64.b64encode(open(f"../raw/fonts/Noto_Sans_{n}.pbf", "rb").read()).decode() for k, n in (("reg", "Regular"), ("med", "Medium"))}
page = page.replace("/*GLYPHS*/", 'window.__GLYPHS={reg:"%s",med:"%s"};' % (g["reg"], g["med"]), 1)
# byte-range pieces for hosts without HTTP Range support (the artifact host): web/tiles/<archive>/NNN.txt, base64 of
# CHUNK-byte slices. PMTiles is clustered (tiles ordered by zoom, then along a Hilbert curve), so one view's tiles sit in a few pieces.
man = {}
for name in ("parcels", "details", "trees"):
    if not os.path.exists(f"{W}/{name}.pmtiles"): continue
    raw = open(f"{W}/{name}.pmtiles", "rb").read(); d = f"{W}/tiles/{name}"; os.makedirs(d, exist_ok=True)
    for f in os.listdir(d): os.remove(f"{d}/{f}")
    n_ch = math.ceil(len(raw) / CHUNK)
    for i in range(n_ch): open(f"{d}/{i:03d}.txt", "w").write(base64.b64encode(raw[i * CHUNK:(i + 1) * CHUNK]).decode())
    man[name] = {"size": CHUNK, "n": n_ch, "len": len(raw), "v": hashlib.sha256(raw).hexdigest()[:10]}
page = page.replace("/*TILECHUNKS*/", "window.__TILECHUNKS=%s;" % json.dumps(man, separators=(",", ":")), 1)
open(f"{W}/index.html", "w", encoding="utf-8").write(page)
# whole-archive base64 parts of the parcels archive, read by build_offline.py for the single-file offline map
b64 = base64.b64encode(open(f"{W}/parcels.pmtiles", "rb").read()).decode()
n = math.ceil(len(b64) / 12_000_000)
for f in os.listdir(W):
    if f.startswith("tiles-") and f.endswith(".txt"): os.remove(f"{W}/{f}")
for i in range(n): open(f"{W}/tiles-{i+1}.txt", "w").write(b64[i * 12_000_000:(i + 1) * 12_000_000])
print("index.html", len(page), "tile parts", n, "tile pieces", {k: v["n"] for k, v in man.items()})

"""M5: assemble the web page from template.html: MapLibre CSS + embedded label glyphs, tile parts for the artifact host,
and (optionally) a single-file offline HTML. Usage: python3 m5_web.py [public|private]"""
import base64, os, sys, math
W = "../web"
page = open(f"{W}/template.html", encoding="utf-8").read()
page = page.replace("/*MAPLIBRE_CSS*/", open(f"{W}/maplibre.css", encoding="utf-8").read(), 1)
g = {k: base64.b64encode(open(f"../raw/fonts/Noto_Sans_{n}.pbf", "rb").read()).decode() for k, n in (("reg", "Regular"), ("med", "Medium"))}
page = page.replace("/*GLYPHS*/", 'window.__GLYPHS={reg:"%s",med:"%s"};' % (g["reg"], g["med"]), 1)
open(f"{W}/index.html", "w", encoding="utf-8").write(page)
# base64 parts (artifact host serves text, max ~16 MB per file)
b64 = base64.b64encode(open(f"{W}/parcels.pmtiles", "rb").read()).decode()
n = math.ceil(len(b64) / 12_000_000)
for f in os.listdir(W):
    if f.startswith("tiles-") and f.endswith(".txt"): os.remove(f"{W}/{f}")
for i in range(n): open(f"{W}/tiles-{i+1}.txt", "w").write(b64[i * 12_000_000:(i + 1) * 12_000_000])
print("index.html", len(page), "tile parts", n)

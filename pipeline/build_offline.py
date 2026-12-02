"""Single-file offline map: index.html + data embedded. Usage: python3 build_offline.py <page_dir> <data_dir> <out.html> [private]
data_dir holds portfolios.json, summary.json, addresses.json and tiles-*.txt (base64 PMTiles parts)."""
import sys, os, glob
page_dir, data_dir, out = sys.argv[1:4]; priv = len(sys.argv) > 4 and sys.argv[4] == "private"
page = open(os.path.join(page_dir, "index.html"), encoding="utf-8").read()
parts = sorted(glob.glob(os.path.join(data_dir, "tiles-*.txt")), key=lambda p: int(p.rsplit("-", 1)[1].split(".")[0]))
r = lambda f: open(os.path.join(data_dir, f), encoding="utf-8").read()
with open(out, "w", encoding="utf-8") as o:
    head, rest = page.split('<script>window.__GLYPHS', 1)
    head = head.replace('<link rel="artifact-thumbnail" href="thumb.jpg">\n', "")
    o.write('<!doctype html><html lang="en"><head>\n' + head.replace('<div class="app">', '</head><body>\n<div class="app">', 1))
    o.write('<script>' + ('window.__PRIVATE=true;' if priv else '') + 'window.__EMBED={tiles:"')
    for p in parts: o.write(open(p).read().strip())
    o.write('",p:' + r("portfolios.json") + ',s:' + r("summary.json") + ',addr:' + r("addresses.json") + ',ent:' + (r("entities.json") if os.path.exists(os.path.join(data_dir, "entities.json")) else 'null') + ',fruit:' + (r("fruit.json") if os.path.exists(os.path.join(data_dir, "fruit.json")) else 'null') + ',wild:' + (r("wildlife.json") if os.path.exists(os.path.join(data_dir, "wildlife.json")) else 'null') + '};</script>\n')
    o.write('<script>window.__GLYPHS' + rest + '\n</body></html>')
print(out, os.path.getsize(out), "parts", len(parts))

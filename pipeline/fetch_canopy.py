"""City of Boulder 2021 land cover (NAIP, PlanIT Geo) cached map tiles at zoom 16 (~2.4 m web-mercator pixels, ~1.8 m on the ground),
only for tiles touching a city zoning district. Classified to canopy (classes 5 and 7) and saved as one uint8 mosaic."""
import json, math, time, subprocess, os, io
import numpy as np
from PIL import Image
from shapely.geometry import shape, box
from shapely.ops import unary_union
Z = 16; N = 2 ** Z; R = 20037508.342789244
URL = "https://gis.bouldercolorado.gov/ags_svr1/rest/services/ci/NAIP2021LandCover/MapServer/tile/{z}/{y}/{x}"
CLS = np.array([[112, 168, 0], [255, 211, 127], [168, 112, 0], [0, 112, 255], [38, 115, 0], [255, 255, 115], [130, 130, 130]], float)
city = unary_union([shape(f["geometry"]).buffer(0) for f in json.load(open("../raw/zoning/zoning.geojson"))["features"]])
lo0, la0, lo1, la1 = city.bounds
tx = lambda lon: int((lon + 180) / 360 * N)
ty = lambda lat: int((1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * N)
def lon_of(x): return x / N * 360 - 180
def lat_of(y): return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / N))))
X0, X1, Y0, Y1 = tx(lo0), tx(lo1), ty(la1), ty(la0)
mos = np.zeros(((Y1 - Y0 + 1) * 256, (X1 - X0 + 1) * 256), np.uint8)  # 0 no data, 1 other cover, 2 canopy
n = 0
for x in range(X0, X1 + 1):
    for y in range(Y0, Y1 + 1):
        if not city.intersects(box(lon_of(x), lat_of(y + 1), lon_of(x + 1), lat_of(y))): continue
        for i in range(4):
            r = subprocess.run(["curl", "-s", "-f", "-A", "Mozilla/5.0", "--max-time", "60", URL.format(z=Z, y=y, x=x)], capture_output=True)
            if r.returncode == 0 or r.returncode == 22: break
            time.sleep(2 ** i)
        n += 1
        if r.returncode != 0 or not r.stdout: continue
        a = np.asarray(Image.open(io.BytesIO(r.stdout)).convert("RGBA"))
        k = ((a[..., None, :3].astype(float) - CLS) ** 2).sum(-1).argmin(-1)
        c = np.where(a[..., 3] == 0, 0, np.where((k == 4) | (k == 6), 2, 1)).astype(np.uint8)
        mos[(y - Y0) * 256:(y - Y0 + 1) * 256, (x - X0) * 256:(x - X0 + 1) * 256] = c
        time.sleep(0.05)
np.save("../raw/canopy/canopy_z16.npy", mos)
px = 2 * R / N / 256
json.dump({"px": px, "x0": -R + X0 * 256 * px, "y1": R - Y0 * 256 * px, "w": mos.shape[1], "h": mos.shape[0], "zoom": Z, "tiles": n}, open("../raw/canopy/meta.json", "w"))
print("tiles", n, "canopy share of measured pixels", round((mos == 2).sum() / max((mos > 0).sum(), 1), 3))

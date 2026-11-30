"""Fetch the extra map layers: Boulder County wildfire hazard raster, BRETSA street centerlines, and label glyphs."""
import json, os, urllib.request, urllib.parse, concurrent.futures as cf
os.makedirs("../raw/fire", exist_ok=True); os.makedirs("../raw/fonts", exist_ok=True)
# wildfire hazard (Boulder County Land Use; values 1 low .. 4 very high), exported in WGS84 at ~27 m pixels
H = "https://maps.bouldercounty.org/arcgis/rest/services/Hazards/RASTER_RASTER_BCBC_WILDFIREHAZARD/ImageServer/exportImage"
q = dict(bbox="-105.70,39.90,-105.04,40.27", bboxSR=4326, imageSR=4326, size="2400,1350", format="tiff", pixelType="U8",
         interpolation="RSP_NearestNeighbor", noData=0, f="json")
meta = json.load(urllib.request.urlopen(H + "?" + urllib.parse.urlencode(q)))
json.dump(meta, open("../raw/fire/meta.json", "w"))
urllib.request.urlretrieve(meta["href"], "../raw/fire/hazard.tif")
# street centerlines (BRETSA via Boulder County), paged by OBJECTID range
S = "https://maps.bouldercounty.org/arcgis/rest/services/Transportation/STREETS/MapServer/0/query"
def get(lo):
    q = dict(where=f"OBJECTID>={lo} AND OBJECTID<{lo+1000}", outFields="OBJECTID,LABELNAME,STREETNAME,NAME,FEATURETYPECODE,SPEEDLIMIT,LCOM,RCOM",
             outSR=4326, f="geojson", returnGeometry="true")
    return json.load(urllib.request.urlopen(S + "?" + urllib.parse.urlencode(q), timeout=120))["features"]
ids = json.load(urllib.request.urlopen(S + "?where=1%3D1&returnIdsOnly=true&f=json"))["objectIds"]
feats = []
with cf.ThreadPoolExecutor(6) as ex:
    for f in ex.map(get, range(min(ids), max(ids) + 1, 1000)): feats += f
json.dump({"type": "FeatureCollection", "features": feats}, open("../raw/streets.geojson", "w"))
# glyphs for street labels (Noto Sans, OFL), embedded in the page so labels work offline
for n in ("Regular", "Medium"):
    urllib.request.urlretrieve(f"https://protomaps.github.io/basemaps-assets/fonts/Noto%20Sans%20{n}/0-255.pbf", f"../raw/fonts/Noto_Sans_{n}.pbf")
print("streets", len(feats))

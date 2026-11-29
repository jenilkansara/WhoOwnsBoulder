import json, urllib.request, urllib.parse, concurrent.futures as cf
B="https://maps.bouldercounty.org/arcgis/rest/services/Emap/BOCO_Parcels/MapServer/0/query"
def q(params):
    u=B+"?"+urllib.parse.urlencode(params)
    return json.load(urllib.request.urlopen(u,timeout=120))
ids=q({"where":"1=1","returnIdsOnly":"true","f":"json"})["objectIds"]; ids.sort()
print(len(ids))
chunks=[ids[i:i+1000] for i in range(0,len(ids),1000)]
def get(c):
    for t in range(4):
        try:
            return q({"where":f"OBJECTID>={c[0]} AND OBJECTID<={c[-1]}","outFields":"PARCEL_NO,ADDRESS","outSR":"4326","geometryPrecision":"6","maxAllowableOffset":"0.00001","f":"geojson"})["features"]
        except Exception as e: err=e
    print("fail",err); return []
feats=[]
with cf.ThreadPoolExecutor(6) as ex:
    for f in ex.map(get,chunks): feats+=f
json.dump({"type":"FeatureCollection","features":feats},open("../raw/parcels.geojson","w"))
print("feats",len(feats))

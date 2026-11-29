import urllib.request, concurrent.futures as cf, os, time
N=3142085; P=100000
def get(i):
    fn=f"../raw/sos_parts/p{i:03d}.csv"
    if os.path.exists(fn) and os.path.getsize(fn)>1000: return fn
    u=f"https://data.colorado.gov/resource/4ykn-tg5h.csv?$limit={P}&$offset={i*P}&$order=:id"
    for t in range(5):
        try:
            d=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"curl/8.5.0"}),timeout=600).read()
            open(fn+".tmp","wb").write(d); os.rename(fn+".tmp",fn); return fn
        except Exception as e: print(i,e,flush=True); time.sleep(5)
with cf.ThreadPoolExecutor(8) as ex:
    for r in ex.map(get, range((N//P)+1)): print(r, flush=True)
print("DONE")

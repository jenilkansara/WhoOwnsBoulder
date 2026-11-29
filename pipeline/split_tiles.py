"""Split web/parcels.pmtiles into two base64 text parts (docs/tiles-1.txt, tiles-2.txt) read by the map."""
import base64
b = base64.b64encode(open("../web/parcels.pmtiles", "rb").read()).decode()
h = len(b) // 2; h -= h % 4
open("../docs/tiles-1.txt", "w").write(b[:h]); open("../docs/tiles-2.txt", "w").write(b[h:])

set -e
python3 m1_load.py > ../out/m1_log.txt
python3 m2_match.py > ../out/m2_log.txt 2>&1
python3 m3_graph.py > ../out/m3_log.txt
python3 m3b_portfolios.py >> ../out/m3_log.txt
python3 m3c_validate.py >> ../out/m3_log.txt
python3 m4a_affordable.py
python3 fetch_layers.py
python3 m4b_property.py
python3 fetch_sos_history.py  # SOS filing history for matched entities (rate-limited)
python3 m4c_records.py
python3 fetch_zoning_trees.py
python3 fetch_canopy.py
python3 m4d_zoning_trees.py
python3 m4e_fruit.py  # fruit to forage: city inventory + Falling Fruit -> web/fruit.json
python3 fetch_wildlife.py  # iNat API + eBird (GBIF S3 snapshot) + taxa -> raw/wildlife
python3 m4f_wildlife.py  # wildlife hexes -> web/wildlife.json
python3 m4_build.py
PRIVATE=1 python3 m4_build.py  # private, never published
python3 m5_web.py
echo DONE

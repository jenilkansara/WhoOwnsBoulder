set -e
python3 m1_load.py > ../out/m1_log.txt
python3 m2_match.py > ../out/m2_log.txt 2>&1
python3 m3_graph.py > ../out/m3_log.txt
python3 m3b_portfolios.py >> ../out/m3_log.txt
python3 m3c_validate.py >> ../out/m3_log.txt
python3 m4a_affordable.py
echo DONE

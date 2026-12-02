# Who Owns Boulder

**Live map:** https://jenilkansara.github.io/WhoOwnsBoulder/

This project finds which Boulder County homes are owned by LLCs, partnerships, corporations and trusts. It then links those shell entities into the hidden portfolios of the operators behind them.

Colorado's business registry lists no owners, and since 2025 FinCEN no longer collects beneficial ownership for U.S. companies. So ownership has to be inferred by linking public records, using the entity resolution that anti-money-laundering teams use on shell companies.

## Results (data as of 2026-11-28)
- **1,041 portfolios** of 3 or more homes that include at least one company. Together they hold **19,222 housing units**, and **948** of them hold property under 2 or more names.
- Companies own 7% of residential parcels but **24% of housing units**.
- Affordable housing (deed-restricted, tax-credit or nonprofit) accounts for 1,137 homes and 2,658 units, shown separately. Of 14,668 trust-held homes, 74% are family or living trusts and 16 are deed-restricted affordable homes.
- Trusts went from 8% of home purchases in 2010 to 25% in 2026. This counts only homes the buyer still holds.

## Data sources
| Source | Used for |
|---|---|
| Boulder County Assessor CSVs (owners, mailing addresses, buildings, values, sales) | owners, units, deeds, acquisition dates |
| Boulder County GIS parcels (ArcGIS MapServer) | parcel polygons |
| Colorado Secretary of State business entities (data.colorado.gov `4ykn-tg5h`, public domain) | principal and mailing addresses, registered agents |
| City of Boulder rental housing licenses | independent validation |
| iNaturalist (research grade, CC0/BY/BY-NC) and eBird via GBIF (CC BY) | wildlife layer (`m4f_wildlife.py` -> `wildlife.json`) |
| City of Boulder tree inventory (edible species, CC0) and Falling Fruit bulk locations (CC BY-NC-SA; public and overhanging finds only) | fruit-to-forage layer (`m4e_fruit.py` -> `fruit.json`) |
| HUD Low-Income Housing Tax Credit database (60 Boulder County projects, `out/lihtc_boulder.json`) | affordable-housing flag |

## Pipeline (`pipeline/`)
| Step | Script | What it does |
|---|---|---|
| Fetch | `fetch_parcels.py`, `fetch_sos.py` (assessor CSVs via curl) | Downloads the raw data into `raw/`, which is not committed |
| M1 | `m1_load.py` | Loads the data into DuckDB and classifies owners: individual, trust, LLC, partnership, corporation, HOA or nonprofit, government |
| M2 | `m2_match.py` | Normalizes addresses to USPS Pub. 28 form (usaddress plus scourgify), then links owners to SOS entities with Splink (Fellegi–Sunter, EM-trained, blocking on the normalized mailing address) |
| M3 | `m3_graph.py`, `m3b_portfolios.py` | Builds an evidence graph from deeds, entity names, care-of contacts, mailing addresses, SOS addresses and registered agents. Hub weights are damped by log degree. Clusters with Leiden (CPM). Confidence is the geometric mean of the edge probabilities along the maximum spanning tree |
| M3 checks | `m3c_validate.py` | Runs a held-out recall test on series LLCs, a rental-license coherence check, and a 200-cluster labeled sample |
| Affordable | `m4a_affordable.py` | Flags deed-restricted homes (assessor `AFFORDABLE RES`), HUD LIHTC projects matched by address or point-in-parcel, and nonprofit or public providers. These are shown separately from every owner type |
| M4/M5 | `m4_build.py`, `split_tiles.py` | Builds the PMTiles (tippecanoe) and the portfolio, timeline and address JSON for the map in `docs/` |

Run order: `pip install -r requirements.txt`, install tippecanoe, then run each script in the table from inside `pipeline/`.

## Validation
| Check | Result |
|---|---|
| Held-out recall: numbered sister LLCs (name similarity is not used as a link) | 58% of 245 pairs |
| Portfolios whose licensed rentals mostly share one property manager | 92%, against a 64% shuffled baseline |
| Top portfolios checked against press reports (Bell Partners, RangeWater) | 2 of 2 match |
| Hand-labeled precision | open: fill `human_label` in `out/m3_labeled_sample_200.csv` |

## Ground rules
- Only portfolios of 3 or more homes that include a company are listed.
- Individuals' names and addresses, and family trust names, are never shown. Searching an address owned by a person returns "Individual owner".

## Limits
- Deed and SOS filing PDFs, which hold signer and organizer names, were not crawled, because the SOS site uses bot checks.
- The assessor sales file has no buyer names, so the trend counts only homes the buyer still holds.
- A shared mailing address can belong to a property manager or a law firm rather than the owner, so treat low-confidence portfolios as leads.

## Property layers (added 2026-11-30)

The map can color and filter every parcel by owner type, year built, value per home, City of Boulder rental license status, Boulder County wildfire hazard, permit kind (building, remodel, solar, ADU) and year bought. Clicking a parcel opens a property card with building facts, value and estimated tax, permits, rental license and wildfire hazard. Street names come from BRETSA street centerlines. The URL keeps the view, layer, filters and selected parcel, so any view can be shared.

- `pipeline/fetch_layers.py` downloads the wildfire hazard raster, street centerlines and label glyphs.
- `pipeline/m4b_property.py` builds per-account facts (assessor buildings, land, values, mill levy, sales, permits; rental licenses; wildfire hazard).
- `pipeline/m4_build.py` writes three PMTiles archives: `parcels.pmtiles` (layers `p` parcels and `s` streets, z10–15), `details.pmtiles` (layer `d`, property details at z15) and `trees.pmtiles` (layer `tr`).
- `pipeline/m5_web.py` assembles `index.html` from `web_src/template.html` and cuts each archive into 128 KB base64 pieces in `web/tiles/<archive>/` for the artifact host.

## Fast loading (added 2026-12-02)

The map streams tiles by viewport, like other web map apps. Only the parcels archive is drawn, and only the tiles on screen are downloaded. A parcel's details are read from a single `details.pmtiles` tile when the parcel is opened. Trees load only when that layer is on. The 8 MB address index loads after the map has drawn, or as soon as search is used. GitHub Pages serves the `.pmtiles` files with HTTP range requests. The artifact host has no range support, so the page reads the same byte ranges from the fixed-size pieces instead.

"Likely unlicensed rental" is an estimate (in city limits, owner billed at another street address, no license on file). On the public map it is shown only for companies and non-family trusts. The Colorado Forest Atlas risk service requires a login, so the county's own wildfire hazard map is used instead.

## Sales history, code cases and state filings (added 2026-11-30)

- **Sales:** every recorded conveyance per account from the Assessor sales file (date, deed type, price; plats and death certificates left out). Mortgage lender, loan amount and liens are not in any open data. The Clerk & Recorder search site disallows automated access (robots.txt), so those need a records request.
- **Code cases:** City of Boulder Code Enforcement cases since 2018 (CC0), matched to the parcel the case point falls in, or by street address (97% matched). New map mode "Code cases" and a property-card tab.
- **State filings:** Colorado Secretary of State filing history (Socrata `casm-dbbj`) for the matched entities: formation, annual reports, agent changes, delinquency, dissolution. Colorado does not publish members or managers; individual registered agents are not named on the public map. New graph evidence: entities formed within 7 days by the same registered agent (weight 1.0, max 20 per group).
- `pipeline/fetch_sos_history.py` downloads the filing history; `pipeline/m4c_records.py` builds the tables.

## Zoning capacity and trees (added 2026-12-01)

- **Zoning capacity (estimate):** City of Boulder zoning districts (city GIS) with the intensity standards of Boulder Revised Code 9-8-1 as amended by Ordinance 8666 (2025). Allowed homes = lot area ÷ lot area per home, or lot × FAR ÷ 1,000 sq ft where only FAR limits density, plus one ADU on low-density lots. Height, setbacks, coverage, parking, historic districts and site review are not modeled. Stacked condo footprints are counted once. `pipeline/m4d_zoning_trees.py`.
- **Trees:** 49,589 public street and park trees from the city's tree inventory (`parks/TreesOpenData`), shown as points (layer `tr`, z14+) with species, trunk diameter, site and owner. Condition is not published.
- **Canopy:** share of each lot under tree canopy from the city's 2021 NAIP land cover (PlanIT Geo), read from the cached map tiles at zoom 16 (`pipeline/fetch_canopy.py`).

## Wildlife (added 2026-12-02)

- **Map mode "Wildlife":** H3 resolution-9 blocks (~0.1 km², 1 to 2 city blocks) inside Boulder city limits with at least 3 records, coloured by **species expected per 100 records** (abundance rarefaction, with Chao1 extrapolation up to twice the sample as in iNEXT; blocks with fewer than 50 records are grey). This keeps busy trails and eBird hotspots from looking richer just because more people look there. Toggles for black bear, mountain lion, owls, foxes, coyote and bobcat, and a month slider.
- **Property tab "Wildlife":** the block under the home and the blocks next to it: records by month, the animals recorded (month only), most-recorded birds, and a CC-licensed iNaturalist photo of each species with credit.
- **Sources:** iNaturalist research-grade animal observations in place 8547 (City of Boulder), licensed CC0, CC BY or CC BY-NC, from the API; eBird Basic Dataset records as published on GBIF (dataset `4fa7b334-…`, CC BY), scanned from GBIF's December 2026 Parquet snapshot on AWS Open Data. Records since 2000. eBird points are checklist locations.
- **Privacy:** no point is published, only blocks. Obscured or private iNaturalist records and records with public accuracy over 500 m are dropped. Only the month is kept, never the date. Bears and mountain lions are never placed more precisely than a block. Pets and livestock are left out.
- **Validation** (`pipeline/m4f_validate.py` -> `out/wildlife_validation.json`): eBird counts in the city bbox match GBIF's live API exactly (1,262,830, and by year); iNaturalist counts match iNaturalist's own map in 6 of 6 test boxes and its top-15 species counts within 2.
- `pipeline/fetch_wildlife.py` downloads the inputs into `raw/wildlife/`; `pipeline/m4f_wildlife.py` writes `wildlife.json`.

import re
from functools import lru_cache

GOV = re.compile(r"\b(COUNTY OF|CITY OF|TOWN OF|STATE OF|UNITED STATES|USA\b|SCHOOL DIST|SCHOOL DISTRICT|REGENTS|UNIVERSITY OF COLORADO|HOUSING AUTH|BOULDER HOUSING PARTNERS|AUTHORITY|METRO(POLITAN)? DIST|SANITATION|WATER (AND|&) SAN|WATER DIST|FIRE PROT|IRRIGAT|DITCH CO|RESERVOIR CO|BOULDER COUNTY|CITY & COUNTY|RECREATION DIST|LIBRARY DIST|DISTRICT\b|URBAN RENEWAL|COLO(RADO)? DEPT|DEPARTMENT OF)")
NONPROFIT = re.compile(r"\b(CHURCH|MINISTR|PARISH|DIOCESE|ARCHDIOCESE|CONGREGATION|SYNAGOGUE|TEMPLE|FOUNDATION|HABITAT FOR HUMANITY|LAND TRUST|CONSERVANCY|HOMEOWNERS?|HOME OWNERS|OWNERS ASS|CONDO(MINIUM)? ASS|HOA\b|ASSOCIATION|ASSOCS?\b(?!/)|ASSN|HMWNRS|HOMEOWNER|COOPERATIVE|CO-OP|SOCIETY|CLUB\b|NONPROFIT|NON-PROFIT|SCHOOL\b|ACADEMY|HOSPITAL|CEMETERY)")
LLC = re.compile(r"\b(L\.?\s?L\.?\s?C\.?|LIMITED LIABILITY|L\s?C)\b")
PARTNER = re.compile(r"\b(L\.?L\.?L\.?P|L\.?L\.?P|L\.?P\.?|LIMITED PARTNERSHIP|PARTNERSHIP|PARTNERS|LTD|LIMITED)\b")
TRUST = re.compile(r"\b(TRUST|TRUSTEES?|TRUSTS|TR\b|TRS\b|REVOCABLE|REV TR|LIVING TR|FAMILY TR|ESTATE OF|IRREVOCABLE)")
CORP = re.compile(r"\b(INC\.?|INCORPORATED|CORP\.?|CORPORATION|COMPANY|CO\.?$|BANK|N\.?A\.?$|HOLDINGS|PROPERTIES|PROPERTY|INVESTMENTS?|INVESTORS|REALTY|REIT|FUND|CAPITAL|ENTERPRISES|DEVELOPMENT|DEVELOPERS|HOMES|BUILDERS|VENTURES|GROUP|MANAGEMENT|EQUITIES|ASSETS|RESIDENTIAL|APARTMENTS|RENTALS|LEASING|SERVICES|PLC|GMBH|S\.?A\.?$)\b")
PERSONAL_TRUST = re.compile(r"\b(REVOCABLE|LIVING|FAMILY|IRREVOCABLE|ESTATE OF|TRUSTEES?|\bTR\b|\bTRS\b)\b")

# nonprofit / public affordable-housing providers (checked before trust/person rules)
AFF_PROVIDER = re.compile(r"(HOUSING AUTH|BOULDER HOUSING PARTNERS|THISTLE COMMUNITY|HABITAT FOR HUMANITY|FLATIRONS HABITAT|ECLT\b|ELEVATION COMMUNITY LAND|COMMUNITY LAND TRUST|\bLAND TRUST\b|COMMUNITY HOUSING|ATTENTION HOMES|MERCY HOUSING|CATHOLIC CHARIT|AFFORDABLE|SENIOR HOUSING|HOUSING HELPERS|LONGMONT HOUSING|BOULDER COUNTY HOUSING)")

def classify(name: str) -> str:
    n = (name or "").upper()
    if not n.strip(): return "unknown"
    if AFF_PROVIDER.search(n) and not LLC.search(n) and not GOV.search(n): return "nonprofit_hoa"
    if GOV.search(n) and not LLC.search(n): return "government"
    if LLC.search(n): return "llc"
    if TRUST.search(n) and not NONPROFIT.search(n): return "trust"
    if NONPROFIT.search(n): return "nonprofit_hoa"
    if PARTNER.search(n): return "partnership"
    if CORP.search(n): return "corporation"
    return "person"

ENTITY_TYPES = {"llc","partnership","corporation"}

SUFFIX = re.compile(r"\b(L\.?\s?L\.?\s?C\.?|LIMITED LIABILITY COMPANY|LLLP|LLP|L\.?P\.?|INC\.?|INCORPORATED|CORP\.?|CORPORATION|COMPANY|CO\.?|LTD\.?|LIMITED|THE|A COLORADO|A DELAWARE|OF COLORADO)\b")
def norm_entity_name(name: str) -> str:
    n = (name or "").upper()
    n = re.sub(r",?\s*(DISSOLVED|DELINQUENT).*$", "", n)
    n = n.replace("&", " AND ")
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    n = SUFFIX.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()

# --- address normalization: USPS Pub 28 via usaddress-scourgify, fallback regex ---
from scourgify import normalize_address_record
_ABBR = {"STREET":"ST","AVENUE":"AVE","ROAD":"RD","DRIVE":"DR","LANE":"LN","COURT":"CT","CIRCLE":"CIR","PLACE":"PL","BOULEVARD":"BLVD","PARKWAY":"PKWY","HIGHWAY":"HWY","TRAIL":"TRL","SUITE":"STE","APARTMENT":"APT","NORTH":"N","SOUTH":"S","EAST":"E","WEST":"W","POST OFFICE BOX":"PO BOX","P O BOX":"PO BOX"}
def _fallback(line):
    s = re.sub(r"[^A-Z0-9# ]", " ", line.upper())
    s = re.sub(r"\bP\s*O\s*BOX\b", "PO BOX", s)
    toks = [_ABBR.get(t, t) for t in s.split()]
    return " ".join(toks)

@lru_cache(maxsize=None)
def norm_address(line1: str, line2: str, city: str, state: str, zipc: str):
    """Return (street_key, full_key). street_key drops unit; full_key keeps unit+zip5."""
    line1 = (line1 or "").strip(); line2 = (line2 or "").strip()
    city = (city or "").strip().upper(); state = (state or "").strip().upper()
    z = re.sub(r"[^0-9]", "", zipc or "")[:5]
    if not line1: return None, None
    a1, a2 = None, None
    try:
        r = normalize_address_record({"address_line_1": line1, "address_line_2": line2 or None,
                                      "city": city or "BOULDER", "state": state or "CO", "postal_code": z or None})
        a1, a2 = r.get("address_line_1"), r.get("address_line_2")
    except Exception:
        a1 = _fallback(line1); a2 = _fallback(line2) if line2 else None
    a1 = re.sub(r"\s+", " ", (a1 or "").upper()).strip()
    a2 = re.sub(r"\s+", " ", (a2 or "").upper()).strip() if a2 else ""
    # strip unit embedded in line1 for street key
    street = re.sub(r"\s+(STE|APT|UNIT|#|BLDG|FL|RM)\s*\S+$", "", a1)
    street_key = f"{street}|{city}|{state}"
    full_key = f"{a1} {a2}".strip() + f"|{z or city}"
    return street_key, full_key

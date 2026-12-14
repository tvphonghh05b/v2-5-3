import difflib
import re
from typing import List, Dict, Tuple, Optional

UNIT_TOKENS = {
    "KG", "KGS", "KILO", "KILOS", "G", "GM", "GMS", "GR", "GRM", "GRAM", "GRAMS", "LB", "LBS",
    "PC", "PCS", "PIECE", "PIECES", "EA", "EACH", "NO", "NOS", "UNIT", "UNITS",
    "PKT", "PKTS", "PACK", "PACKS", "PKG", "PKGS", "BAG", "BAGS", "SACK", "SACKS", "POUCH",
    "CTN", "CTNS", "CARTON", "CARTONS", "BOX", "BOXES", "CASE", "CASES", "CS", "CRATE", "CRATES",
    "BTL", "BTLS", "BOTTLE", "BOTTLES", "TIN", "TINS", "CAN", "CANS", "JAR", "JARS", "TUB",
    "LTR", "LTRS", "L", "LT", "LITRE", "LITRES", "LITER", "LITERS", "ML", "GAL", "GALLON", "DRUM",
    "TRAY", "TRAYS", "DOZ", "DOZEN", "SET", "SETS", "ROLL", "ROLLS", "BAR", "BARS",
    "TUBE", "TUBES", "PAIL", "BUCKET", "BUNCH", "HEAD", "SLAB", "BLOCK", "SLEEVE", "CUP", "CUPS",
}

UNIT_ALT = "|".join(sorted(UNIT_TOKENS, key=len, reverse=True))
GLUED_NUM_UNIT_RE = re.compile(rf"(?<!\w)(\d+(?:,\d{{3}})*(?:\.\d+)?)({UNIT_ALT})(?!\w)", re.I)
GLUED_UNIT_NUM_RE = re.compile(rf"(?<!\w)({UNIT_ALT})(\d+(?:,\d{{3}})*(?:\.\d+)?)(?!\w)", re.I)
GLUED_CURR_RE = re.compile(r"(USD|AED|EUR|GBP|\$)\s*(\d)", re.I)
KERNING_COMMA_NUM_RE = re.compile(r"(?<!\d)(\d{1,2})\s+(\d{1,2},\d{3}(?:\.\d+)?)")
KERNING_DEC_NUM_RE = re.compile(r"(?<!\d)(\d+)\s+(\.\d{2})(?!\d)")

SKIP_LINE_EXACT = {
    "TOTAL", "TOTAL:", "SUBTOTAL", "SUB TOTAL", "SUB-TOTAL", "GRAND TOTAL",
    "NET TOTAL", "SUM TOTAL", "AMOUNT", "USD", "NET", "GROSS", "E. & O.E.", "E.&O.E.",
    "ZERO RATED", "STANDARD RATED", "EXEMPT", "OUT OF SCOPE", "REVERSE CHARGE",
}

SKIP_LINE_PHRASES = (
    "SUM TOTAL", "SUBTOTAL", "SUB TOTAL", "SUB-TOTAL", "GRAND TOTAL", "NET TOTAL",
    "TOTAL AMOUNT", "TOTAL USD", "TOTAL IN USD", "TOTAL VALUE", "BALANCE DUE",
    "AMOUNT DUE", "INVOICE TOTAL", "ASSESABLE VALUE", "ASSESSABLE VALUE",
    "TAXABLE VALUE", "TOTAL TAX", "VAT AMOUNT", "TOTAL VAT", "TOTAL QTY",
    "TOTAL QUANTITY", "ZERO RATED", "STANDARD RATED", "EXEMPT SUPPLIES",
    "VAT SUMMARY", "TAX SUMMARY", "HSN/SAC", "HSN CODE",
    "DELIVERY CHARGE", "HANDLING CHARGE", "PORT CHARGE",
    "TRANSPORTATION", "AMOUNT IN WORDS", "SAY US DOLLARS", "ONLY.",
    "BANK DETAILS", "ACCOUNT NO", "SWIFT CODE", "IBAN", "BENEFICIARY",
    "AUTHORISED SIGNATORY", "AUTHORIZED SIGNATORY", "COMPUTER GENERATED",
    "RECEIVED IN GOOD", "SHIP CHANDLERS", "SHIP CHANDLER", "INVOICE NO",
    "INVOICE DATE", "TAX INVOICE", "PROFORMA INVOICE", "DELIVERY NOTE",
    "VESSEL NAME", "IMO NO", "PORT OF DELIVERY", "DESCRIPTION OF GOODS",
    "UNIT PRICE", "SR.NO", "SL.NO", "S.NO", "SL NO", "ITEM CODE", "IMPA CODE",
    "CONTINUED ON NEXT", "BROUGHT FORWARD", "CARRIED FORWARD", "PAGE TOTAL",
)

BOND_HINT_KEYWORDS = (
    "MARLBORO", "DUNHILL", "WINSTON", "CAMEL", "PARLIAMENT", "BENSON", "ROTHMANS",
    "CIGARETTE", "TOBACCO", "MINERAL WATER", "PEPSI", "7 UP", "7UP", "COCA COLA",
    "COKE", "MIRINDA", "MIRANDA", "SHANI", "FANTA", "SPRITE", "SOFT DRINK",
    "SHOWERGEL", "SHOWER GEL", "BODY WASH", "SHAMPOO", "TOOTH PASTE", "TOOTHPASTE",
    "TOOTH BRUSH", "TOOTHBRUSH", "POTATO CHIPS", "PRINGLES", "MIXED NUTS", "MIX NUT",
    "BISCUIT", "DEODORANT", "RAZOR", "SHAVING", "BEER", "WHISKY", "VODKA",
)

NUM_TOKEN_RE = re.compile(r"^-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
PCT_TOKEN_RE = re.compile(r"^-?\d+(?:\.\d+)?%$")
DISCOUNT_RE = re.compile(
    r"(?:LESS\s+)?(\d{1,2}(?:\.\d+)?)\s*%\s*DISCOUNT|DISCOUNT\s*[:\-]?\s*(\d{1,2}(?:\.\d+)?)\s*%",
    re.I,
)
GRAND_TOTAL_PATTERNS = [
    re.compile(r"(?:SUM\s+TOTAL|GRAND\s+TOTAL|INVOICE\s+TOTAL|NET\s+TOTAL|TOTAL\s+AMOUNT|TOTAL\s+USD)\s*[:\-]?\s*(?:USD|US\$|\$)?\s*([\d,\s]+\.\d{2})", re.I),
    re.compile(r"(?:ASSESABLE|ASSESSABLE)\s+VALUE[\s\S]{0,40}?(?:USD|US\$|\$)?\s*([\d,\s]+\.\d{2})", re.I),
    re.compile(r"(?:^|\n)\s*TOTAL\s*[:\-]?\s*(?:USD|US\$|\$)\s*([\d,\s]+\.\d{2})", re.I),
]
PACK_SIZE_NOISE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:GM|GMS|GR|GRM|GRMS|GRAM|GRAMS|G|KG|KGS|ML|L|LTR|LTRS|OZ|LB)\b",
    re.I,
)


def parse_number(token: str) -> Optional[float]:
    if token is None:
        return None
    s = str(token).strip()
    if not s:
        return None
    s = re.sub(r"(?:US\$|USD|AED|EUR|GBP|\$)", "", s, flags=re.I).strip()
    if not s or s.endswith("%"):
        return None
    if "," in s and "." not in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def extract_number_and_unit(cell_text: str) -> Tuple[Optional[float], str]:
    """Extract numeric value AND optional unit from cells like '25.00 KG', '4.00PKT', '$5.42'."""
    if cell_text is None:
        return None, ""
    s = preprocess_line(str(cell_text))
    if not s:
        return None, ""
    num = None
    unit = ""
    for tok in s.split():
        up = tok.upper().rstrip(".")
        if up in UNIT_TOKENS and not unit:
            unit = up
        elif num is None:
            v = parse_number(tok)
            if v is not None:
                num = v
    return num, unit


def preprocess_line(text: str) -> str:
    """Normalize whitespace, fix kerning splits in numbers, and split glued number+unit / currency tokens."""
    s = " ".join((text or "").replace("\u00a0", " ").split())
    s = KERNING_COMMA_NUM_RE.sub(r"\1\2", s)
    s = KERNING_DEC_NUM_RE.sub(r"\1\2", s)
    s = GLUED_CURR_RE.sub(r"\1 \2", s)
    s = GLUED_NUM_UNIT_RE.sub(r"\1 \2", s)
    s = GLUED_UNIT_NUM_RE.sub(r"\1 \2", s)
    s = re.sub(r"%(\d)", r"% \1", s)
    return s


def _is_skip_row(text: str) -> bool:
    up = " ".join((text or "").upper().split())
    if not up or len(up) < 2:
        return True
    if up in SKIP_LINE_EXACT:
        return True
    if re.match(r"^(?:SUM\s+)?TOTAL\b", up) or re.match(r"^LESS\s+DISCOUNT\b", up) or re.match(r"^DISCOUNT\b", up):
        return True
    if re.match(r"^PAGE\s+\d+", up):
        return True
    for kw in SKIP_LINE_PHRASES:
        if kw in up:
            return True
    return False


def _normalize_text(s: str, strip_sizes: bool = False) -> str:
    s = (s or "").upper()
    if strip_sizes:
        s = PACK_SIZE_NOISE_RE.sub(" ", s)
    s = s.replace("&", " AND ").replace("/", " ").replace("-", " ")
    s = re.sub(r"[^A-Z0-9\s]", " ", s)
    replacements = {
        "POTATOES": "POTATO", "POTATOS": "POTATO",
        "TOMATOES": "TOMATO", "TOMATOS": "TOMATO",
        "ONIONS": "ONION", "CABBAGES": "CABBAGE",
        "CARROTS": "CARROT", "APPLES": "APPLE",
        "ORANGES": "ORANGE", "LEMONS": "LEMON",
        "BANANAS": "BANANA", "EGGS": "EGG",
        "MARLBOROB": "MARLBORO", "MACKREL": "MACKEREL",
        "COCUNUT": "COCONUT", "MACRONI": "MACARONI",
        "BISCUITS": "BISCUIT", "NUTS": "NUT",
        "DRINKS": "DRINK", "CHILLI": "CHILI", "CHILLIES": "CHILI",
        "YOGHURT": "YOGURT", "FRIED": "FRY", "CHANA": "CHANNA",
        "CHAAT": "CHAT", "BIRYANI": "BIRIYANI", "BONELESS": "BONELESS",
        "LITRE": "L", "LITER": "L", "LTR": "L",
        "KGS": "KG", "GMS": "GM", "GRM": "GM", "GRMS": "GM", "GRAMS": "GM",
        "PCS": "PC", "PKTS": "PKT", "BTLS": "BTL", "CTNS": "CTN",
        "TINS": "TIN", "CANS": "CAN", "BOXES": "BOX", "CASES": "CASE",
    }
    noise_units = {"PKT", "PC", "KG", "GM", "L", "ML", "BTL", "TIN", "CAN", "BOX", "CTN", "CASE"}
    tokens = []
    for tok in s.split():
        tok = replacements.get(tok, tok)
        if strip_sizes and (tok in noise_units or tok.isdigit()):
            continue
        if len(tok) > 4 and tok.endswith("S") and not tok.endswith("SS"):
            tok = tok[:-1]
        tokens.append(tok)
    return " ".join(tokens)


def compute_match_score(pdf_name: str, excel_name: str) -> float:
    """Word-order independent similarity score in [0.0, 1.0] resilient to pack-size & typo differences."""
    n1_full = _normalize_text(pdf_name, strip_sizes=False)
    n2_full = _normalize_text(excel_name, strip_sizes=False)
    if not n1_full or not n2_full:
        return 0.0
    if n1_full == n2_full:
        return 1.0

    n1 = _normalize_text(pdf_name, strip_sizes=True) or n1_full
    n2 = _normalize_text(excel_name, strip_sizes=True) or n2_full
    if n1 == n2:
        return 0.98

    t1 = set(n1.split())
    t2 = set(n2.split())
    s1 = " ".join(sorted(t1))
    s2 = " ".join(sorted(t2))
    if s1 == s2:
        return 0.97

    seq_sorted = difflib.SequenceMatcher(None, s1, s2).ratio()

    matched_1 = 0.0
    for w1 in t1:
        best_w = max(difflib.SequenceMatcher(None, w1, w2).ratio() for w2 in t2)
        if best_w >= 0.78:
            matched_1 += best_w
    matched_2 = 0.0
    for w2 in t2:
        best_w = max(difflib.SequenceMatcher(None, w2, w1).ratio() for w1 in t1)
        if best_w >= 0.78:
            matched_2 += best_w

    rec1 = matched_1 / len(t1)
    rec2 = matched_2 / len(t2)
    tok_f1 = (2 * rec1 * rec2 / (rec1 + rec2)) if (rec1 + rec2) > 0 else 0.0

    score = 0.35 * seq_sorted + 0.65 * tok_f1
    if t1.issubset(t2) or t2.issubset(t1):
        score = max(score, min(0.94, 0.72 + 0.22 * (min(len(t1), len(t2)) / max(len(t1), len(t2)))))
    return min(1.0, score)


def _clean_description(desc: str) -> Tuple[str, str]:
    s = " ".join((desc or "").split())
    s = re.sub(r"^\d{1,4}[\.\)\-]?\s+", "", s)
    s = re.sub(r"^\d{5,8}\s*[-:]?\s+", "", s)
    unit = ""
    parts = s.split()
    if len(parts) >= 2 and parts[-1].upper().rstrip(".") in UNIT_TOKENS:
        unit = parts[-1].upper().rstrip(".")
        s = " ".join(parts[:-1])
    return s.strip(" -|:\t"), unit


def _reconcile_numbers(qty: Optional[float], price: Optional[float], total: Optional[float]):
    if qty is None or qty <= 0:
        return None, None, None
    if price is not None and total is not None:
        if price == 0 and total > 0:
            price = total / qty
        elif total == 0 and price > 0:
            total = qty * price
        return qty, price, total
    if price is not None and total is None:
        return qty, price, qty * price
    if total is not None and price is None:
        return qty, total / qty, total
    return None, None, None


def _detect_header_col_map(row: List[Optional[str]]) -> Dict[str, int]:
    """Identify Description, Qty, Unit, Rate/Price, Discount, Total/Amount columns in a table row."""
    cells = [" ".join(str(c or "").upper().split()) for c in row]
    found = {}
    for c_i, txt in enumerate(cells):
        if not txt:
            continue
        if any(k in txt for k in ("DESCRIPTION", "ITEM NAME", "PRODUCT", "COMMODITY", "PARTICULAR", "ARTICLE", "GOODS")) and "NO" not in txt:
            found.setdefault("desc", c_i)
        elif txt in ("ITEMS", "ITEM") and "desc" not in found:
            found["desc"] = c_i
        elif any(k in txt for k in ("UNIT PRICE", "U/PRICE", "U.PRICE", "RATE", "PRICE")) and "TOTAL" not in txt:
            found.setdefault("price", c_i)
        elif any(k in txt for k in ("AMOUNT", "TOTAL", "VALUE", "NET USD", "EXT")):
            found["total"] = c_i
        elif any(k in txt for k in ("DELIVERED", "SUPPLIED", "QTY", "QUANTITY", "ORD")):
            if "qty" not in found or any(k in txt for k in ("DELIV", "SUPP", "QTY")):
                found["qty"] = c_i
        elif txt in ("UNIT", "UOM", "U/M", "PER", "PACK", "PACKING"):
            found.setdefault("unit", c_i)
        elif "DISC" in txt:
            found.setdefault("disc", c_i)
    if "desc" in found and ("qty" in found or "total" in found or "price" in found):
        return found
    return {}


def _explode_multiline_table_rows(table: List[List[Optional[str]]], col_map: Dict[str, int]) -> List[List[str]]:
    """Explode Tally ERP multi-line packed table cells into individual row lists."""
    exploded = []
    qty_col = col_map.get("qty")
    tot_col = col_map.get("total")
    desc_col = col_map.get("desc")

    for row in table:
        if not row:
            continue
        split_cols = [
            [ln.strip() for ln in str(c or "").splitlines() if ln.strip()]
            for c in row
        ]
        n_qty = len(split_cols[qty_col]) if (qty_col is not None and qty_col < len(split_cols)) else 0
        n_tot = len(split_cols[tot_col]) if (tot_col is not None and tot_col < len(split_cols)) else 0
        n_items = max(n_qty, n_tot)

        if n_items <= 1:
            exploded.append([" ".join(lines) for lines in split_cols])
            continue

        desc_lines = split_cols[desc_col] if (desc_col is not None and desc_col < len(split_cols)) else []
        if len(desc_lines) > n_items:
            merged_desc = []
            for dl in desc_lines:
                if merged_desc and not re.match(r"^\d{1,4}[\.\)\-]?\s+", dl) and len(merged_desc) >= n_items:
                    merged_desc[-1] = f"{merged_desc[-1]} {dl}"
                else:
                    merged_desc.append(dl)
            desc_lines = merged_desc

        for idx in range(n_items):
            sub_row = []
            for c_i, col_lines in enumerate(split_cols):
                if c_i == desc_col:
                    sub_row.append(desc_lines[idx] if idx < len(desc_lines) else "")
                elif len(col_lines) == n_items:
                    sub_row.append(col_lines[idx])
                elif len(col_lines) > n_items and idx < len(col_lines):
                    sub_row.append(col_lines[idx])
                elif len(col_lines) == 1:
                    sub_row.append(col_lines[0])
                else:
                    sub_row.append(col_lines[idx] if idx < len(col_lines) else "")
            exploded.append(sub_row)
    return exploded


def _parse_structured_table(
    table: List[List[Optional[str]]],
    inherited_col_map: Optional[Dict[str, int]] = None,
    inherited_ncols: int = 0,
) -> Tuple[List[Dict], Dict[str, int], int]:
    if not table:
        return [], inherited_col_map or {}, inherited_ncols

    col_map = {}
    header_idx = -1
    ncols = max((len(r) for r in table if r), default=0)

    # Search up to first 22 rows (Page 1 often has 6-12 address/delivery rows above the item header!)
    for r_i, row in enumerate(table[:22]):
        cand = _detect_header_col_map(row)
        if cand:
            col_map = cand
            header_idx = r_i
            break

    if not col_map and inherited_col_map and ncols == inherited_ncols:
        col_map = dict(inherited_col_map)
        header_idx = -1

    items = []
    start_r = header_idx + 1 if header_idx >= 0 else 0
    body_rows = table[start_r:]

    if col_map:
        exploded_rows = _explode_multiline_table_rows(body_rows, col_map)
        for cells in exploded_rows:
            joined = " ".join(c for c in cells if c)
            if _is_skip_row(joined):
                continue
            if _detect_header_col_map(cells):
                continue

            desc_idx = col_map["desc"]
            desc_raw = cells[desc_idx] if desc_idx < len(cells) else ""
            if not desc_raw or _is_skip_row(desc_raw):
                continue
            desc, unit_from_desc = _clean_description(desc_raw)
            if not desc or len(desc) < 2 or not any(ch.isalpha() for ch in desc):
                continue

            unit = ""
            if "unit" in col_map and col_map["unit"] < len(cells):
                u_cand = cells[col_map["unit"]].upper().strip(".")
                if u_cand in UNIT_TOKENS:
                    unit = u_cand

            qty = qty_u = None
            if "qty" in col_map and col_map["qty"] < len(cells):
                qty, qty_u = extract_number_and_unit(cells[col_map["qty"]])
            price = None
            if "price" in col_map and col_map["price"] < len(cells):
                price, _ = extract_number_and_unit(cells[col_map["price"]])
            total = None
            if "total" in col_map and col_map["total"] < len(cells):
                total, _ = extract_number_and_unit(cells[col_map["total"]])
                if total is None and col_map["total"] + 1 < len(cells):
                    total, _ = extract_number_and_unit(cells[col_map["total"] + 1])

            unit = unit or qty_u or unit_from_desc or "PCS"

            if qty is None and total is None:
                fallback = _parse_text_line(joined)
                if fallback:
                    items.append(fallback)
                continue

            qty, price, total = _reconcile_numbers(qty, price, total)
            if qty is None or qty <= 0 or total is None or total < 0:
                continue

            if price is not None and total > 0 and abs(qty * price - total) > max(0.35, 0.03 * total):
                fallback = _parse_text_line(joined)
                if fallback and abs(fallback["qty"] * fallback["unit_price"] - fallback["total_usd"]) <= max(0.25, 0.02 * max(fallback["total_usd"], 1.0)):
                    items.append(fallback)
                    continue

            items.append({
                "description": desc,
                "unit": unit,
                "qty": round(qty, 4),
                "unit_price": round(price, 4),
                "total_usd": round(total, 2),
            })
    else:
        for row in body_rows:
            if not row:
                continue
            for sub_line in "\n".join(str(c or "") for c in row).splitlines():
                parsed = _parse_text_line(sub_line)
                if parsed:
                    items.append(parsed)

    return items, (col_map or inherited_col_map or {}), (ncols if col_map else inherited_ncols)


def _parse_text_line(line: str, two_num_is_qty_rate: bool = False) -> Optional[Dict]:
    """
    Robust invoice line parser supporting ALL maritime ship chandler formats:
    - Tally ERP:      365  PEPPER WHITE WHOLE  2.00 KG  10.84  KG  21.68
    - Glued unit:     376  PORK SHOULDER BONELESS  25.00KG  5.42  135.48
    - UAE VAT/Disc:   377  MUTTON LEG BONE-IN  20.00  KG  11.44  0%  0.00  228.81
    - Unit before qty:379  CHICKEN DRUMSTICK  KG  40.00  $3.16  $126.45
    - Standard 3-num: 1    PUMPKINS  KG  30  1.656  49.68
    """
    s = preprocess_line(line)
    if _is_skip_row(s):
        return None

    tokens = s.split()
    if len(tokens) < 3:
        return None

    PACK_ONLY_UNITS = {"GM", "GMS", "GR", "GRM", "GRMS", "GRAM", "GRAMS", "G", "ML", "OZ"}

    tail = []
    num_count = 0
    cut_idx = len(tokens)
    while cut_idx > 0:
        tok = tokens[cut_idx - 1]
        up = tok.upper().rstrip(".")
        if tok in ("-", "—", "|"):
            cut_idx -= 1
            continue
        if tok == "/":
            if num_count >= 2:
                break
            cut_idx -= 1
            continue
        if up in ("USD", "US$", "$", "AED", "EUR", "GBP"):
            cut_idx -= 1
            continue
        if PCT_TOKEN_RE.match(tok):
            pct_v = float(tok[:-1])
            tail.insert(0, (cut_idx - 1, "PCT", pct_v, tok))
            cut_idx -= 1
            continue
        if up in UNIT_TOKENS:
            if num_count >= 3 and up in PACK_ONLY_UNITS:
                break
            tail.insert(0, (cut_idx - 1, "UNIT", up, tok))
            cut_idx -= 1
            continue
        if NUM_TOKEN_RE.match(tok):
            if num_count >= 4:
                break
            num_v = parse_number(tok)
            if num_v is not None:
                tail.insert(0, (cut_idx - 1, "NUM", num_v, tok))
                num_count += 1
                cut_idx -= 1
                continue
        break

    nums = [(pos_i, item[2], item[3]) for pos_i, item in enumerate(tail) if item[1] == "NUM"]
    pcts = [item[2] for item in tail if item[1] == "PCT"]
    units = [(pos_i, item[2]) for pos_i, item in enumerate(tail) if item[1] == "UNIT"]

    if len(nums) < 2:
        return None

    desc_tokens = tokens[:cut_idx]
    if not desc_tokens:
        return None
    desc, desc_unit = _clean_description(" ".join(desc_tokens))
    if not desc or len(desc) < 2 or not any(ch.isalpha() for ch in desc):
        return None
    if _is_skip_row(desc):
        return None

    non_pack_units = [(pos_i, u) for pos_i, u in units if u not in PACK_ONLY_UNITS]
    if non_pack_units:
        unit = non_pack_units[0][1]
    elif units:
        unit = units[0][1]
    else:
        unit = desc_unit or "PCS"

    # Special case: when only 2 numbers exist AND the line ends with UNIT (e.g. "25 LETTUCE ICEBERG FRESH  10  3.61  KG"),
    # the 2nd number is Rate (Unit Price), NOT Total USD!
    if len(nums) == 2 and (two_num_is_qty_rate or (units and units[-1][0] == len(tail) - 1)):
        q_v, r_v = nums[0][1], nums[1][1]
        if q_v > 0 and r_v > 0:
            return {
                "description": desc,
                "unit": unit or "PCS",
                "qty": round(q_v, 4),
                "unit_price": round(r_v, 4),
                "total_usd": round(q_v * r_v, 2),
                "_inferred_total": True,
            }

    total_idx = len(nums) - 1
    while total_idx > 0 and nums[total_idx][1] <= 0:
        total_idx -= 1
    total = nums[total_idx][1]
    if total <= 0:
        return None

    cand_nums = nums[:total_idx]
    if not cand_nums:
        return None

    unit_positions = {pos_i for pos_i, _ in units}

    def is_unit_adjacent(tail_pos: int) -> bool:
        return (tail_pos - 1 in unit_positions) or (tail_pos + 1 in unit_positions)

    qty = None
    price = None

    disc_factors = [1.0]
    for pv in pcts:
        if 0 < pv <= 50:
            disc_factors.append(1.0 - pv / 100.0)

    best_pair = None
    for i in range(len(cand_nums)):
        tpos_a, a, _ = cand_nums[i]
        if a <= 0:
            continue
        for j in range(i + 1, len(cand_nums)):
            tpos_b, b, _ = cand_nums[j]
            if b <= 0:
                continue
            for df in disc_factors:
                calc = a * b * df
                err = abs(calc - total)
                tol = max(0.45, 0.03 * total)
                if err <= tol:
                    a_adj = is_unit_adjacent(tpos_a)
                    b_adj = is_unit_adjacent(tpos_b)
                    if b_adj and not a_adj and not (tpos_b + 1 in unit_positions and tpos_b - 1 not in unit_positions):
                        q_v, p_v = b, (total / b)
                    else:
                        q_v, p_v = a, (total / a if df != 1.0 else b)
                    penalty = err / max(total, 1.0) + (0.0 if df == 1.0 else 0.005) + 0.001 * (len(cand_nums) - 1 - j)
                    if best_pair is None or penalty < best_pair[0]:
                        best_pair = (penalty, q_v, p_v)

    if best_pair is not None:
        _, qty, price = best_pair
    elif len(cand_nums) >= 2:
        pos_cands = [(tp, v, raw) for tp, v, raw in cand_nums if v > 0]
        if len(pos_cands) >= 2:
            qty = pos_cands[0][1]
            price = total / qty
        elif len(pos_cands) == 1:
            qty = pos_cands[0][1]
            price = total / qty
    else:
        tpos_a, a, _ = cand_nums[0]
        if a > 0:
            qty = a
            price = total / a

    qty, price, total = _reconcile_numbers(qty, price, total)
    if qty is None:
        return None

    return {
        "description": desc,
        "unit": unit or "PCS",
        "qty": round(qty, 4),
        "unit_price": round(price, 4),
        "total_usd": round(total, 2),
    }


def _extract_orphan_amount(line_str: str) -> Optional[float]:
    s = preprocess_line(line_str)
    if not s or _is_skip_row(s):
        return None
    nums = []
    for tok in s.split():
        up = tok.upper().rstrip(".")
        if up in ("USD", "US$", "$", "AED", "EUR", "GBP", "-", "|") or up in UNIT_TOKENS or PCT_TOKEN_RE.match(tok):
            continue
        v = parse_number(tok)
        if v is not None:
            nums.append(v)
        else:
            return None
    if len(nums) == 1 and nums[0] > 0:
        return nums[0]
    return None


def _stitch_and_parse_lines(lines: List[str]) -> List[Dict]:
    items = []
    pending_desc = ""
    i = 0
    n = len(lines)
    while i < n:
        s = preprocess_line(lines[i])
        if not s or _is_skip_row(s):
            pending_desc = ""
            i += 1
            continue

        parsed = _parse_text_line(s)
        if parsed is not None:
            if i + 1 < n and parsed.get("_inferred_total"):
                orphan_amt = _extract_orphan_amount(lines[i + 1])
                if orphan_amt is not None:
                    calc = parsed["qty"] * parsed["unit_price"]
                    if abs(calc - orphan_amt) <= max(0.50, 0.03 * orphan_amt):
                        parsed["total_usd"] = round(orphan_amt, 2)
                        parsed.pop("_inferred_total", None)
                        items.append(parsed)
                        pending_desc = ""
                        i += 2
                        continue
            parsed.pop("_inferred_total", None)
            items.append(parsed)
            pending_desc = ""
            i += 1
            continue

        if pending_desc and re.match(r"^[\d\$\.,\s%A-Za-z/\-]+$", s) and re.search(r"\d+\.\d{2}", s):
            combined = f"{pending_desc}  {s}"
            parsed_comb = _parse_text_line(combined)
            if parsed_comb is not None:
                parsed_comb.pop("_inferred_total", None)
                items.append(parsed_comb)
                pending_desc = ""
                i += 1
                continue

        if any(ch.isalpha() for ch in s) and not re.search(r"\d+\.\d{2}", s) and len(s) >= 3:
            pending_desc = s
        else:
            pending_desc = ""
        i += 1
    return items


def _extract_column_aligned_items(pages_words: List[List[Dict]]) -> List[Dict]:
    """
    TILT-IMMUNE COLUMN-X + Y-PROXIMITY EXTRACTOR FOR ABBYY FINEREADER / TALLY INVOICES:
    Detects column X-bands (Description, Quantity, Rate, Unit, Amount) from the header on Page 1,
    then on EVERY page (1..N) pairs each Description row with the nearest Y cell in Quantity,
    Rate, Unit, and Amount (including Qty = 0 / Amount = 0.00 rows so rows never shift!).
    """
    col_x = {}
    header_y_p1 = None

    if not pages_words:
        return []

    for w in pages_words[0]:
        up = " ".join(w["text"].upper().split())
        xm = (w["x0"] + w["x1"]) / 2.0
        ym = (w["top"] + w["bottom"]) / 2.0
        if ("DESCRIPTION" in up or "GOODS" in up or "COMMODITY" in up) and "NO" not in up:
            col_x["desc"] = xm
            header_y_p1 = ym
        elif "QUANTITY" in up or "QTY" in up:
            col_x["qty"] = xm
        elif ("RATE" in up or "PRICE" in up) and "TOTAL" not in up:
            col_x["price"] = xm
        elif up in ("PER", "UNIT", "UOM", "U/M"):
            col_x["unit"] = xm
        elif "AMOUNT" in up or up == "TOTAL":
            col_x["total"] = xm

    if not {"desc", "qty", "price"}.issubset(col_x.keys()):
        return []

    ordered_cols = sorted(col_x.items(), key=lambda kv: kv[1])
    bounds = []
    for idx, (cname, xc) in enumerate(ordered_cols):
        # Include serial number + description on the left (x >= 45pt)
        left_b = 45.0 if idx == 0 else (ordered_cols[idx - 1][1] + xc) / 2.0
        right_b = 560.0 if idx == len(ordered_cols) - 1 else (xc + ordered_cols[idx + 1][1]) / 2.0
        if cname == "total":
            right_b = min(right_b, xc + 35.0)
        bounds.append((cname, left_b, right_b))

    def _nearest_by_y(target_y: float, bucket: List[Tuple[float, object]], max_dy: float = 5.0):
        best = None
        best_dy = max_dy + 0.01
        for y, val in bucket:
            dy = abs(y - target_y)
            if dy <= max_dy and dy < best_dy:
                best_dy = dy
                best = val
        return best

    all_items = []
    for p_idx, words in enumerate(pages_words):
        col_buckets = {cname: [] for cname, _, _ in bounds}
        for w in words:
            xm = (w["x0"] + w["x1"]) / 2.0
            ym = (w["top"] + w["bottom"]) / 2.0
            if p_idx == 0 and header_y_p1 is not None and ym <= header_y_p1 + 6.0:
                continue
            for cname, lb, rb in bounds:
                if lb <= xm <= rb:
                    col_buckets[cname].append((ym, w["x0"], w["text"]))
                    break

        def _collapse_col_lines(entries: List[Tuple[float, float, str]], check_skip: bool = False) -> List[Tuple[float, str]]:
            if not entries:
                return []
            entries.sort(key=lambda t: (round(t[0], 1), t[1]))
            grouped = []
            for y, x0, txt in entries:
                if grouped and abs(grouped[-1][0] - y) <= 4.5:
                    grouped[-1][1].append((x0, txt))
                else:
                    grouped.append([y, [(x0, txt)]])
            res = []
            for y, wlist in grouped:
                wlist.sort(key=lambda t: t[0])
                s = preprocess_line(" ".join(t[1] for t in wlist))
                if not s:
                    continue
                if check_skip and _is_skip_row(s):
                    continue
                res.append((y, s))
            return res

        desc_lines = [
            (y, s) for y, s in _collapse_col_lines(col_buckets["desc"], check_skip=True)
            if any(ch.isalpha() for ch in s) and len(_clean_description(s)[0]) >= 2
        ]
        # Keep v >= 0 (including Qty = 0 and Amount = 0.00!) so row alignment never shifts!
        qty_vals = []
        for y, s in _collapse_col_lines(col_buckets["qty"]):
            v, _ = extract_number_and_unit(s)
            if v is not None and v >= 0:
                qty_vals.append((y, v))
        rate_vals = []
        for y, s in _collapse_col_lines(col_buckets["price"]):
            v, _ = extract_number_and_unit(s)
            if v is not None and v >= 0:
                rate_vals.append((y, v))
        unit_vals = []
        if "unit" in col_buckets:
            for y, s in _collapse_col_lines(col_buckets["unit"]):
                u = s.upper().strip(".")
                if u in UNIT_TOKENS:
                    unit_vals.append((y, u))
        tot_vals = []
        if "total" in col_buckets:
            for y, s in _collapse_col_lines(col_buckets["total"]):
                v, _ = extract_number_and_unit(s)
                if v is not None and v >= 0:
                    tot_vals.append((y, v))

        for y_desc, raw_desc in desc_lines:
            desc_clean, u_desc = _clean_description(raw_desc)
            q = _nearest_by_y(y_desc, qty_vals, max_dy=5.5)
            r = _nearest_by_y(y_desc, rate_vals, max_dy=5.5)
            t = _nearest_by_y(y_desc, tot_vals, max_dy=5.5) if tot_vals else None
            u = _nearest_by_y(y_desc, unit_vals, max_dy=5.5) if unit_vals else None
            u = u or u_desc or "KG"

            if q is None or q <= 0:
                continue
            if r is None and t is None:
                continue
            if r is None and t is not None:
                r = t / q
            if t is None and r is not None:
                t = round(q * r, 2)
            elif r is not None and t is not None:
                # Verify mathematical consistency: q * r ≈ t (allow up to 4% rounding variance)
                if t == 0 and r > 0:
                    t = round(q * r, 2)
                elif abs(q * r - t) > max(0.50, 0.04 * max(t, q * r)):
                    t = round(q * r, 2)

            all_items.append({
                "description": desc_clean,
                "unit": u,
                "qty": round(q, 4),
                "unit_price": round(r, 4),
                "total_usd": round(t, 2),
            })

    return all_items


def _deskew_and_group_words(words: List[Dict], y_tol: float = 5.0) -> List[str]:
    if not words:
        return []
    pts = [((w["x0"] + w["x1"]) / 2.0, (w["top"] + w["bottom"]) / 2.0, w["x0"], w["text"]) for w in words]

    best_slope = 0.0
    best_score = -1
    for m_step in range(-50, 51, 5):  # up to +/- 30pt tilt across page width
        slope = m_step / 1000.0
        ys = sorted(ym - slope * xm for xm, ym, _, _ in pts)
        clusters = 0
        for k in range(1, len(ys)):
            if ys[k] - ys[k - 1] <= 3.5:
                clusters += 1
        if clusters > best_score:
            best_score = clusters
            best_slope = slope

    adjusted = [(ym - best_slope * xm, x0, txt) for xm, ym, x0, txt in pts]
    adjusted.sort(key=lambda t: (round(t[0], 1), t[1]))

    rows = []
    for y, x0, txt in adjusted:
        if rows and abs(rows[-1]["y"] - y) <= y_tol:
            rows[-1]["items"].append((x0, txt))
        else:
            rows.append({"y": y, "items": [(x0, txt)]})

    out_lines = []
    for r in rows:
        r["items"].sort(key=lambda it: it[0])
        out_lines.append(" ".join(it[1] for it in r["items"]))
    return out_lines


def _extract_invoice_grand_total(full_text: str) -> Optional[float]:
    if not full_text:
        return None
    norm_txt = KERNING_COMMA_NUM_RE.sub(r"\1\2", full_text)
    candidates = []
    for pat in GRAND_TOTAL_PATTERNS:
        for m in pat.finditer(norm_txt):
            v = parse_number(m.group(1).replace(" ", ""))
            if v is not None and v > 0:
                candidates.append(v)
    if not candidates:
        return None
    return round(candidates[-1], 2)


def _extract_lines_pdfminer(pdf_path: str, y_tol: float = 5.0) -> Tuple[List[str], str, List[List[Dict]]]:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer, LTTextLine

    all_lines = []
    raw_chunks = []
    pages_words = []
    for page_layout in extract_pages(pdf_path, password=""):
        page_words = []
        for elem in page_layout:
            if isinstance(elem, LTTextContainer):
                for line in elem:
                    if isinstance(line, LTTextLine):
                        txt = line.get_text().strip()
                        if txt:
                            page_words.append({
                                "x0": line.x0,
                                "x1": line.x1,
                                "top": -line.y1,
                                "bottom": -line.y0,
                                "text": txt,
                            })
                            raw_chunks.append(txt)
        pages_words.append(page_words)
        all_lines.extend(_deskew_and_group_words(page_words, y_tol=y_tol))
    return all_lines, "\n".join(raw_chunks), pages_words


def _extract_lines_pypdf(pdf_path: str) -> Tuple[List[str], str]:
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            pass
    lines = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        for ln in txt.splitlines():
            if ln.strip():
                lines.append(ln.strip())
    return lines, "\n".join(lines)


def _choose_best_extraction(candidates: List[Tuple[str, List[Dict]]], invoice_total: Optional[float]) -> Tuple[str, List[Dict]]:
    valid = [(eng, lst) for eng, lst in candidates if lst]
    if not valid:
        return "none", []
    if invoice_total and invoice_total > 0:
        def _rank(pair):
            _, lst = pair
            s = sum(x["total_usd"] for x in lst)
            diff = abs(s - invoice_total)
            return (diff, -len(lst))
        valid.sort(key=_rank)
        return valid[0]
    valid.sort(key=lambda pair: (len(pair[1]), sum(x["total_usd"] for x in pair[1])), reverse=True)
    return valid[0]


def extract_invoice_items_from_pdf(pdf_path: str) -> Dict:
    """
    Multi-engine PDF invoice extractor with tilt-immune X-column alignment, Tally multi-line
    cell explosion, 22-row deep header detection, and Invoice Grand Total reconciliation.
    """
    candidates = []
    full_text = ""
    raw_lines_preview = []

    # 1. Primary: pdfplumber (22-row deep table header + multi-page inheritance + X-column aligner)
    try:
        import pdfplumber
        text_parts = []
        table_items = []
        words_by_page = []
        inherited_map = {}
        inherited_ncols = 0

        with pdfplumber.open(pdf_path, password="") as pdf:
            for page in pdf.pages:
                ptxt = page.extract_text() or ""
                text_parts.append(ptxt)

                tables = page.extract_tables() or []
                for tbl in tables:
                    parsed_t, inherited_map, inherited_ncols = _parse_structured_table(
                        tbl, inherited_map, inherited_ncols
                    )
                    table_items.extend(parsed_t)

                words = page.extract_words(use_text_flow=False, keep_blank_chars=False) or []
                words_by_page.append(words)

        full_text = "\n".join(text_parts)
        if table_items:
            candidates.append(("pdfplumber-table", table_items))

        # Tilt-immune Column-X extractor on pdfplumber words
        col_x_items = _extract_column_aligned_items(words_by_page)
        if col_x_items:
            candidates.append(("pdfplumber-col-x", col_x_items))

        for y_tol in (4.5, 7.5):
            grouped_lines = []
            for words in words_by_page:
                grouped_lines.extend(_deskew_and_group_words(words, y_tol=y_tol))
            if not raw_lines_preview and grouped_lines:
                raw_lines_preview = grouped_lines[:150]
            stitched = _stitch_and_parse_lines(grouped_lines)
            if stitched:
                candidates.append((f"pdfplumber-deskew-{y_tol}", stitched))
    except ImportError:
        pass
    except Exception:
        pass

    # 2. Secondary: pdfminer.six Column-X + deskewed coordinate extractor
    for y_tol in (4.5, 7.5):
        try:
            lines, full_text_m, pm_pages_words = _extract_lines_pdfminer(pdf_path, y_tol=y_tol)
            if len(full_text_m) > len(full_text):
                full_text = full_text_m
            if not raw_lines_preview and lines:
                raw_lines_preview = lines[:150]
            if y_tol == 4.5:
                pm_col_items = _extract_column_aligned_items(pm_pages_words)
                if pm_col_items:
                    candidates.append(("pdfminer-col-x", pm_col_items))
            pm_items = _stitch_and_parse_lines(lines)
            if pm_items:
                candidates.append((f"pdfminer-deskew-{y_tol}", pm_items))
        except Exception:
            pass

    # 3. Tertiary: pypdf
    if not candidates:
        try:
            lines, full_text_p = _extract_lines_pypdf(pdf_path)
            if len(full_text_p) > len(full_text):
                full_text = full_text_p
            if not raw_lines_preview and lines:
                raw_lines_preview = lines[:150]
            py_items = _stitch_and_parse_lines(lines)
            if py_items:
                candidates.append(("pypdf", py_items))
        except Exception:
            pass

    invoice_total = _extract_invoice_grand_total(full_text)
    engine_used, items = _choose_best_extraction(candidates, invoice_total)

    detected_discount_pct = 0.0
    m_disc = DISCOUNT_RE.search(full_text or "")
    if m_disc:
        val = m_disc.group(1) or m_disc.group(2)
        try:
            detected_discount_pct = float(val)
        except ValueError:
            pass

    extracted_total = round(sum(x["total_usd"] for x in items), 2)
    is_scanned = len((full_text or "").strip()) < 20
    return {
        "items": items,
        "is_scanned": is_scanned,
        "engine": engine_used,
        "invoice_total_usd": invoice_total,
        "extracted_total_usd": extracted_total,
        "detected_discount_pct": detected_discount_pct,
        "raw_text_preview": "\n".join(raw_lines_preview) if raw_lines_preview else (full_text or "")[:3000],
    }


def match_pdf_items_to_workbook(
    pdf_items: List[Dict],
    bond_catalog: List[Tuple[int, str]],
    prov_catalog: List[Tuple[int, str]],
    mode: str = "auto",
) -> List[Dict]:
    results = []
    for it in pdf_items:
        desc = it["description"]
        up_desc = desc.upper()

        best_bond = (None, "", 0.0)
        if mode in ("auto", "bond"):
            for r, name in bond_catalog:
                if not name:
                    continue
                sc = compute_match_score(desc, name)
                if sc > best_bond[2]:
                    best_bond = (r, name, sc)

        best_prov = (None, "", 0.0)
        if mode in ("auto", "provision"):
            for r, name in prov_catalog:
                if not name:
                    continue
                sc = compute_match_score(desc, name)
                if sc > best_prov[2]:
                    best_prov = (r, name, sc)

        target_sheet = " PROVISION"
        matched_row = None
        matched_name = ""
        score = 0.0

        if mode == "bond":
            target_sheet = "Bond Store Summary"
            matched_row, matched_name, score = best_bond
        elif mode == "provision":
            target_sheet = " PROVISION"
            matched_row, matched_name, score = best_prov
        else:
            bond_boost = 0.06 if any(kw in up_desc for kw in BOND_HINT_KEYWORDS) else 0.0
            if best_bond[2] + bond_boost >= best_prov[2] and best_bond[2] >= 0.50:
                target_sheet = "Bond Store Summary"
                matched_row, matched_name, score = best_bond
            elif best_prov[2] >= 0.50:
                target_sheet = " PROVISION"
                matched_row, matched_name, score = best_prov
            else:
                target_sheet = "Bond Store Summary" if bond_boost > 0 else " PROVISION"
                matched_row = None
                matched_name = ""
                score = max(best_bond[2], best_prov[2])

        if score < 0.62:
            matched_row = None
            matched_name = ""

        results.append({
            "include": True,
            "description": desc,
            "unit": it["unit"],
            "qty": it["qty"],
            "unit_price": it["unit_price"],
            "total_usd": it["total_usd"],
            "target_sheet": target_sheet,
            "matched_row": matched_row,
            "matched_name": matched_name,
            "score": round(score * 100, 1),
        })
    return results

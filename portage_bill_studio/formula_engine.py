import calendar
import datetime
import math
import re
from openpyxl.utils import column_index_from_string, get_column_letter

EXCEL_EPOCH = datetime.datetime(1899, 12, 30)
EXCEL_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!", "#CIRC!"}


class ExcelError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def is_error(val) -> bool:
    return isinstance(val, str) and val in EXCEL_ERRORS


def to_serial(val):
    """Convert date/datetime to Excel serial number (1900 date system)."""
    if isinstance(val, datetime.datetime):
        delta = val - EXCEL_EPOCH
        return delta.days + delta.seconds / 86400.0
    if isinstance(val, datetime.date):
        delta = datetime.datetime(val.year, val.month, val.day) - EXCEL_EPOCH
        return float(delta.days)
    return val


def serial_to_date(serial) -> datetime.date:
    if isinstance(serial, datetime.datetime):
        return serial.date()
    if isinstance(serial, datetime.date):
        return serial
    n = int(math.floor(float(serial)))
    return (EXCEL_EPOCH + datetime.timedelta(days=n)).date()


def to_number(val, strict: bool = False) -> float:
    if is_error(val):
        raise ExcelError(val)
    if val is None or val == "":
        if strict:
            raise ExcelError("#VALUE!")
        return 0.0
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, (datetime.datetime, datetime.date)):
        return float(to_serial(val))
    if isinstance(val, str):
        s = val.strip().replace(",", "")
        if s == "":
            if strict:
                raise ExcelError("#VALUE!")
            return 0.0
        try:
            return float(s)
        except ValueError:
            raise ExcelError("#VALUE!")
    raise ExcelError("#VALUE!")


def to_text(val) -> str:
    if is_error(val):
        raise ExcelError(val)
    if val is None:
        return ""
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (datetime.datetime, datetime.date)):
        return str(int(to_serial(val)))
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return f"{val:g}"
    return str(val)


def format_excel_date(dt_val, fmt: str) -> str:
    dt = serial_to_date(dt_val)
    months_short = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    months_full = ["January", "February", "March", "April", "May", "June",
                   "July", "August", "September", "October", "November", "December"]
    out = []
    i = 0
    n = len(fmt)
    while i < n:
        ch = fmt[i]
        low = ch.lower()
        if ch == "\\":
            if i + 1 < n:
                out.append(fmt[i + 1])
                i += 2
                continue
        if low in ("d", "m", "y"):
            j = i
            while j < n and fmt[j].lower() == low:
                j += 1
            tok = fmt[i:j]
            tlow = tok.lower()
            if tlow == "yyyy":
                out.append(f"{dt.year:04d}")
            elif tlow == "yy":
                out.append(f"{dt.year % 100:02d}")
            elif tlow == "mmmm":
                m_str = months_full[dt.month - 1]
                out.append(m_str.upper() if tok.isupper() else m_str)
            elif tlow == "mmm":
                m_str = months_short[dt.month - 1]
                out.append(m_str.upper() if tok.isupper() else m_str)
            elif tlow == "mm":
                out.append(f"{dt.month:02d}")
            elif tlow == "m":
                out.append(str(dt.month))
            elif tlow == "dd":
                out.append(f"{dt.day:02d}")
            elif tlow == "d":
                out.append(str(dt.day))
            else:
                out.append(tok)
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def format_cell_display(val, num_fmt: str = None) -> str:
    """Format an evaluated value nicely using the Excel cell's number_format."""
    if val is None or val == "":
        return ""
    if is_error(val):
        return val
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    nf = (num_fmt or "General").strip()
    if isinstance(val, (datetime.datetime, datetime.date)):
        clean_nf = re.sub(r"\[\$[^\]]*\]", "", nf).split(";")[0].replace("@", "").strip()
        if not clean_nf or clean_nf.lower() == "general":
            return val.strftime("%d-%b-%Y")
        return format_excel_date(val, clean_nf)
    if isinstance(val, (int, float)):
        # Check if number format is date-like
        clean_nf = re.sub(r"\[\$[^\]]*\]", "", nf).split(";")[0].strip()
        if any(k in clean_nf.lower() for k in ("yy", "mmm", "dd")):
            try:
                if val > 1000:
                    return format_excel_date(val, clean_nf.replace("@", "").strip())
            except Exception:
                pass
        if "%" in clean_nf:
            dec = 0
            m = re.search(r"\.(0+)", clean_nf)
            if m:
                dec = len(m.group(1))
            return f"{val * 100:.{dec}f}%"
        if clean_nf.lower() == "general":
            if abs(val) < 1e-12:
                return "0"
            if float(val).is_integer():
                return str(int(round(val)))
            return f"{val:.2f}" if abs(val) >= 0.01 else f"{val:g}"
        # Numeric format with decimals / thousands
        dec = 0
        m = re.search(r"\.([0#]+)", clean_nf)
        if m:
            dec = len(m.group(1))
        has_comma = "," in clean_nf
        if abs(val) < 1e-12:
            if "-" in clean_nf and clean_nf.count(";") >= 2:
                return "-"
            return f"{0:.{dec}f}" if dec > 0 else "0"
        if has_comma:
            return f"{val:,.{dec}f}"
        return f"{val:.{dec}f}" if dec > 0 else (str(int(round(val))) if float(val).is_integer() else f"{val:.2f}")
    return str(val)


# =============================================================================
# TOKENIZER & RECURSIVE-DESCENT EXCEL FORMULA EVALUATOR
# =============================================================================
TOKEN_SPEC = [
    ("WS", r"\s+"),
    ("STRING", r'"(?:""|[^"])*"'),
    ("ERR", r"#(?:REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!)"),
    ("SHEET_REF", r"(?:'(?:''|[^'])+'|[A-Za-z_][A-Za-z0-9_ .]*)!(?:#REF!|\$?[A-Za-z]{1,3}\$?[0-9]+(?::\$?[A-Za-z]{1,3}\$?[0-9]+)?)"),
    ("RANGE", r"\$?[A-Za-z]{1,3}\$?[0-9]+:\$?[A-Za-z]{1,3}\$?[0-9]+"),
    ("CELL", r"\$?[A-Za-z]{1,3}\$?[0-9]+(?![A-Za-z0-9_(])"),
    ("NUMBER", r"(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?"),
    ("FUNC", r"[A-Za-z_][A-Za-z0-9_.]*(?=\s*\()"),
    ("BOOL", r"\b(?:TRUE|FALSE)\b"),
    ("OP2", r"<=|>=|<>"),
    ("OP1", r"[+\-*/^&=<>]"),
    ("LPAREN", r"\("),
    ("RPAREN", r"\)"),
    ("COMMA", r","),
]
MASTER_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKEN_SPEC), re.I)
CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")



_REF_SHIFT_RE = re.compile(r'"(?:""|[^"])*"|(\'[^\']+\'!|[A-Za-z_][A-Za-z0-9_ .]*!)?(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(])')


def translate_excel_formula(formula: str, row_delta: int, col_delta: int) -> str:
    """Shift relative cell references in an Excel formula by (row_delta, col_delta), preserving $ locks and strings."""
    if not isinstance(formula, str) or not formula.startswith("="):
        return formula
    if row_delta == 0 and col_delta == 0:
        return formula

    def _repl(m):
        # Quoted string literal -> untouched
        if m.group(3) is None:
            return m.group(0)
        sheet_prefix = m.group(1) or ""
        col_abs = m.group(2)
        col_str = m.group(3)
        row_abs = m.group(4)
        row_num = int(m.group(5))

        col_idx = column_index_from_string(col_str.upper())
        new_col_idx = col_idx if col_abs == "$" else max(1, col_idx + col_delta)
        new_row_num = row_num if row_abs == "$" else max(1, row_num + row_delta)
        new_col_str = get_column_letter(new_col_idx)
        return f"{sheet_prefix}{col_abs}{new_col_str}{row_abs}{new_row_num}"

    return "=" + _REF_SHIFT_RE.sub(_repl, formula[1:])


def parse_cell_coord(coord: str):
    m = CELL_RE.match(coord.strip())
    if not m:
        raise ExcelError("#NAME?")
    col = column_index_from_string(m.group(1).upper())
    row = int(m.group(2))
    return row, col


class RefObj:
    """Represents a single cell or 2D range reference."""
    __slots__ = ("sheet", "r1", "c1", "r2", "c2", "is_range")

    def __init__(self, sheet: str, r1: int, c1: int, r2: int = None, c2: int = None):
        self.sheet = sheet
        self.r1 = r1
        self.c1 = c1
        if r2 is None:
            self.r2 = r1
            self.c2 = c1
            self.is_range = False
        else:
            self.r1, self.r2 = min(r1, r2), max(r1, r2)
            self.c1, self.c2 = min(c1, c2), max(c1, c2)
            self.is_range = True


class FormulaEvaluator:
    """Ultra-fast, pre-tokenized evaluator for all 23 sheets & 6,800+ formulas."""

    def __init__(self, wb):
        self.wb = wb
        self.cache = {}          # (sheet_name, row, col) -> evaluated Python value
        self.evaluating = set()
        self.formula_map = {}    # (sheet_name, row, col) -> formula string
        self.token_map = {}      # (sheet_name, row, col) -> pre-parsed token list
        self.raw_values = {}     # (sheet_name, row, col) -> non-formula raw value
        self._sheet_lookup = {}
        self.rebuild_index()

    @staticmethod
    def _tokenize(expr: str):
        tokens = []
        pos = 0
        n = len(expr)
        while pos < n:
            m = MASTER_RE.match(expr, pos)
            if not m:
                raise ExcelError("#NAME?")
            kind = m.lastgroup
            val = m.group()
            pos = m.end()
            if kind != "WS":
                tokens.append((kind, val))
        return tokens

    def rebuild_index(self):
        self.cache.clear()
        self.evaluating.clear()
        self.formula_map.clear()
        self.token_map.clear()
        self.raw_values.clear()
        self._sheet_lookup = {s.lower(): s for s in self.wb.sheetnames}
        for sn in self.wb.sheetnames:
            ws = self.wb[sn]
            for (r_idx, c_idx), cell in ws._cells.items():
                v = cell.value
                if v is None:
                    continue
                if isinstance(v, str) and v.startswith("="):
                    key = (sn, r_idx, c_idx)
                    self.formula_map[key] = v
                    try:
                        self.token_map[key] = self._tokenize(v[1:])
                    except Exception:
                        self.token_map[key] = None
                else:
                    self.raw_values[(sn, r_idx, c_idx)] = v

    def is_formula(self, sheet: str, row: int, col: int) -> bool:
        return (sheet, row, col) in self.formula_map

    def get_formula(self, sheet: str, row: int, col: int):
        return self.formula_map.get((sheet, row, col))

    def set_raw_value(self, sheet: str, row: int, col: int, value):
        """Update a non-formula cell and invalidate formula cache."""
        key = (sheet, row, col)
        if key in self.formula_map:
            raise PermissionError("Cannot overwrite a formula cell.")
        self.wb[sheet].cell(row, col).value = value
        if value is None:
            self.raw_values.pop(key, None)
        else:
            self.raw_values[key] = value
        self.cache.clear()
        self.evaluating.clear()


    def set_formula_or_value(self, sheet: str, row: int, col: int, value):
        """Update an editable-formula cell (such as DAYS) with either an Excel formula (=...) or a raw value."""
        key = (sheet, row, col)
        if isinstance(value, str) and value.strip().startswith("="):
            formula_str = value.strip()
            try:
                tokens = self._tokenize(formula_str[1:])
            except Exception as exc:
                raise ValueError(f"Invalid Excel formula syntax: {formula_str}") from exc
            self.wb[sheet].cell(row, col).value = formula_str
            self.formula_map[key] = formula_str
            self.token_map[key] = tokens
            self.raw_values.pop(key, None)
        else:
            self.wb[sheet].cell(row, col).value = value
            self.formula_map.pop(key, None)
            self.token_map.pop(key, None)
            if value is None:
                self.raw_values.pop(key, None)
            else:
                self.raw_values[key] = value
        self.cache.clear()
        self.evaluating.clear()

    def invalidate(self):
        self.cache.clear()
        self.evaluating.clear()

    def recalculate_all(self):
        self.invalidate()
        for key in list(self.formula_map.keys()):
            self.get_value(key[0], key[1], key[2])

    def _resolve_sheet(self, name: str) -> str:
        s = name.strip()
        if s.startswith("'") and s.endswith("'"):
            s = s[1:-1].replace("''", "'")
        if s in self.wb.sheetnames:
            return s
        low = s.lower()
        if low in self._sheet_lookup:
            return self._sheet_lookup[low]
        raise ExcelError("#REF!")

    def get_value(self, sheet: str, row: int, col: int):
        key = (sheet, row, col)
        if key in self.cache:
            return self.cache[key]
        if key not in self.formula_map:
            return self.raw_values.get(key, None)
        if key in self.evaluating:
            return "#CIRC!"
        self.evaluating.add(key)
        try:
            tokens = self.token_map.get(key)
            if tokens is None:
                res = "#NAME?"
            else:
                parser = _Parser(self, sheet, tokens)
                res = self._deref(parser.parse_expr())
        except ExcelError as ee:
            res = ee.code
        except ZeroDivisionError:
            res = "#DIV/0!"
        except Exception:
            res = "#VALUE!"
        finally:
            self.evaluating.discard(key)
        self.cache[key] = res
        return res

    def _deref(self, val):
        if isinstance(val, RefObj):
            return self.get_value(val.sheet, val.r1, val.c1)
        return val

    def _range_values_2d(self, ref: RefObj):
        grid = []
        sh = ref.sheet
        gv = self.get_value
        for r in range(ref.r1, ref.r2 + 1):
            grid.append([gv(sh, r, c) for c in range(ref.c1, ref.c2 + 1)])
        return grid

    def _range_values_flat(self, obj):
        if isinstance(obj, RefObj):
            sh = obj.sheet
            gv = self.get_value
            return [gv(sh, r, c) for r in range(obj.r1, obj.r2 + 1) for c in range(obj.c1, obj.c2 + 1)]
        return [obj]

    def eval_formula(self, current_sheet: str, expr: str):
        tokens = self._tokenize(expr)
        parser = _Parser(self, current_sheet, tokens)
        return self._deref(parser.parse_expr())


class _Parser:
    def __init__(self, ev: FormulaEvaluator, sheet: str, tokens: list):
        self.ev = ev
        self.sheet = sheet
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self, expected_kind=None, expected_val=None):
        tok = self.peek()
        if tok is None:
            raise ExcelError("#VALUE!")
        if expected_kind and tok[0] != expected_kind:
            raise ExcelError("#VALUE!")
        if expected_val and tok[1] != expected_val:
            raise ExcelError("#VALUE!")
        self.pos += 1
        return tok

    def parse_expr(self):
        return self.parse_comparison()

    def parse_comparison(self):
        left = self.parse_concat()
        while True:
            tok = self.peek()
            if tok and tok[0] in ("OP1", "OP2") and tok[1] in ("=", "<>", "<", ">", "<=", ">="):
                op = self.consume()[1]
                right = self.parse_concat()
                lv = self.ev._deref(left)
                rv = self.ev._deref(right)
                if is_error(lv):
                    raise ExcelError(lv)
                if is_error(rv):
                    raise ExcelError(rv)
                left = self._compare(lv, rv, op)
            else:
                break
        return left

    def _compare(self, lv, rv, op: str) -> bool:
        # Normalize None to "" or 0 depending on partner
        if lv is None and rv is None:
            lv_n, rv_n = 0.0, 0.0
        elif lv is None:
            if isinstance(rv, str):
                lv_n, rv_n = "", rv
            else:
                lv_n, rv_n = 0.0, to_number(rv)
        elif rv is None:
            if isinstance(lv, str):
                lv_n, rv_n = lv, ""
            else:
                lv_n, rv_n = to_number(lv), 0.0
        elif isinstance(lv, str) and isinstance(rv, str):
            lv_n, rv_n = lv.lower(), rv.lower()
        elif isinstance(lv, (int, float, datetime.date, datetime.datetime)) and isinstance(rv, (int, float, datetime.date, datetime.datetime)):
            lv_n, rv_n = to_number(lv), to_number(rv)
        elif isinstance(lv, bool) and isinstance(rv, bool):
            lv_n, rv_n = lv, rv
        else:
            # Excel type order: number < string < bool
            def rank(x):
                if isinstance(x, bool): return (2, int(x))
                if isinstance(x, str): return (1, x.lower())
                return (0, to_number(x))
            lv_n, rv_n = rank(lv), rank(rv)

        if op == "=": return lv_n == rv_n
        if op == "<>": return lv_n != rv_n
        if op == "<": return lv_n < rv_n
        if op == ">": return lv_n > rv_n
        if op == "<=": return lv_n <= rv_n
        if op == ">=": return lv_n >= rv_n
        raise ExcelError("#VALUE!")

    def parse_concat(self):
        left = self.parse_add()
        while True:
            tok = self.peek()
            if tok and tok[0] == "OP1" and tok[1] == "&":
                self.consume()
                right = self.parse_add()
                left = to_text(self.ev._deref(left)) + to_text(self.ev._deref(right))
            else:
                break
        return left

    def parse_add(self):
        left = self.parse_mul()
        while True:
            tok = self.peek()
            if tok and tok[0] == "OP1" and tok[1] in ("+", "-"):
                op = self.consume()[1]
                right = self.parse_mul()
                lv = to_number(self.ev._deref(left))
                rv = to_number(self.ev._deref(right))
                left = lv + rv if op == "+" else lv - rv
            else:
                break
        return left

    def parse_mul(self):
        left = self.parse_pow()
        while True:
            tok = self.peek()
            if tok and tok[0] == "OP1" and tok[1] in ("*", "/"):
                op = self.consume()[1]
                right = self.parse_pow()
                lv = to_number(self.ev._deref(left))
                rv = to_number(self.ev._deref(right))
                if op == "*":
                    left = lv * rv
                else:
                    if rv == 0:
                        raise ExcelError("#DIV/0!")
                    left = lv / rv
            else:
                break
        return left

    def parse_pow(self):
        left = self.parse_unary()
        tok = self.peek()
        if tok and tok[0] == "OP1" and tok[1] == "^":
            self.consume()
            right = self.parse_pow()
            return to_number(self.ev._deref(left)) ** to_number(self.ev._deref(right))
        return left

    def parse_unary(self):
        tok = self.peek()
        if tok and tok[0] == "OP1" and tok[1] in ("+", "-"):
            op = self.consume()[1]
            val = self.parse_unary()
            num = to_number(self.ev._deref(val))
            return num if op == "+" else -num
        return self.parse_primary()

    def parse_primary(self):
        tok = self.peek()
        if tok is None:
            return None
        kind, val = tok
        if kind == "NUMBER":
            self.consume()
            return float(val)
        if kind == "STRING":
            self.consume()
            return val[1:-1].replace('""', '"')
        if kind == "BOOL":
            self.consume()
            return val.upper() == "TRUE"
        if kind == "ERR":
            self.consume()
            raise ExcelError(val.upper())
        if kind == "SHEET_REF":
            self.consume()
            sh_part, ref_part = val.split("!", 1)
            if ref_part.upper() == "#REF!":
                raise ExcelError("#REF!")
            target_sheet = self.ev._resolve_sheet(sh_part)
            if ":" in ref_part:
                a, b = ref_part.split(":", 1)
                r1, c1 = parse_cell_coord(a)
                r2, c2 = parse_cell_coord(b)
                return RefObj(target_sheet, r1, c1, r2, c2)
            r1, c1 = parse_cell_coord(ref_part)
            return RefObj(target_sheet, r1, c1)
        if kind == "RANGE":
            self.consume()
            a, b = val.split(":", 1)
            r1, c1 = parse_cell_coord(a)
            r2, c2 = parse_cell_coord(b)
            return RefObj(self.sheet, r1, c1, r2, c2)
        if kind == "CELL":
            self.consume()
            r1, c1 = parse_cell_coord(val)
            return RefObj(self.sheet, r1, c1)
        if kind == "FUNC":
            fn_name = self.consume()[1].upper()
            self.consume("LPAREN")
            return self._eval_function(fn_name)
        if kind == "LPAREN":
            self.consume("LPAREN")
            inner = self.parse_expr()
            self.consume("RPAREN")
            return inner
        raise ExcelError("#VALUE!")

    def _parse_arg_list_lazy(self):
        """Returns list of raw token slices for lazy evaluation (IF, IFERROR)."""
        args = []
        depth = 0
        cur = []
        while self.pos < len(self.tokens):
            tok = self.tokens[self.pos]
            if tok[0] == "LPAREN":
                depth += 1
                cur.append(tok)
                self.pos += 1
            elif tok[0] == "RPAREN":
                if depth == 0:
                    self.pos += 1
                    args.append(cur)
                    return args
                depth -= 1
                cur.append(tok)
                self.pos += 1
            elif tok[0] == "COMMA" and depth == 0:
                args.append(cur)
                cur = []
                self.pos += 1
            else:
                cur.append(tok)
                self.pos += 1
        raise ExcelError("#VALUE!")

    def _eval_slice(self, tok_slice):
        if not tok_slice:
            return None
        sub = _Parser(self.ev, self.sheet, tok_slice)
        return sub.parse_expr()

    def _eval_function(self, fn: str):
        raw_args = self._parse_arg_list_lazy()
        # Handle empty call like FUNC()
        if len(raw_args) == 1 and len(raw_args[0]) == 0:
            raw_args = []

        # Lazy functions first: IF, IFERROR, IFNA
        if fn == "IF":
            cond = self.ev._deref(self._eval_slice(raw_args[0])) if len(raw_args) >= 1 else False
            if is_error(cond):
                raise ExcelError(cond)
            is_true = bool(to_number(cond)) if not isinstance(cond, bool) else cond
            if is_true:
                if len(raw_args) < 2 or not raw_args[1]:
                    return 0.0
                return self._eval_slice(raw_args[1])
            else:
                if len(raw_args) < 3:
                    return False
                if not raw_args[2]:
                    return 0.0
                return self._eval_slice(raw_args[2])

        if fn in ("IFERROR", "IFNA"):
            try:
                v = self.ev._deref(self._eval_slice(raw_args[0]))
                if is_error(v):
                    if fn == "IFERROR" or v == "#N/A":
                        return self._eval_slice(raw_args[1]) if len(raw_args) >= 2 and raw_args[1] else 0.0
                return v
            except ExcelError as ee:
                if fn == "IFERROR" or ee.code == "#N/A":
                    return self._eval_slice(raw_args[1]) if len(raw_args) >= 2 and raw_args[1] else 0.0
                raise

        # Eager evaluation for remaining functions
        args = [self._eval_slice(s) for s in raw_args]

        if fn == "SUM":
            total = 0.0
            for a in args:
                if isinstance(a, RefObj):
                    for v in self.ev._range_values_flat(a):
                        if is_error(v):
                            raise ExcelError(v)
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            total += float(v)
                else:
                    if a is not None:
                        total += to_number(a)
            return total

        if fn == "SUMPRODUCT":
            arrays = []
            for a in args:
                if isinstance(a, RefObj):
                    vals = self.ev._range_values_flat(a)
                else:
                    vals = [a]
                nums = []
                for v in vals:
                    if is_error(v):
                        raise ExcelError(v)
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        nums.append(float(v))
                    else:
                        nums.append(0.0)
                arrays.append(nums)
            if not arrays:
                return 0.0
            n = len(arrays[0])
            total = 0.0
            for i in range(n):
                prod = 1.0
                for arr in arrays:
                    prod *= arr[i] if i < len(arr) else 0.0
                total += prod
            return total

        if fn == "SUMIF":
            crit_ref = args[0]
            crit_val = self.ev._deref(args[1])
            sum_ref = args[2] if len(args) >= 3 else crit_ref
            crit_vals = self.ev._range_values_flat(crit_ref)
            sum_vals = self.ev._range_values_flat(sum_ref)
            total = 0.0
            for cv, sv in zip(crit_vals, sum_vals):
                if self._match_criteria(cv, crit_val):
                    if isinstance(sv, (int, float)) and not isinstance(sv, bool):
                        total += float(sv)
            return total

        if fn == "COUNT":
            cnt = 0
            for a in args:
                if isinstance(a, RefObj):
                    for v in self.ev._range_values_flat(a):
                        if isinstance(v, (int, float, datetime.date, datetime.datetime)) and not isinstance(v, bool):
                            cnt += 1
                else:
                    if isinstance(a, (int, float, datetime.date, datetime.datetime)) and not isinstance(a, bool):
                        cnt += 1
            return float(cnt)

        if fn == "VLOOKUP":
            lookup = self.ev._deref(args[0])
            table = args[1]
            col_idx = int(to_number(self.ev._deref(args[2])))
            exact = False
            if len(args) >= 4 and args[3] is not None:
                v4 = self.ev._deref(args[3])
                exact = not bool(v4) if isinstance(v4, bool) else (to_number(v4) == 0)
            grid = self.ev._range_values_2d(table)
            if col_idx < 1 or (grid and col_idx > len(grid[0])):
                raise ExcelError("#REF!")
            for row_vals in grid:
                if self._equal_lookup(row_vals[0], lookup):
                    return row_vals[col_idx - 1]
            raise ExcelError("#N/A")

        if fn == "HLOOKUP":
            lookup = self.ev._deref(args[0])
            table = args[1]
            row_idx = int(to_number(self.ev._deref(args[2])))
            grid = self.ev._range_values_2d(table)
            if row_idx < 1 or row_idx > len(grid):
                raise ExcelError("#REF!")
            header_row = grid[0]
            for ci, cell_v in enumerate(header_row):
                if self._equal_lookup(cell_v, lookup):
                    return grid[row_idx - 1][ci]
            raise ExcelError("#N/A")

        if fn == "MATCH":
            lookup = self.ev._deref(args[0])
            arr = self.ev._range_values_flat(args[1])
            for idx, v in enumerate(arr, start=1):
                if self._equal_lookup(v, lookup):
                    return float(idx)
            raise ExcelError("#N/A")

        if fn == "INDEX":
            arr_ref = args[0]
            r_num = int(to_number(self.ev._deref(args[1]))) if len(args) >= 2 and args[1] is not None else 1
            c_num = int(to_number(self.ev._deref(args[2]))) if len(args) >= 3 and args[2] is not None else 1
            grid = self.ev._range_values_2d(arr_ref)
            if len(grid) == 1 and len(args) < 3:
                # 1-row array indexed by column
                if r_num < 1 or r_num > len(grid[0]):
                    raise ExcelError("#REF!")
                return grid[0][r_num - 1]
            if r_num < 1 or r_num > len(grid) or c_num < 1 or c_num > len(grid[0]):
                raise ExcelError("#REF!")
            return grid[r_num - 1][c_num - 1]

        if fn == "DAY":
            v = self.ev._deref(args[0])
            dt = serial_to_date(v)
            return float(dt.day)

        if fn == "MONTH":
            v = self.ev._deref(args[0])
            dt = serial_to_date(v)
            return float(dt.month)

        if fn == "YEAR":
            v = self.ev._deref(args[0])
            dt = serial_to_date(v)
            return float(dt.year)

        if fn == "EOMONTH":
            dt = serial_to_date(self.ev._deref(args[0]))
            months = int(to_number(self.ev._deref(args[1])))
            total_m = (dt.year * 12 + (dt.month - 1)) + months
            y, m0 = divmod(total_m, 12)
            m = m0 + 1
            last_d = calendar.monthrange(y, m)[1]
            return datetime.datetime(y, m, last_d)

        if fn == "TEXT":
            val = self.ev._deref(args[0])
            fmt = to_text(self.ev._deref(args[1]))
            if isinstance(val, (datetime.datetime, datetime.date)) or any(k in fmt.lower() for k in ("d", "m", "y")):
                return format_excel_date(val, fmt)
            return format_cell_display(val, fmt)

        if fn == "UPPER":
            return to_text(self.ev._deref(args[0])).upper()

        if fn == "LOWER":
            return to_text(self.ev._deref(args[0])).lower()

        if fn == "TRIM":
            return " ".join(to_text(self.ev._deref(args[0])).strip().split())

        if fn == "ROUND":
            val = to_number(self.ev._deref(args[0]))
            nd = int(to_number(self.ev._deref(args[1])))
            return round(val, nd)

        if fn == "ABS":
            return abs(to_number(self.ev._deref(args[0])))

        if fn == "MIN":
            nums = [float(v) for a in args for v in self.ev._range_values_flat(a) if isinstance(v, (int, float)) and not isinstance(v, bool)]
            return min(nums) if nums else 0.0

        if fn == "MAX":
            nums = [float(v) for a in args for v in self.ev._range_values_flat(a) if isinstance(v, (int, float)) and not isinstance(v, bool)]
            return max(nums) if nums else 0.0

        if fn == "AVERAGE":
            nums = [float(v) for a in args for v in self.ev._range_values_flat(a) if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if not nums:
                raise ExcelError("#DIV/0!")
            return sum(nums) / len(nums)

        if fn == "AND":
            vals = [bool(self.ev._deref(a)) for a in args]
            return all(vals)

        if fn == "OR":
            vals = [bool(self.ev._deref(a)) for a in args]
            return any(vals)

        raise ExcelError("#NAME?")

    def _equal_lookup(self, a, b) -> bool:
        if a is None or a == "":
            return b is None or b == ""
        if b is None or b == "":
            return False
        if isinstance(a, str) and isinstance(b, str):
            return a.strip().lower() == b.strip().lower()
        try:
            return abs(to_number(a) - to_number(b)) < 1e-9
        except Exception:
            return str(a).strip().lower() == str(b).strip().lower()

    def _match_criteria(self, val, crit) -> bool:
        if crit is None or crit == "":
            return val is None or val == ""
        if isinstance(crit, str):
            for op in ("<=", ">=", "<>", "<", ">", "="):
                if crit.startswith(op):
                    rhs = crit[len(op):]
                    try:
                        rhs_v = float(rhs)
                    except ValueError:
                        rhs_v = rhs
                    return self._compare(val, rhs_v, op)
            return self._equal_lookup(val, crit)
        return self._equal_lookup(val, crit)

import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple


EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
EN_MONTH_MAP = {m.lower(): i + 1 for i, m in enumerate(EN_MONTHS)}

SHIP_TZ_OPTIONS: List[str] = [
    "UTC-12:00", "UTC-11:00", "UTC-10:00", "UTC-09:30", "UTC-09:00",
    "UTC-08:00", "UTC-07:00", "UTC-06:00", "UTC-05:00", "UTC-04:00",
    "UTC-03:30", "UTC-03:00", "UTC-02:00", "UTC-01:00", "UTC+00:00",
    "UTC+01:00", "UTC+02:00", "UTC+03:00", "UTC+03:30", "UTC+04:00",
    "UTC+04:30", "UTC+05:00", "UTC+05:30", "UTC+05:45", "UTC+06:00",
    "UTC+06:30", "UTC+07:00", "UTC+08:00", "UTC+08:45", "UTC+09:00",
    "UTC+09:30", "UTC+10:00", "UTC+10:30", "UTC+11:00", "UTC+12:00",
    "UTC+13:00", "UTC+14:00",
]


def fmt_dd_mmm_yy(dt: datetime) -> str:
    return f"{dt.day:02d}/{EN_MONTHS[dt.month - 1]}/{dt.year % 100:02d}"


def get_system_tz_offset_str() -> str:
    """Detect current OS local timezone offset formatted as 'UTC+07:00' / 'UTC-03:00'."""
    local_now = datetime.now().astimezone()
    off = local_now.utcoffset() or timedelta(0)
    total_min = int(off.total_seconds() // 60)
    sign = "+" if total_min >= 0 else "-"
    abs_min = abs(total_min)
    return f"UTC{sign}{abs_min // 60:02d}:{abs_min % 60:02d}"


def parse_tz_offset_minutes(tz_str: str) -> int:
    """Parse 'UTC+07:00', '-03:00', '+3', 'UTC-3.5' into signed offset minutes."""
    s = (tz_str or "").strip().upper().replace("UTC", "").replace("GMT", "").strip()
    if not s:
        return 0
    m = re.match(r"^([+-])?(\d{1,2})(?::(\d{2}))?$", s)
    if not m:
        return 0
    sign = -1 if m.group(1) == "-" else 1
    hrs = int(m.group(2))
    mins = int(m.group(3) or 0)
    return sign * (hrs * 60 + mins)


def now_ship_lt_and_utc(tz_str: str) -> Tuple[datetime, datetime]:
    """Return (ship_lt_naive, utc_naive) using true UTC clock + configured Ship TZ offset."""
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    off_min = parse_tz_offset_minutes(tz_str)
    lt_now = utc_now + timedelta(minutes=off_min)
    return lt_now, utc_now


def parse_dd_mmm_yy(date_str: str) -> Optional[datetime]:
    s = (date_str or "").strip()
    m = re.match(r"^(\d{1,2})[/\-\s]([A-Za-z]{3})[/\-\s](\d{2,4})$", s)
    if not m:
        return None
    day = int(m.group(1))
    mon = EN_MONTH_MAP.get(m.group(2).lower())
    yr = int(m.group(3))
    if yr < 100:
        yr += 2000
    if not mon:
        return None
    try:
        return datetime(yr, mon, day)
    except ValueError:
        return None


def parse_hh_mm(time_str: str) -> Optional[Tuple[int, int]]:
    s = (time_str or "").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if not m:
        return None
    h, mn = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= mn <= 59:
        return h, mn
    return None


def convert_lt_to_utc(date_str: str, time_str: str, tz_str: str) -> Optional[Tuple[str, str]]:
    """Convert Ship LT (dd/MMM/yy, HH:MM) to UTC (dd/MMM/yy, HH:MM) handling date rollover."""
    dt = parse_dd_mmm_yy(date_str)
    tm = parse_hh_mm(time_str)
    if dt is None or tm is None:
        return None
    full_lt = dt.replace(hour=tm[0], minute=tm[1])
    off_min = parse_tz_offset_minutes(tz_str)
    full_utc = full_lt - timedelta(minutes=off_min)
    return fmt_dd_mmm_yy(full_utc), full_utc.strftime("%H:%M")


def convert_utc_to_lt(date_str: str, time_str: str, tz_str: str) -> Optional[Tuple[str, str]]:
    """Convert UTC (dd/MMM/yy, HH:MM) to Ship LT (dd/MMM/yy, HH:MM) handling date rollover."""
    dt = parse_dd_mmm_yy(date_str)
    tm = parse_hh_mm(time_str)
    if dt is None or tm is None:
        return None
    full_utc = dt.replace(hour=tm[0], minute=tm[1])
    off_min = parse_tz_offset_minutes(tz_str)
    full_lt = full_utc + timedelta(minutes=off_min)
    return fmt_dd_mmm_yy(full_lt), full_lt.strftime("%H:%M")


def _to_float(val: str) -> Optional[float]:
    s = (val or "").strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _fmt_num(val: float, dec: int = 3) -> str:
    if abs(val) < 1e-9:
        val = 0.0
    s = f"{val:,.{dec}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def auto_calculate_table(
    form_code: str,
    headers: List[str],
    grid: List[List[str]],
) -> Tuple[List[List[str]], str]:
    """
    Perform live maritime auto-calculations on known form data tables.
    Returns (updated_grid, status_message_or_empty).
    """
    out = [list(r) for r in grid]
    hint = ""
    hdr_low = [h.lower() for h in headers]

    # Form 3.02: Deadfreight -> Requested (Row 1) - Actual Loaded (Row 2) = Deadfreight (Row 3)
    if form_code == "3.02" and len(out) >= 4 and len(out[0]) >= 2:
        req = _to_float(out[1][1])
        act = _to_float(out[2][1])
        if req is not None and act is not None:
            diff = req - act
            out[3][1] = _fmt_num(diff, 3)
            hint = f"Auto-calculated Deadfreight shortage: {out[3][1]} MT"

    # Form 3.03 & 3.04: Draft Survey Discrepancy (Cargo | B/L Shore | Ship | Diff MT | Diff %)
    elif form_code in ("3.03", "3.04") and len(hdr_low) == 5 and "b/l" in hdr_low[1]:
        for ri in range(len(out)):
            bl = _to_float(out[ri][1])
            ship = _to_float(out[ri][2])
            if bl is not None and ship is not None and bl != 0:
                diff = ship - bl
                pct = (diff / bl) * 100.0
                sign = "+" if diff > 0 else ""
                out[ri][3] = f"{sign}{_fmt_num(diff, 3)}"
                out[ri][4] = f"{sign}{pct:.2f}%"
                if abs(pct) > 0.5:
                    hint = f"Alert: Draft survey discrepancy ({out[ri][4]}) exceeds 0.5% P&I tolerance — consult Owners / P&I Club before releasing B/Ls."
                else:
                    hint = f"Auto-calculated Draft Survey discrepancy: {out[ri][3]} MT ({out[ri][4]})"

    # Form 3.05: Multi-Port Draft Survey (Port | B/L Shore | Ship Survey | Diff | Prior LOP)
    elif form_code == "3.05" and len(out) >= 3 and len(out[0]) >= 4:
        tot_bl = 0.0
        tot_ship = 0.0
        any_bl = False
        any_ship = False
        for ri in range(len(out) - 1):
            bl = _to_float(out[ri][1])
            ship = _to_float(out[ri][2])
            if bl is not None:
                tot_bl += bl
                any_bl = True
            if ship is not None:
                tot_ship += ship
                any_ship = True
            if bl is not None and ship is not None:
                diff = ship - bl
                sign = "+" if diff > 0 else ""
                out[ri][3] = f"{sign}{_fmt_num(diff, 3)}"
        if any_bl or any_ship:
            last = len(out) - 1
            if any_bl:
                out[last][1] = _fmt_num(tot_bl, 3)
            if any_ship:
                out[last][2] = _fmt_num(tot_ship, 3)
            if any_bl and any_ship:
                tdiff = tot_ship - tot_bl
                sign = "+" if tdiff > 0 else ""
                out[last][3] = f"{sign}{_fmt_num(tdiff, 3)}"
                pct = (tdiff / tot_bl * 100.0) if tot_bl else 0.0
                hint = f"Auto-calculated Multi-Port Cumulative Diff: {out[last][3]} MT ({sign}{pct:.2f}%)"

    # Form 2.02: Moisture Instrument Discrepancy (Hold | Shipper % | Vessel % | Diff %)
    elif form_code == "2.02" and len(hdr_low) == 4 and "difference" in hdr_low[3]:
        for ri in range(len(out)):
            s_val = _to_float(out[ri][1])
            v_val = _to_float(out[ri][2])
            if s_val is not None and v_val is not None:
                diff = v_val - s_val
                sign = "+" if diff > 0 else ""
                out[ri][3] = f"{sign}{diff:.2f}%"
                hint = "Auto-calculated moisture meter difference."

    # Form 2.08: Slow Cargo Operations (Date | From LT | To LT | Duration | Reason)
    elif form_code == "2.08" and len(hdr_low) >= 4 and "from" in hdr_low[1] and "to" in hdr_low[2]:
        for ri in range(len(out)):
            t1 = parse_hh_mm(out[ri][1])
            t2 = parse_hh_mm(out[ri][2])
            if t1 and t2:
                m1 = t1[0] * 60 + t1[1]
                m2 = t2[0] * 60 + t2[1]
                dur = m2 - m1
                if dur < 0:
                    dur += 24 * 60
                out[ri][3] = f"{dur // 60}h {dur % 60:02d}m"
                hint = f"Auto-calculated stoppage duration ({out[ri][3]})."

    # Form 5.04: Cappuccino Effect (Supplier BDN MT | Ship Settled MT | Shortage MT / %)
    elif form_code == "5.04" and len(out) >= 1 and len(out[0]) >= 3:
        bdn = _to_float(out[0][0])
        ship = _to_float(out[0][1])
        if bdn is not None and ship is not None and bdn != 0:
            short = bdn - ship
            pct = (short / bdn) * 100.0
            out[0][2] = f"{_fmt_num(short, 3)} MT ({pct:.2f}%)"
            hint = f"Auto-calculated bunker shortage: {out[0][2]}"

    # Form 5.05: Bunkers Shortage (3 rows: BDN, Ship, Difference)
    elif form_code == "5.05" and len(out) >= 3 and len(out[0]) >= 4:
        bdn = _to_float(out[0][1])
        ship = _to_float(out[1][1])
        if bdn is not None and ship is not None and bdn != 0:
            short = bdn - ship
            pct = (short / bdn) * 100.0
            out[2][1] = _fmt_num(short, 3)
            out[2][3] = f"{pct:.2f}%"
            hint = f"Auto-calculated bunker shortage: {out[2][1]} MT ({pct:.2f}%)"

    # Form 4.07: Off-Hire Fuel & Fresh Water Table (5 rows x 4 cols)
    elif form_code == "4.07" and len(out) >= 5 and len(out[0]) == 4 and "vlsfo" in hdr_low[1]:
        for ci in (1, 2, 3):
            rob_a = _to_float(out[0][ci])
            rob_b = _to_float(out[1][ci])
            if rob_a is not None and rob_b is not None:
                gross = rob_a - rob_b
                out[2][ci] = _fmt_num(gross, 3)
                norm = _to_float(out[3][ci])
                if norm is not None:
                    net = gross - norm
                    out[4][ci] = _fmt_num(net, 3)
                hint = "Auto-calculated Off-Hire fuel & fresh water consumptions."

    return out, hint

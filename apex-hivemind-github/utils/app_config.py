# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""Shared system-wide constants (used by app.py and the report generator)."""
from datetime import datetime

APP_NAME = "Apex HiveMind"
# Single source of truth for the capital goal. The user revises it from time
# to time (was 272,000, now 260,000) - every page, PDF and pace number reads
# THIS constant, so changing it here updates the whole system. Never hardcode
# the figure elsewhere.
TARGET_CAPITAL = 100000          # HK$
BASE_PORTFOLIO_VALUE = 100000    # HK$
PROGRESS_PERCENT = round(BASE_PORTFOLIO_VALUE / TARGET_CAPITAL * 100, 1)
TARGET_DATE = datetime(2026, 12, 10)

STOP_LOSS_PCT = 0.07   # house rule, matches the Math Engine
TARGET_PCT = 0.20

def days_to_target():
    return max((TARGET_DATE - datetime.now()).days, 0)

# --- Board lots (HKEX minimum tradable bundles) --------------------------------
# Only the lots confirmed from your own data are listed; anything else falls
# back to HKEX's most common default of 100. Check/extend this table against
# HKEX's official lot-size list before sizing real orders.
BOARD_LOTS = {"00700.HK": 100, "00981.HK": 500}
DEFAULT_BOARD_LOT = 100

def board_lot(ticker):
    return BOARD_LOTS.get(ticker, DEFAULT_BOARD_LOT)

# --- Known index review calendar (feeds the analog-target timing boost) --------
# From your research notes: HSI review results announced 2026-11-20,
# implemented 2026-12-07. Edit freely as new review dates are published.
KNOWN_INDEX_EVENTS = [
    {"name": "Hang Seng Index Q4 review",
     "announce": "2026-11-20", "effective": "2026-12-07"},
]

# --- HKEX market mechanics (exchange reference) ---------------------------------
HKEX_SESSIONS = [  # (label, start, end), Hong Kong time, Monday-Friday
    ("Pre-opening", "09:00", "09:30"),
    ("Morning", "09:30", "12:00"),
    ("Lunch break", "12:00", "13:00"),
    ("Afternoon", "13:00", "16:00"),
    ("Closing auction", "16:00", "16:10"),
]
T_PLUS_SETTLEMENT = 2  # HKEX trades settle T+2

def hkex_session_now(now=None):
    """(session label, state) for right now, from the server clock.
    state is 'open', 'break' or 'closed'. Weekends are always closed."""
    now = now or datetime.now()
    if now.weekday() >= 5:
        return "Weekend", "closed"
    hm = now.hour * 60 + now.minute
    for label, s, e in HKEX_SESSIONS:
        sh = int(s[:2]) * 60 + int(s[3:])
        eh = int(e[:2]) * 60 + int(e[3:])
        if sh <= hm < eh:
            return label, ("break" if "Lunch" in label else "open")
    return "Closed (overnight)", "closed"

# --- Desk reference: rates & peg (as of 2026-12-01 - verify before trading) -----
DESK_REFERENCE_AS_OF = "2026-12-01"
DESK_REFERENCE = [
    ("USD/HKD peg band", "7.75 - 7.85"),
    ("HKMA Base Rate", "~4.25%"),
    ("1-month HIBOR", "~3.13%"),
    ("HKEX settlement", "T+2"),
]

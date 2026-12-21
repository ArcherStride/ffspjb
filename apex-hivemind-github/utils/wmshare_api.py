# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
import os
from dotenv import load_dotenv

load_dotenv()

# wmshare is the primary quote source, but the app must still boot (and the
# scanner fall back to yfinance) if the package or credentials are missing.
try:
    from wmshare import Client
    WMSHARE_AVAILABLE = True
except ImportError:
    Client = None
    WMSHARE_AVAILABLE = False

CLIENT_ID = os.getenv("WMSHARE_CLIENT_ID")
CLIENT_SECRET = os.getenv("WMSHARE_CLIENT_SECRET")

if os.getenv("STREAMLIT_RUNTIME") != "1":
    # Non-Streamlit contexts (night scan CLI / cron) don't have st.cache_*.
    # Provide identity decorators that work both bare (@cache_data) and
    # parameterized (@cache_data(ttl=60)).
    def cache_resource(fn=None, **kwargs):
        return fn if fn is not None else (lambda f: f)
    cache_data = cache_resource
else:
    import streamlit as st
    def cache_resource(fn=None, **kwargs):
        return st.cache_resource(fn) if fn is not None else st.cache_resource
    def cache_data(fn=None, **kwargs):
        return st.cache_data(**kwargs)(fn) if fn is not None else st.cache_data(ttl=60)


def wmshare_ready():
    return WMSHARE_AVAILABLE and CLIENT_ID and CLIENT_SECRET


@cache_resource
def get_wmshare_client():
    return Client(client_id=CLIENT_ID, client_secret=CLIENT_SECRET, market="hk")


def _yahoo_symbol(ticker):
    """'00700.HK' -> '0700.HK' (Yahoo's 4-digit HKEX convention)."""
    code = ticker.replace(".HK", "").lstrip("0") or "0"
    return f"{int(code):04d}.HK"


@cache_data
def fetch_live_price(ticker):
    """Latest price for e.g. '00700.HK'. Returns None when unavailable."""
    if wmshare_ready():
        try:
            cli = get_wmshare_client()
            data = cli.kline.snapshot(ticker.replace(".HK", ""))
            if isinstance(data, dict):
                price = data.get('close', data.get('price', data.get('last_price')))
                if price: return float(price)
        except Exception:
            pass
    # Fallback: yfinance (optional dependency)
    try:
        import yfinance as yf
        hist = yf.Ticker(_yahoo_symbol(ticker)).history(period="5d")
        if hist is not None and not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception:
        pass
    return None


@cache_data
def fetch_history(ticker, period="1mo"):
    """Recent OHLCV history used by the Math Engine.

    Returns a list of dicts: [{date, open, high, low, close, volume}, ...]
    (oldest first) or [] when no source is available.
    """
    if wmshare_ready():
        try:
            cli = get_wmshare_client()
            data = cli.kline.history(ticker.replace(".HK", ""), period=period)
            if isinstance(data, dict) and isinstance(data.get("klines"), list):
                rows = []
                for k in data["klines"]:
                    rows.append({
                        "date": k.get("time") or k.get("date"),
                        "open": float(k.get("open", 0) or 0),
                        "high": float(k.get("high", 0) or 0),
                        "low": float(k.get("low", 0) or 0),
                        "close": float(k.get("close", 0) or 0),
                        "volume": float(k.get("volume", 0) or 0),
                    })
                if rows:
                    return rows
        except Exception:
            pass
    try:
        import yfinance as yf
        hist = yf.Ticker(_yahoo_symbol(ticker)).history(period=period)
        if hist is not None and not hist.empty:
            rows = []
            for idx, r in hist.iterrows():
                rows.append({
                    "date": str(idx.date()),
                    "open": float(r["Open"]), "high": float(r["High"]),
                    "low": float(r["Low"]), "close": float(r["Close"]),
                    "volume": float(r["Volume"]),
                })
            return rows
    except Exception:
        pass
    return []

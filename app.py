import streamlit as st
import pandas as pd
import requests
import ta
import pytz
import concurrent.futures
from datetime import datetime

st.set_page_config(page_title="Master Screener", layout="wide")

# ================= SESSION =================
if "rsi_results" not in st.session_state:
    st.session_state.rsi_results = []

if "breakout_results" not in st.session_state:
    st.session_state.breakout_results = []

if "matches" not in st.session_state:
    st.session_state.matches = []

# ================= TIMEZONE =================
IST = pytz.timezone("Asia/Kolkata")
UTC = pytz.utc

# ================= COMMON =================
def get_top_symbols(limit):
    exchange = requests.get("https://api.binance.com/api/v3/exchangeInfo").json()
    valid = {s["symbol"] for s in exchange["symbols"]
             if s["status"] == "TRADING" and s["quoteAsset"] == "USDT"}

    ticker = requests.get("https://api.binance.com/api/v3/ticker/24hr").json()
    filtered = [x for x in ticker if x["symbol"] in valid]

    sorted_pairs = sorted(filtered, key=lambda x: float(x["quoteVolume"]), reverse=True)
    return [x["symbol"] for x in sorted_pairs[:limit]]

# ================= LAYOUT =================
col1, col2, col3 = st.columns(3)

# =========================================================
# ================= RSI DIVERGENCE =================
# =========================================================
with col1:
    st.header("🔥 RSI Divergence")

    rsi_date = st.date_input("Date", key="rsi_date")
    rsi_tf = st.selectbox("TF", ["15m","30m","1h","2h","4h","1d"], key="rsi_tf")
    rsi_limit = st.selectbox("Coins", [50,100,200,400], key="rsi_limit")

    def get_klines(symbol):
        url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={rsi_tf}&limit=200"
        data = requests.get(url).json()

        if isinstance(data, dict):
            return None

        df = pd.DataFrame(data, columns=["time","o","h","l","c","v","ct","q","n","tb","tq","ig"])
        df["c"] = df["c"].astype(float)
        df["h"] = df["h"].astype(float)
        df["l"] = df["l"].astype(float)

        df["time"] = pd.to_datetime(df["time"], unit='ms')
        df["time"] = df["time"].dt.tz_localize('UTC').dt.tz_convert(IST)

        return df

    def find_pivots(df, left=3, right=2):
        ph, pl = [], []
        for i in range(left, len(df)-right):
            if df["h"][i] == max(df["h"][i-left:i+right+1]):
                ph.append(i)
            if df["l"][i] == min(df["l"][i-left:i+right+1]):
                pl.append(i)
        return ph, pl

    def check_divergence(df):
        df["rsi"] = ta.momentum.RSIIndicator(df["c"], window=14).rsi()
        ph, pl = find_pivots(df)

        times = []

        for i in range(1, len(pl)):
            if df["l"][pl[i]] < df["l"][pl[i-1]] and df["rsi"][pl[i]] > df["rsi"][pl[i-1]]:
                times.append(df["time"][pl[i]])

        for i in range(1, len(ph)):
            if df["h"][ph[i]] > df["h"][ph[i-1]] and df["rsi"][ph[i]] < df["rsi"][ph[i-1]]:
                times.append(df["time"][ph[i]])

        return times

    def scan_rsi(symbol):
        try:
            df = get_klines(symbol)
            if df is None:
                return None

            divs = check_divergence(df)

            for t in divs:
                if t.date() == rsi_date:
                    return symbol
        except:
            return None
        return None

    if st.button("Run RSI"):
        coins = get_top_symbols(rsi_limit)

        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
            res = list(executor.map(scan_rsi, coins))

        st.session_state.rsi_results = list(set([r for r in res if r]))

    if st.session_state.rsi_results:
        df_rsi = pd.DataFrame(st.session_state.rsi_results, columns=["RSI Coins"])
        st.success(f"Found: {len(df_rsi)}")
        st.dataframe(df_rsi)

        st.download_button(
            "Download RSI CSV",
            df_rsi.to_csv(index=False),
            "rsi_results.csv"
        )

# =========================================================
# ================= BREAKOUT =================
# =========================================================
with col3:
    st.header("📊 Breakout")

    tf = st.selectbox("TF", ["15m","30m","1h","2h","4h","1d"], key="bo_tf")
    limit = st.selectbox("Coins", [50,100,200,400], key="bo_limit")
    pattern = st.selectbox("Pattern", ["Inside Bar","Engulfing","Both"], key="bo_pattern")

    bo_date = st.date_input("Date", key="bo_date")
    bo_time = st.time_input("Time", key="bo_time")

    def get_ts():
        dt = IST.localize(datetime.combine(bo_date, bo_time))
        return int(dt.astimezone(UTC).timestamp()*1000)

    def get_klines_b(symbol):
        url = "https://api.binance.com/api/v3/klines"
        params = {"symbol":symbol,"interval":tf,"limit":120}
        df = pd.DataFrame(requests.get(url, params=params).json(),
                          columns=["time","o","h","l","c","v","ct","q","n","tb","tq","ig"])

        df["time"] = pd.to_datetime(df["time"], unit="ms")
        df["ct"] = pd.to_datetime(df["ct"], unit="ms")

        df["o"]=df["o"].astype(float)
        df["h"]=df["h"].astype(float)
        df["l"]=df["l"].astype(float)
        df["c"]=df["c"].astype(float)

        return df

    def last3(df, ts):
        df = df[df["ct"] < pd.to_datetime(ts, unit="ms")]
        if len(df) < 3:
            return None
        return df.iloc[-3], df.iloc[-2], df.iloc[-1]

    def inside(c1,c2,c3):
        return c2["h"]<c1["h"] and c2["l"]>c1["l"] and (c3["c"]>c1["h"] or c3["c"]<c1["l"])

    def engulf(c1,c2,c3):
        return (c2["o"]<c1["c"] and c2["c"]>c1["o"]) or (c2["o"]>c1["c"] and c2["c"]<c1["o"])

    def scan_bo(sym):
        try:
            df = get_klines_b(sym)
            c = last3(df, get_ts())
            if not c:
                return None

            c1,c2,c3 = c

            if pattern in ["Inside Bar","Both"] and inside(c1,c2,c3):
                return sym

            if pattern in ["Engulfing","Both"] and engulf(c1,c2,c3):
                return sym
        except:
            return None
        return None

    if st.button("Run Breakout"):
        symbols = get_top_symbols(limit)

        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
            res = list(ex.map(scan_bo, symbols))

        st.session_state.breakout_results = list(set([r for r in res if r]))

    if st.session_state.breakout_results:
        df_bo = pd.DataFrame(st.session_state.breakout_results, columns=["Breakout Coins"])
        st.success(f"Found: {len(df_bo)}")
        st.dataframe(df_bo)

        st.download_button(
            "Download Breakout CSV",
            df_bo.to_csv(index=False),
            "breakout_results.csv"
        )

# =========================================================
# ================= MATCH =================
# =========================================================
with col2:
    st.header("🎯 Matching Coins")

    if st.button("Find Matches"):
        rsi_set = set(st.session_state.rsi_results)
        bo_set = set(st.session_state.breakout_results)

        st.session_state.matches = list(rsi_set & bo_set)

    if st.session_state.matches:
        df_match = pd.DataFrame(st.session_state.matches, columns=["Matching Coins"])
        st.success(f"Matches: {len(df_match)}")
        st.dataframe(df_match)

        st.download_button(
            "Download Matches CSV",
            df_match.to_csv(index=False),
            "matches.csv"
        )
    else:
        st.info("Run both scanners & click Find Matches")
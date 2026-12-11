import csv
import json
import math
import os
from datetime import datetime, date
from zoneinfo import ZoneInfo
import yfinance as yf

ET = ZoneInfo("America/New_York")
STATE_FILE = "arena_state.json"
STARTING_EQUITY = 40_000.0
MARGIN_FLOOR = 2_000.0
COMMISSION_PER_CONTRACT = 0.65


def build_initial_traders():
    traders = []
    idx = 1

    def add_group(tier, strat, dte_min, dte_max, otms, wings, risks, tps, sls, hours, mins):
        nonlocal idx
        for i in range(5):
            traders.append({
                "tid": f"T{idx:03d}",
                "tier": tier,
                "strategy": strat,
                "dte_min": dte_min,
                "dte_max": dte_max,
                "otm_pct": otms[i],
                "wing_width": wings[i],
                "risk_pct": risks[i],
                "tp_pct": tps[i],
                "sl_mult": sls[i],
                "entry_hour": hours[i],
                "entry_min": mins[i],
                "cash": STARTING_EQUITY,
                "peak_equity": STARTING_EQUITY,
                "max_dd": 0.0,
                "eliminated": False,
                "position": None,
                "trade_pnls": [],
                "daily_equity": [],
                "last_trade_date": None,
                "last_eod_date": None,
            })
            idx += 1

    # Tier 1: Capital Preservation (#001 - #020)
    add_group(1, "CSP",            28, 45, [0.05, 0.04, 0.03, 0.025, 0.04], [0]*5,       [0.15, 0.20, 0.25, 0.25, 0.20], [0.50, 0.50, 0.60, 0.50, 0.75], [2.0]*5, [10]*5, [0]*5)
    add_group(1, "PUT_CREDIT_LOW", 28, 45, [0.05, 0.04, 0.035, 0.03, 0.045],[5,5,10,5,10],[0.02, 0.025, 0.03, 0.02, 0.03], [0.50, 0.50, 0.60, 0.50, 0.65], [1.5, 2.0, 2.0, 1.5, 2.0], [10]*5, [15]*5)
    add_group(1, "CALL_CREDIT_LOW",28, 45, [0.05, 0.04, 0.035, 0.03, 0.045],[5,5,10,5,10],[0.02, 0.025, 0.03, 0.02, 0.03], [0.50, 0.50, 0.60, 0.50, 0.65], [1.5, 2.0, 2.0, 1.5, 2.0], [10]*5, [15]*5)
    add_group(1, "WIDE_IC_SAFE",   30, 45, [0.06, 0.05, 0.045, 0.04, 0.055],[5,5,10,5,10],[0.02, 0.025, 0.03, 0.02, 0.025],[0.45, 0.50, 0.50, 0.40, 0.60], [1.5, 1.5, 2.0, 1.5, 2.0], [10]*5, [30]*5)

    # Tier 2: Defined-Risk Income (#021 - #040)
    add_group(2, "IRON_CONDOR",    25, 42, [0.035, 0.03, 0.025, 0.02, 0.03],[5,5,5,10,10],[0.03, 0.035, 0.04, 0.03, 0.04], [0.50, 0.50, 0.60, 0.45, 0.55], [1.5, 2.0, 2.0, 1.5, 2.5], [10]*5, [0]*5)
    add_group(2, "TREND_CREDIT",   18, 35, [0.03, 0.025, 0.02, 0.015, 0.025],[5,5,5,5,10], [0.03, 0.035, 0.04, 0.03, 0.04], [0.50, 0.50, 0.60, 0.50, 0.70], [1.5, 2.0, 2.0, 1.5, 2.0], [10]*5, [30]*5)
    add_group(2, "IRON_FLY",       20, 35, [0.00]*5,                        [5,10,10,15,15],[0.03, 0.03, 0.04, 0.03, 0.04],[0.20, 0.25, 0.30, 0.25, 0.35], [1.0, 1.2, 1.5, 1.0, 1.5], [10]*5, [15]*5)
    add_group(2, "BIWEEKLY_IC",    10, 18, [0.025, 0.02, 0.018, 0.015, 0.022],[5]*5,      [0.03, 0.035, 0.04, 0.03, 0.04], [0.50, 0.50, 0.60, 0.40, 0.50], [1.5, 2.0, 2.0, 1.5, 2.0], [10]*5, [0]*5)

    # Tier 3: Directional & Volatility Swing (#041 - #060)
    add_group(3, "TREND_DEBIT",    21, 35, [0.00, 0.005, 0.01, -0.005, 0.0],[5,5,5,5,10], [0.03, 0.04, 0.05, 0.035, 0.045],[0.50, 0.60, 0.75, 0.50, 0.80], [0.40, 0.50, 0.50, 0.35, 0.50], [10]*5, [0]*5)
    add_group(3, "LONG_TREND_OPT", 25, 42, [0.00, 0.01, 0.02, -0.01, 0.005],[0]*5,        [0.03, 0.04, 0.045, 0.035, 0.05],[0.50, 0.75, 1.00, 0.60, 0.80], [0.35, 0.40, 0.50, 0.35, 0.45], [10]*5, [15]*5)
    add_group(3, "MEAN_REV_PUT",   14, 28, [0.02, 0.015, 0.01, 0.025, 0.015],[5]*5,       [0.035, 0.04, 0.05, 0.03, 0.04], [0.50, 0.50, 0.60, 0.50, 0.65], [1.5, 2.0, 2.0, 1.5, 2.0], [14]*5, [30]*5)
    add_group(3, "LONG_STRADDLE",  14, 25, [0.00]*5,                        [0]*5,        [0.03, 0.04, 0.05, 0.035, 0.045],[0.25, 0.35, 0.50, 0.30, 0.40], [0.25, 0.30, 0.35, 0.25, 0.35], [10]*5, [30]*5)

    # Tier 4: Structured Day Trading 0DTE-1DTE (#061 - #080)
    add_group(4, "0DTE_IC",         0,  1, [0.008, 0.010, 0.012, 0.007, 0.009],[3,3,5,3,5],[0.02, 0.025, 0.03, 0.02, 0.03],[0.50, 0.60, 0.70, 0.50, 0.65], [1.0, 1.5, 2.0, 1.0, 1.5], [9,10,10,10,11], [45,0,15,30,0])
    add_group(4, "0DTE_ORB_DEBIT",  0,  1, [0.00, 0.002, 0.003, 0.00, 0.002],  [2,3,3,4,5],[0.02, 0.025, 0.03, 0.02, 0.03],[0.50, 0.75, 1.00, 0.60, 0.80], [0.40, 0.50, 0.50, 0.35, 0.50], [10,10,10,10,10],[0,0,15,15,30])
    add_group(4, "0DTE_PUT_CREDIT", 0,  1, [0.006, 0.008, 0.010, 0.005, 0.007],[3,3,5,3,5],[0.02, 0.025, 0.03, 0.02, 0.03],[0.50, 0.60, 0.75, 0.50, 0.70], [1.0, 1.5, 2.0, 1.0, 1.5], [9,10,10,10,11], [45,0,15,30,0])
    add_group(4, "POWER_HOUR_FLY",  0,  1, [0.00]*5,                           [3,4,5,3,5],[0.02, 0.025, 0.03, 0.02, 0.03],[0.20, 0.25, 0.30, 0.25, 0.35], [0.8, 1.0, 1.2, 0.8, 1.0], [13,13,14,14,14],[30,45,0,15,30])

    # Tier 5: High Risk & Convexity (#081 - #100)
    add_group(5, "NAKED_STRANGLE", 25, 42, [0.04, 0.035, 0.03, 0.025, 0.02],   [0]*5,     [0.08, 0.10, 0.12, 0.10, 0.15], [0.50, 0.50, 0.60, 0.50, 0.70], [2.0, 2.5, 3.0, 2.0, 3.0], [10]*5, [0]*5)
    add_group(5, "0DTE_LOTTO_LONG", 0,  1, [0.005, 0.008, 0.010, 0.004, 0.007],[0]*5,     [0.04, 0.05, 0.06, 0.05, 0.08], [1.00, 1.50, 2.00, 1.00, 2.50], [0.50, 0.50, 0.60, 0.45, 0.60], [10,10,10,11,13],[0,15,30,0,30])
    add_group(5, "AGGR_0DTE_IC",    0,  1, [0.004, 0.005, 0.006, 0.003, 0.005],[5]*5,     [0.06, 0.08, 0.10, 0.08, 0.12], [0.60, 0.70, 0.80, 0.65, 0.75], [1.5, 2.0, 2.5, 2.0, 3.0], [9,10,10,10,11], [45,0,15,30,0])
    add_group(5, "AGGR_TREND_LONG", 7, 14, [0.005, 0.01, 0.015, 0.00, 0.01],   [0]*5,     [0.06, 0.08, 0.10, 0.07, 0.12], [0.75, 1.00, 1.50, 0.80, 2.00], [0.40, 0.50, 0.50, 0.45, 0.60], [10]*5, [0]*5)

    return traders


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f), False
    return {"started": datetime.now(ET).strftime("%Y-%m-%d"), "traders": build_initial_traders()}, True


def get_chain(ticker, exp, cache):
    if exp not in cache:
        try:
            oc = ticker.option_chain(exp)
            cache[exp] = (oc.calls, oc.puts)
        except Exception:
            cache[exp] = (None, None)
    return cache[exp]


def pick_exp(expirations, dte_min, dte_max, today):
    target = (dte_min + dte_max) / 2.0
    cands = []
    for e in expirations:
        d = (date.fromisoformat(e) - today).days
        if dte_min <= d <= dte_max:
            cands.append((abs(d - target), e))
    return min(cands)[1] if cands else None


def pick_contract(df, target_strike):
    if df is None or df.empty:
        return None
    valid = df[(df["bid"] > 0.02) & (df["ask"] > 0.02) & (df["ask"] >= df["bid"])]
    if valid.empty:
        return None
    row = valid.iloc[(valid["strike"] - target_strike).abs().argsort()[:1]].iloc[0]
    return {
        "symbol": str(row["contractSymbol"]),
        "strike": float(row["strike"]),
        "bid": float(row["bid"]),
        "ask": float(row["ask"]),
    }


def quote_leg(leg, ticker, cache, spot, today):
    if date.fromisoformat(leg["expiry"]) < today:
        px = max(0.0, spot - leg["strike"]) if leg["right"] == "C" else max(0.0, leg["strike"] - spot)
        return px, px
    calls, puts = get_chain(ticker, leg["expiry"], cache)
    df = calls if leg["right"] == "C" else puts
    if df is not None and not df.empty:
        m = df[df["contractSymbol"] == leg["symbol"]]
        if not m.empty:
            r = m.iloc[0]
            bid, ask, last = float(r["bid"]), float(r["ask"]), float(r["lastPrice"])
            if bid > 0 and ask > 0:
                return bid, ask
            if last > 0:
                return last, last
    px = max(0.0, spot - leg["strike"]) if leg["right"] == "C" else max(0.0, leg["strike"] - spot)
    return px, px


def mark_equity(t, ticker, cache, spot, today):
    if not t["position"]:
        return t["cash"]
    pos = t["position"]
    val = 0.0
    for leg in pos["legs"]:
        bid, ask = quote_leg(leg, ticker, cache, spot, today)
        mid = (bid + ask) / 2.0
        val += leg["qty"] * mid * 100.0 * pos["contracts"]
    return t["cash"] + val


def manage_position(t, ticker, cache, spot, today, is_eod):
    pos = t["position"]
    exit_val = 0.0
    for leg in pos["legs"]:
        bid, ask = quote_leg(leg, ticker, cache, spot, today)
        px = bid if leg["qty"] > 0 else ask
        exit_val += leg["qty"] * px * 100.0 * pos["contracts"]

    unrealized = exit_val - pos["entry_cost"]
    base = abs(pos["entry_cost"]) if abs(pos["entry_cost"]) > 10.0 else pos["max_risk"]

    exp_date = date.fromisoformat(pos["expiry"])
    is_expiring = (today > exp_date) or (today == exp_date and is_eod)
    hit_tp = unrealized >= (base * t["tp_pct"])
    hit_sl = unrealized <= -(base * t["sl_mult"])

    if is_expiring or hit_tp or hit_sl:
        comm = pos["contracts"] * len(pos["legs"]) * COMMISSION_PER_CONTRACT
        t["cash"] += (exit_val - comm)
        t["trade_pnls"].append(round(unrealized - comm, 2))
        t["position"] = None


def try_open(t, ticker, expirations, cache, spot, today, today_str, bullish, orb_bull, orb_bear):
    exp = pick_exp(expirations, t["dte_min"], t["dte_max"], today)
    if not exp:
        return
    calls, puts = get_chain(ticker, exp, cache)
    s = t["strategy"]
    legs_spec = []

    if s == "CSP":
        p = pick_contract(puts, spot * (1 - t["otm_pct"]))
        if p: legs_spec = [(p, "P", -1)]
    elif s in ("PUT_CREDIT_LOW", "0DTE_PUT_CREDIT", "MEAN_REV_PUT") or (s == "TREND_CREDIT" and bullish):
        sp = pick_contract(puts, spot * (1 - t["otm_pct"]))
        if sp:
            lp = pick_contract(puts, sp["strike"] - t["wing_width"])
            if lp and lp["strike"] < sp["strike"]: legs_spec = [(sp, "P", -1), (lp, "P", 1)]
    elif s == "CALL_CREDIT_LOW" or (s == "TREND_CREDIT" and not bullish):
        sc = pick_contract(calls, spot * (1 + t["otm_pct"]))
        if sc:
            lc = pick_contract(calls, sc["strike"] + t["wing_width"])
            if lc and lc["strike"] > sc["strike"]: legs_spec = [(sc, "C", -1), (lc, "C", 1)]
    elif s in ("WIDE_IC_SAFE", "IRON_CONDOR", "BIWEEKLY_IC", "0DTE_IC", "AGGR_0DTE_IC", "IRON_FLY", "POWER_HOUR_FLY"):
        sp = pick_contract(puts, spot * (1 - t["otm_pct"]))
        sc = pick_contract(calls, spot * (1 + t["otm_pct"]))
        if sp and sc:
            lp = pick_contract(puts, sp["strike"] - t["wing_width"])
            lc = pick_contract(calls, sc["strike"] + t["wing_width"])
            if lp and lc and lp["strike"] < sp["strike"] and lc["strike"] > sc["strike"]:
                legs_spec = [(sp, "P", -1), (lp, "P", 1), (sc, "C", -1), (lc, "C", 1)]
    elif s in ("TREND_DEBIT", "0DTE_ORB_DEBIT"):
        if s == "0DTE_ORB_DEBIT" and not (orb_bull or orb_bear):
            return
        go_call = orb_bull if s == "0DTE_ORB_DEBIT" else bullish
        df, r = (calls, "C") if go_call else (puts, "P")
        l_leg = pick_contract(df, spot * (1 + t["otm_pct"] if go_call else 1 - t["otm_pct"]))
        if l_leg:
            s_leg = pick_contract(df, l_leg["strike"] + (t["wing_width"] if go_call else -t["wing_width"]))
            if s_leg and s_leg["strike"] != l_leg["strike"]:
                legs_spec = [(l_leg, r, 1), (s_leg, r, -1)]
    elif s in ("LONG_TREND_OPT", "AGGR_TREND_LONG", "0DTE_LOTTO_LONG"):
        df, r = (calls, "C") if bullish else (puts, "P")
        c = pick_contract(df, spot * (1 + t["otm_pct"] if bullish else 1 - t["otm_pct"]))
        if c: legs_spec = [(c, r, 1)]
    elif s == "LONG_STRADDLE":
        c, p = pick_contract(calls, spot), pick_contract(puts, spot)
        if c and p: legs_spec = [(c, "C", 1), (p, "P", 1)]
    elif s == "NAKED_STRANGLE":
        p = pick_contract(puts, spot * (1 - t["otm_pct"]))
        c = pick_contract(calls, spot * (1 + t["otm_pct"]))
        if p and c: legs_spec = [(p, "P", -1), (c, "C", -1)]

    if not legs_spec:
        return

    net_cost_per_c = 0.0
    built_legs = []
    for c, right, qty in legs_spec:
        fill = c["ask"] if qty > 0 else c["bid"]
        net_cost_per_c += qty * fill * 100.0
        built_legs.append({
            "symbol": c["symbol"], "right": right, "strike": c["strike"],
            "expiry": exp, "qty": qty, "entry_price": fill
        })

    if t["wing_width"] > 0:
        risk_per_c = max(100.0, t["wing_width"] * 100.0 - max(0.0, -net_cost_per_c)) if net_cost_per_c < 0 else max(50.0, net_cost_per_c)
    elif net_cost_per_c > 0:
        risk_per_c = net_cost_per_c
    else:
        risk_per_c = spot * 20.0

    n_contracts = max(1, min(10, int((t["cash"] * t["risk_pct"]) // risk_per_c)))
    comm = n_contracts * len(built_legs) * COMMISSION_PER_CONTRACT
    total_cost = net_cost_per_c * n_contracts
    if total_cost + comm > t["cash"] - MARGIN_FLOOR:
        return

    t["cash"] -= (total_cost + comm)
    t["position"] = {
        "legs": built_legs, "contracts": n_contracts,
        "entry_cost": round(total_cost, 2), "max_risk": round(risk_per_c * n_contracts, 2),
        "expiry": exp, "open_date": today_str
    }
    t["last_trade_date"] = today_str


def write_leaderboard(state, ticker, cache, spot, today, now_str):
    rows = []
    for t in state["traders"]:
        eq = mark_equity(t, ticker, cache, spot, today) if ticker else t["cash"]
        ret = (eq - STARTING_EQUITY) / STARTING_EQUITY * 100.0
        pnls = t["trade_pnls"]
        wins = [p for p in pnls if p > 0]
        losses = [abs(p) for p in pnls if p < 0]
        pf = (sum(wins) / sum(losses)) if losses else (9.99 if wins else 0.0)
        wr = (len(wins) / len(pnls) * 100.0) if pnls else 0.0

        eqs = t["daily_equity"]
        rets = [(eqs[i] - eqs[i-1]) / eqs[i-1] for i in range(1, len(eqs)) if eqs[i-1] > 0]
        neg = [r for r in rets if r < 0]
        mean_r = sum(rets) / len(rets) if rets else 0.0
        down_dev = math.sqrt(sum(r*r for r in neg) / len(neg)) if neg else 0.0001
        sortino = (mean_r / down_dev) * math.sqrt(252) if rets else 0.0
        calmar = (ret / 100.0) / max(t["max_dd"], 0.01)

        qual = (not t["eliminated"]) and (t["max_dd"] <= 0.30) and (pf >= 1.50) and (len(pnls) >= 5)
        score = (0.35 * min(max(sortino * 15, 0), 100) +
                 0.30 * min(max(calmar * 25, 0), 100) +
                 0.35 * min(max((pf - 1.0) * 50, 0), 100))

        rows.append({
            "tid": t["tid"], "tier": t["tier"], "strategy": t["strategy"],
            "equity": round(eq, 2), "ret_pct": round(ret, 2),
            "max_dd_pct": round(t["max_dd"] * 100.0, 2), "pf": round(pf, 2),
            "win_pct": round(wr, 1), "trades": len(pnls),
            "open": "YES" if t["position"] else "NO",
            "status": "ELIM" if t["eliminated"] else ("QUAL" if qual else "TRACKING"),
            "score": round(score, 1),
        })

    rows.sort(key=lambda r: (r["status"] == "QUAL", r["score"], r["equity"]), reverse=True)

    with open("leaderboard.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

    spot_str = f"${spot:.2f}" if spot is not None else "Pending market open"
    lines = [
        "# 100-Trader $40K Live Options Arena",
        f"**Last Updated:** {now_str} | **SPY Spot:** {spot_str} | **Started:** {state['started']}",
        "",
        "| Rank | ID | Tier | Strategy | Equity | Return | Max DD | PF | Win% | Trades | Open | Status | Score |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- | ---: |",
    ]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| #{i} | {r['tid']} | T{r['tier']} | {r['strategy']} | ${r['equity']:,.2f} | "
            f"{r['ret_pct']:+.2f}% | {r['max_dd_pct']:.1f}% | {r['pf']:.2f} | {r['win_pct']:.0f}% | "
            f"{r['trades']} | {r['open']} | {r['status']} | {r['score']:.1f} |"
        )
    with open("leaderboard.md", "w") as f:
        f.write("\n".join(lines) + "\n")


def main():
    now = datetime.now(ET)
    state, is_new = load_state()
    in_market_hours = (now.weekday() < 5) and ((9, 30) <= (now.hour, now.minute) <= (16, 5))

    if not in_market_hours:
        if is_new:
            with open(STATE_FILE, "w") as f:
                json.dump(state, f, indent=2)
            write_leaderboard(state, None, {}, None, now.date(), now.strftime("%Y-%m-%d %H:%M ET"))
            print("Initialized 100 traders (waiting for market open).")
        else:
            print(f"Outside market hours ({now.strftime('%Y-%m-%d %H:%M ET')}). Skipping.")
        return

    ticker = yf.Ticker("SPY")
    daily = ticker.history(period="4mo", interval="1d")
    intraday = ticker.history(period="1d", interval="5m")
    if daily.empty or intraday.empty:
        print("Market data unavailable.")
        return

    spot = float(intraday["Close"].iloc[-1])
    bullish = float(daily["Close"].tail(20).mean()) > float(daily["Close"].tail(50).mean())

    orb_bars = intraday.iloc[:3]
    orb_bull = spot > float(orb_bars["High"].max())
    orb_bear = spot < float(orb_bars["Low"].min())

    expirations = list(ticker.options)
    cache = {}
    today = now.date()
    today_str = today.isoformat()
    is_eod = (now.hour == 15 and now.minute >= 40) or now.hour >= 16

    for t in state["traders"]:
        if t["eliminated"]:
            continue
        if t["position"]:
            manage_position(t, ticker, cache, spot, today, is_eod)

        scheduled_passed = (now.hour, now.minute) >= (t["entry_hour"], t["entry_min"])
        if not t["position"] and not t["eliminated"] and scheduled_passed and not is_eod and t["last_trade_date"] != today_str:
            try_open(t, ticker, expirations, cache, spot, today, today_str, bullish, orb_bull, orb_bear)

        if is_eod and t["last_eod_date"] != today_str:
            eq = mark_equity(t, ticker, cache, spot, today)
            if eq < MARGIN_FLOOR:
                t["eliminated"] = True
                t["position"] = None
                t["cash"] = max(0.0, eq)
                eq = t["cash"]
            t["peak_equity"] = max(t["peak_equity"], eq)
            if t["peak_equity"] > 0:
                t["max_dd"] = max(t["max_dd"], (t["peak_equity"] - eq) / t["peak_equity"])
            t["daily_equity"].append(round(eq, 2))
            t["last_eod_date"] = today_str

    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

    write_leaderboard(state, ticker, cache, spot, today, now.strftime("%Y-%m-%d %H:%M ET"))
    print(f"Updated 100 traders at SPY=${spot:.2f}")


if __name__ == "__main__":
    main()

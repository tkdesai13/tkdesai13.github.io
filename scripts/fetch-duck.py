#!/usr/bin/env python3
"""Fetch Dutch load, solar and wind from Energy-Charts (Fraunhofer ISE) for the duck curve chart.

Writes assets/data/duck-nl.json with, for each of the last 12 months, the day with the most solar
energy, plus the latest complete day. Values are GW (prices EUR/MWh) per quarter-hour, keyed by
minutes after local midnight. Standard library only; run by .github/workflows/duck-data.yml.
"""
import json, sys, time, urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

API = "https://api.energy-charts.info"
TZ = ZoneInfo("Europe/Amsterdam")
OUT = sys.argv[1] if len(sys.argv) > 1 else "assets/data/duck-nl.json"


def get(path):
    for attempt in range(4):
        try:
            req = urllib.request.Request(API + path, headers={"User-Agent": "duck-curve-chart"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # rate limits and timeouts: back off and retry
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))


def series(d, *names):
    cols = {p["name"]: p["data"] for p in d["production_types"]}
    out = []
    for i in range(len(d["unix_seconds"])):
        vals = [cols[n][i] for n in names if n in cols]
        out.append(None if not vals or any(v is None for v in vals) else sum(vals))
    return out


def by_day(d):
    """Group quarter-hours into local days: {date: {minute: (load, solar, wind)}}."""
    load, solar, wind = series(d, "Load"), series(d, "Solar"), series(d, "Wind offshore", "Wind onshore")
    days = {}
    for i, ts in enumerate(d["unix_seconds"]):
        t = datetime.fromtimestamp(ts, TZ)
        if None in (load[i], solar[i], wind[i]):
            continue
        days.setdefault(t.date(), {})[t.hour * 60 + t.minute] = (load[i], solar[i], wind[i])
    return days


def complete(day):  # 92-100 quarter-hours depending on DST
    return len(day) >= 92


def prices(day):
    p = get(f"/price?bzn=NL&start={day}&end={day}")
    out = {}
    for ts, v in zip(p.get("unix_seconds", []), p.get("price", [])):
        t = datetime.fromtimestamp(ts, TZ)
        if t.date() == day and v is not None:
            out[t.hour * 60 + t.minute] = v
    return out


def pack(day, rows, label):
    pr = prices(day)
    mins = sorted(rows)
    def price_at(m):  # hourly prices before Oct 2025: repeat over the hour
        return pr.get(m, pr.get(m - m % 60))
    return {
        "date": day.isoformat(), "label": label,
        "t": mins,
        "load": [round(rows[m][0] / 1000, 2) for m in mins],
        "solar": [round(rows[m][1] / 1000, 2) for m in mins],
        "wind": [round(rows[m][2] / 1000, 2) for m in mins],
        "price": [None if price_at(m) is None else round(price_at(m), 1) for m in mins],
    }


def main():
    today = datetime.now(TZ).date()
    days_out = []
    first = date(today.year - 1, today.month, 1)
    m = first
    while m <= today:
        nxt = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        d = get(f"/public_power?country=nl&start={m - timedelta(days=1)}&end={nxt}")
        days = {k: v for k, v in by_day(d).items() if m <= k < nxt and k < today and complete(v)}
        if days:
            best = max(days, key=lambda k: sum(r[1] for r in days[k].values()))
            days_out.append(pack(best, days[best], best.strftime("%b %Y") + ", sunniest day"))
        m = nxt
    # The latest complete day
    y = today - timedelta(days=1)
    d = get(f"/public_power?country=nl&start={y - timedelta(days=1)}&end={today}")
    dd = by_day(d)
    for back in range(0, 4):
        k = y - timedelta(days=back)
        if k in dd and complete(dd[k]):
            if days_out and days_out[-1]["date"] == k.isoformat():
                days_out.pop()  # this month's sunniest day so far is the latest day
            days_out.append(pack(k, dd[k], "Latest, " + k.strftime("%-d %b %Y")))
            break
    out = {"source": "Energy-Charts, Fraunhofer ISE (energy-charts.info), CC BY 4.0",
           "updated": datetime.now(TZ).strftime("%Y-%m-%d"), "days": days_out}
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"wrote {OUT}: {len(days_out)} days")


main()

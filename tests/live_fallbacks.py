"""Keyless live-data fallbacks: CoinGecko, Open-Meteo place parsing, Wikipedia/HN search."""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-live-fallbacks"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ.pop("SEARXNG_URL", None)
os.environ.pop("BRAVE_SEARCH_API_KEY", None)

import main
import run4


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = "" if not isinstance(payload, str) else payload

    def json(self):
        return self._payload


class _Http:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    async def get(self, url, params=None, headers=None, timeout=None, **_k):
        self.calls.append(url)
        for prefix, resp in self.routes:
            if prefix in url:
                return resp
        return _Resp(503, {})


def main_check():
    check("weather in city", main.weather_place_name("What's the weather in Paris today?") == "Paris")
    check("weather for city", main.weather_place_name("forecast for Tokyo") == "Tokyo")
    check("city weather", main.weather_place_name("Cape Canaveral weather") == "Cape Canaveral")
    check("no city", main.weather_place_name("What's the weather?") is None)
    check("physics temperature is not a place", main.weather_place_name("Calculate the temperature of the gas") is None)
    check("empty weather note keeps the city ask", "Name a city" in main.empty_live_note("weather", "Name a city or place. Do not invent a temperature."))
    check("coingecko maps btc", main._COINGECKO_IDS["BTC"] == "bitcoin")
    check("stale render ua is gone", "daedalus.onrender.com" not in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read())

    http = _Http([
        ("api.coinbase.com", _Resp(503, {})),
        ("api.kraken.com", _Resp(503, {})),
        ("api.binance.com", _Resp(403, {})),
        ("api.coingecko.com", _Resp(200, {"bitcoin": {"usd": 97123.45}})),
    ])
    saved = main.get_shared_http
    main.get_shared_http = lambda: http
    try:
        quotes = asyncio.run(main._crypto_quotes("BTC", "Bitcoin"))
    finally:
        main.get_shared_http = saved
    check("coingecko is used when exchanges fail", quotes and quotes[0]["source"] == "CoinGecko" and abs(quotes[0]["price"] - 97123.45) < 0.01, str(quotes))
    rec = main.reconcile_spot_prices(quotes)
    check("a single coingecko quote is enough", rec.get("ok") and rec.get("agree") and abs(rec["price"] - 97123.45) < 0.01)

    wiki = run4._wikipedia_hits_from_search({"query": {"search": [{"title": "Open-Meteo", "snippet": "Weather API"}]}}, 3)
    check("wikipedia hits are http urls", wiki and wiki[0]["url"].startswith("https://en.wikipedia.org/wiki/"))
    hn = run4._hn_hits_from_payload({"hits": [{"title": "Story", "objectID": "99"}]}, 2)
    check("hn item fallback", hn and "item?id=99" in hn[0]["url"])

    geo = {
        "results": [{"name": "Paris", "country": "France", "latitude": 48.8566, "longitude": 2.3522}],
    }
    forecast = {
        "timezone": "Europe/Paris",
        "timezone_abbreviation": "CET",
        "current": {"temperature_2m": 12.3, "relative_humidity_2m": 70, "wind_speed_10m": 8, "surface_pressure": 1012, "time": "2026-11-19T15:00"},
    }
    whttp = _Http([
        ("geocoding-api.open-meteo.com", _Resp(200, geo)),
        ("api.open-meteo.com", _Resp(200, forecast)),
    ])
    saved = main.get_shared_http
    main.get_shared_http = lambda: whttp
    try:
        note = asyncio.run(main.fetch_live_telemetry("What's the weather in Paris?", []))
    finally:
        main.get_shared_http = saved
    check("open-meteo weather is live", note and "VERIFIED LIVE WEATHER FOR Paris" in note and "12.3" in note, (note or "")[:240])

    empty_trace = []
    saved = main.get_shared_http
    main.get_shared_http = lambda: _Http([])
    try:
        missing = asyncio.run(main.fetch_live_telemetry("What's the weather?", empty_trace))
    finally:
        main.get_shared_http = saved
    check("weather without a city does not invent", missing and "do not invent a temperature" in missing.lower() and "Name a city" in missing, (missing or "")[:240])
    check("stock empty note is honest", "unavailable" in main.empty_live_note("stock").lower() and "do not invent" in main.empty_live_note("stock").lower())
    stock_trace = []
    saved = main.get_shared_http
    main.get_shared_http = lambda: _Http([])
    try:
        stocks = asyncio.run(main.fetch_live_telemetry("What is the NVIDIA stock price?", stock_trace))
    finally:
        main.get_shared_http = saved
    check("missing stock quotes fail honestly", stocks and "unavailable" in stocks.lower() and "do not invent" in stocks.lower(), (stocks or "")[:240])
    print("live_fallbacks tests passed")


if __name__ == "__main__":
    main_check()

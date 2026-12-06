#!/usr/bin/env python3
"""Theatrical release dates for every film in the Letterboxd diary.

Reads every logged film from the newest Letterboxd data export (the
``letterboxd-*-utc.zip`` backup from https://letterboxd.com/settings/data/)
and looks up, per film, on The Movie Database (TMDB):

- director (from the credits: first crew member with job "Director")
- the theatrical release in the film's country of origin (``origin_country``)
- the US theatrical release date (US, type 3)
- the German theatrical release date (DE, type 3)

Results are cached in ``release-cache.json`` (gitignored) so re-runs and
crash recovery cost no further API calls. The script then renders a single
self-contained ``index.html`` highlights page with the results as a table,
sorted by country-of-origin theatrical release.

The TMDB key is read from ``../.env`` (``TMDB_API_KEY=...``), from the
``TMDB_API_KEY`` environment variable, or from ``--api-key``. It is never
stored in this file.

Examples:
    python3 release-dates.py                       # auto-detect newest export
    python3 release-dates.py --export ../letterboxd-sirconanad-2026-12-06-00-34-utc.zip
    python3 release-dates.py --no-lookup           # just list the films
    python3 release-dates.py --limit 5             # test with the first 5
"""

import argparse
import csv
import html
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
CACHE_PATH = Path(__file__).resolve().parent / "release-cache.json"
OUTPUT_PATH = Path(__file__).resolve().parent / "index.html"


def load_dotenv(paths=(DEFAULT_ENV_FILE, Path.cwd() / ".env")) -> None:
    """Load KEY=VALUE pairs from .env files without overriding existing vars."""
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def find_export() -> Path | None:
    """Locate the newest Letterboxd backup zip near the repo."""
    hits = []
    for d in (Path.cwd(), Path.cwd().parent):
        hits.extend(d.glob("letterboxd-*.zip"))
    if hits:
        return max(hits, key=lambda p: p.stat().st_mtime)
    diary = Path.cwd().parent / "diary.csv"
    return diary if diary.exists() else None


def read_diary_csv(path: Path) -> list[dict]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            raw = zf.read("diary.csv").decode("utf-8", "replace")
    else:
        raw = path.read_text(encoding="utf-8", errors="replace")
    return list(csv.DictReader(io.StringIO(raw)))


def collect_films(rows: list[dict]) -> list[dict]:
    """Unique (title, year) films with their watch counts, in diary order."""
    order: list[tuple[str, str]] = []
    counts: Counter = Counter()
    for r in rows:
        name = (r.get("Name") or "?").strip()
        year = (r.get("Year") or "").strip()
        key = (name, year)
        if counts[key] == 0:
            order.append(key)
        counts[key] += 1
    return [{"title": t, "year": y, "watches": counts[(t, y)]}
            for t, y in order]


# --------------------------------------------------------------------- TMDB


class TMDB:
    BASE = "https://api.themoviedb.org/3"

    def __init__(self, api_key: str, sleep: float = 0.25):
        self.key = api_key
        self.sleep = sleep

    def _get(self, path: str, params: dict):
        params = dict(params, api_key=self.key)
        url = f"{self.BASE}{path}?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(url, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search(self, title: str, year: str):
        params = {"query": title, "language": "en-US",
                  "include_adult": "false"}
        if year:
            params["year"] = year
        data = self._get("/search/movie", params)
        results = data.get("results") or []
        for res in results:
            if (res.get("release_date") or "")[:4] == year:
                return res
        return results[0] if results else None

    def details(self, movie_id: int):
        """Movie details with nested credits + release_dates."""
        return self._get(f"/movie/{movie_id}",
                         {"append_to_response": "credits,release_dates",
                          "language": "en-US"})


# ------------------------------------------------------------------ caching


def load_cache(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_cache(path: Path, cache: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- extraction


def _theatrical_date(entry: dict, country: str) -> tuple[str, str] | None:
    """Return release_date_iso of the theatrical release in a country.

    Considers theatrical rows (types 2 = limited and 3 = theatrical) and
    takes the earliest of those; falls back to the premiere (type 1) only if
    there is no theatrical row, then to any row.
    """
    if not entry or entry.get("iso_3166_1") != country:
        return None
    dates = entry.get("release_dates") or []
    pool = [d for d in dates if d.get("type") in (2, 3)] \
        or [d for d in dates if d.get("type") == 1] \
        or dates
    if not pool:
        return None
    best = min(pool, key=lambda d: d.get("release_date", "9999"))
    return (best.get("release_date") or "")[:10] or None


def extract_release_info(data: dict) -> dict:
    """Pull director and theatrical release dates from a TMDB details doc."""
    director = None
    for crew in (data.get("credits") or {}).get("crew") or []:
        if crew.get("job") == "Director":
            director = crew.get("name")
            break

    origin = (data.get("origin_country") or [None])[0]

    release_dates = {}
    for entry in (data.get("release_dates") or {}).get("results") or []:
        release_dates[entry.get("iso_3166_1")] = entry

    de = _theatrical_date(release_dates.get("DE"), "DE")
    us = _theatrical_date(release_dates.get("US"), "US")
    origin_rel = _theatrical_date(
        release_dates.get(origin), origin) if origin in release_dates else None

    return {
        "director": director,
        "origin_country": origin,
        "de_release": de,
        "origin_release": origin_rel,
        "us_release": us,
        "tmdb_id": data.get("id"),
        "tmdb_title": data.get("title"),
    }


# ----------------------------------------------------------- lookup + render


def fill_releases(films: list[dict], tmdb: TMDB, cache: dict) -> list[dict]:
    """Augment each film dict with TMDB release info (mutates films)."""
    for i, f in enumerate(films, 1):
        key = f"{f['year']}|{f['title']}"
        if key in cache:
            f.update(cache[key])
            print(f"[{i}/{len(films)}] (cached) {f['title']} ({f['year']})",
                  flush=True)
            continue
        print(f"[{i}/{len(films)}] {f['title']} ({f['year']})", flush=True)
        res = tmdb.search(f["title"], f["year"])
        hit = {"director": None, "origin_country": None,
               "de_release": None, "origin_release": None, "us_release": None,
               "tmdb_id": None, "tmdb_title": None}
        if res is None:
            print("    no TMDB match")
        else:
            details = tmdb.details(res["id"])
            hit.update(extract_release_info(details))
            print("    id=%s de=%s us=%s dir=%s" % (
                hit["tmdb_id"], hit["de_release"], hit["us_release"],
                hit["director"]))
        cache[key] = hit
        f.update(hit)
        time.sleep(tmdb.sleep)
        if i % 25 == 0:
            save_cache(CACHE_PATH, cache)
    save_cache(CACHE_PATH, cache)
    return films


def esc(s) -> str:
    return html.escape(str(s), quote=False)


COUNTRY_NAMES = {
    "US": "USA", "GB": "UK", "JP": "Japan", "FR": "France", "DE": "Germany",
    "IT": "Italy", "ES": "Spain", "KR": "South Korea", "CN": "China",
    "IN": "India", "SE": "Sweden", "NO": "Norway", "DK": "Denmark",
    "IS": "Iceland", "FI": "Finland", "PL": "Poland", "CZ": "Czechia",
    "AT": "Austria", "CH": "Switzerland", "NL": "Netherlands", "BE": "Belgium",
    "IE": "Ireland", "AU": "Australia", "NZ": "New Zealand", "CA": "Canada",
    "MX": "Mexico", "BR": "Brazil", "AR": "Argentina", "CL": "Chile",
    "CO": "Colombia", "PE": "Peru", "RU": "Russia", "UA": "Ukraine",
    "GR": "Greece", "TR": "Turkey", "EG": "Egypt", "IL": "Israel",
    "IR": "Iran", "PT": "Portugal", "LU": "Luxembourg", "BY": "Belarus",
    "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria", "RS": "Serbia",
    "HR": "Croatia", "SI": "Slovenia", "SK": "Slovakia", "LT": "Lithuania",
    "LV": "Latvia", "EE": "Estonia", "TH": "Thailand", "PH": "Philippines",
    "MY": "Malaysia", "SG": "Singapore", "ID": "Indonesia", "VN": "Vietnam",
    "TW": "Taiwan", "HK": "Hong Kong", "PK": "Pakistan", "ZA": "South Africa",
    "NG": "Nigeria", "KE": "Kenya", "SA": "Saudi Arabia", "AE": "UAE",
    "QA": "Qatar", "KZ": "Kazakhstan", "GE": "Georgia", "AM": "Armenia",
    "AZ": "Azerbaijan", "MN": "Mongolia", "NP": "Nepal", "BD": "Bangladesh",
    "LK": "Sri Lanka", "KH": "Cambodia", "LB": "Lebanon", "MA": "Morocco",
    "TN": "Tunisia", "DZ": "Algeria", "CU": "Cuba", "PR": "Puerto Rico",
    "DO": "Dominican Republic", "PY": "Paraguay", "UY": "Uruguay",
}


def country_name(code) -> str:
    return COUNTRY_NAMES.get(code) or code or ""


def fmt_date(iso) -> str:
    """YYYY-MM-DD -> DD.MM.YYYY, or an en-dash when missing."""
    if not iso:
        return "–"
    return f"{iso[8:10]}.{iso[5:7]}.{iso[0:4]}"


def render_html(films: list[dict], generated: str) -> str:
    """Self-contained site presenting the release dates as a table."""
    ordered = sorted(films, key=lambda r: (
        (r.get("origin_release") or "9999-99-99"),
        (r.get("title") or "").lower()))
    rows = []
    for f in ordered:
        title = esc(f["title"])
        year = esc(f.get("year") or "")
        origin_iso = f.get("origin_release")
        origin_txt = (f"{fmt_date(origin_iso)} "
                      f"({esc(country_name(f.get('origin_country')))})"
                      if origin_iso else "–")
        rows.append(
            "<tr>"
            f"<td class='t-title'>{title} "
            f"<span class='year'>({year})</span></td>"
            f"<td>{esc(f.get('director') or '–')}</td>"
            f"<td class='t-date'>{origin_txt}</td>"
            f"<td class='t-date'>{fmt_date(f.get('us_release'))}</td>"
            f"<td class='t-date'>{fmt_date(f.get('de_release'))}</td>"
            "</tr>")
    found = sum(1 for f in films if f.get("de_release")
                or f.get("us_release") or f.get("origin_release"))
    with_origin = sum(1 for f in films if f.get("origin_release"))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Letterboxd diary · theatrical release dates</title>
<meta name="description" content="German, country-of-origin and US theatrical release dates for every film in sirconanad's Letterboxd diary.">
<meta name="theme-color" content="#0f1115">
<link rel="canonical" href="https://sirconanad.github.io/country-release-dates/">
<style>
  :root {{ --bg:#0f1115; --panel:#171a21; --panel2:#1e222b;
          --text:#e7e9ee; --muted:#9aa3b2; --accent:#7ee08e;
          --border:#2a2f3a; color-scheme:dark; }}
  * {{ box-sizing:border-box; }}
  html {{ font-size:16px; }}
  body {{ margin:0; font:15px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,
         Arial,sans-serif; background:var(--bg); color:var(--text);
         padding:28px 20px 60px; }}
  .wrap {{ max-width:1200px; margin:0 auto; }}
  header {{ border-bottom:1px solid var(--border); padding-bottom:18px;
           margin-bottom:26px; }}
  h1 {{ margin:0 0 4px; font-size:26px; }}
  .sub {{ color:var(--muted); }}
  .stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
           gap:12px; margin-bottom:22px; }}
  .stat {{ background:var(--panel); border:1px solid var(--border);
          border-radius:10px; padding:14px 16px; }}
  .stat-value {{ font-size:22px; font-weight:700; }}
  .stat-value.accent {{ color:var(--accent); }}
  .stat-label {{ color:var(--muted); font-size:12.5px; margin-top:2px; }}
  .scroll {{ overflow:auto; max-height:720px; border:1px solid var(--border);
            border-radius:10px; background:var(--panel); }}
  table {{ border-collapse:collapse; width:100%; font-size:13.5px; }}
  th, td {{ padding:8px 12px; border-bottom:1px solid var(--border);
           text-align:left; white-space:nowrap; }}
  th {{ position:sticky; top:0; background:var(--panel2);
       color:var(--muted); font-weight:600; border-bottom:1px solid var(--border); }}
  .t-title {{ white-space:normal; min-width:200px; }}
  .year {{ color:var(--muted); font-size:12px; }}
  .t-date {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .cc {{ color:var(--muted); font-size:11px; }}
  footer {{ color:var(--muted); font-size:12.5px; margin-top:32px;
           border-top:1px solid var(--border); padding-top:14px; }}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Letterboxd diary · theatrical release dates</h1>
  <div class="sub">Every film logs in the diary, with TMDB theatrical release dates.<br>
  Generated {esc(generated)}.</div>
</header>

<div class="stats">
  <div class="stat"><div class="stat-value accent">{len(films)}</div>
    <div class="stat-label">Films</div></div>
  <div class="stat"><div class="stat-value accent">{found}</div>
    <div class="stat-label">With a release date</div></div>
  <div class="stat"><div class="stat-value accent">{with_origin}</div>
    <div class="stat-label">Country-of-origin release</div></div>
</div>

<div class="scroll">
<table>
<thead>
<tr><th>Film</th><th>Director</th>
<th>Theatrical Release (Country of Origin)</th>
<th>Theatrical Release (USA)</th>
<th>Theatrical Release (Germany)</th></tr>
</thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
</div>

<footer>
Data: Letterboxd data export (watch dates) + The Movie Database (crew and
release dates). Generated by release-dates.py.
</footer>
</div>
</body>
</html>
"""


# --------------------------------------------------------------------- main


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--export", metavar="PATH",
                    help="Letterboxd data export zip (auto-detected next to "
                         "the repo); a fresh download reflects new entries")
    ap.add_argument("--api-key", dest="api_key",
                    help="TMDB API key (or set TMDB_API_KEY)")
    ap.add_argument("--no-lookup", action="store_true",
                    help="only list the films, no TMDB lookups")
    ap.add_argument("--sleep", type=float, default=0.25,
                    help="delay between TMDB calls (default 0.25 s)")
    ap.add_argument("--limit", type=int, default=0,
                    help="only process the first N films (testing)")
    ap.add_argument("-o", "--out", metavar="FILE",
                    help=f"output HTML file (default: {OUTPUT_PATH})")
    args = ap.parse_args(argv)

    export = Path(args.export) if args.export else find_export()
    if export is None or not export.exists():
        print("error: no Letterboxd data export found; download one from "
              "https://letterboxd.com/settings/data/ and pass its path or "
              "place it next to the repo", file=sys.stderr)
        return 1

    try:
        films = collect_films(read_diary_csv(export))
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: could not read export: {exc}", file=sys.stderr)
        return 1
    if args.limit:
        films = films[: args.limit]
    print(f"{export.name} -> {len(films)} unique film(s)")

    if args.no_lookup:
        for f in films:
            print(f"{f['year']:<6}{f['title']}")
        return 0

    cache = load_cache(CACHE_PATH)
    if films:
        load_dotenv()
        api_key = (args.api_key
                   or os.environ.get("TMDB_API_KEY")
                   or (lambda p: p.read_text().strip()
                       if p.exists() and p.read_text().strip() else None)(
                           Path.home() / ".tmdb_api_key"))
        if not api_key:
            print("error: no TMDB API key. Set TMDB_API_KEY in "
                  f"{DEFAULT_ENV_FILE}, in the environment, via --api-key, or "
                  "get a free key at https://www.themoviedb.org/settings/api",
                  file=sys.stderr)
            return 1
        fill_releases(films, TMDB(api_key, args.sleep), cache)

    out = Path(args.out) if args.out else OUTPUT_PATH
    out.write_text(render_html(films, ""), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

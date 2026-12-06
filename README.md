# letterboxd-diary-release

Theatrical release dates for every film in the Letterboxd diary, rendered as
a static highlights page.

For each film logged in the diary (read from the official **Letterboxd data
export** — no HTML scraping, no Letterboxd API), this script looks up on The
Movie Database (TMDB) and shows:

| Film | Director | Theatrical Release (Country of Origin) | Theatrical Release (USA) | Theatrical Release (Germany) |

- **Director** — first crew member with the job "Director"
- **Country of Origin Theatrical Release** — earliest theatrical (type 2/3)
  in the film's `origin_country`
- **USA Theatrical Release** — US theatrical (earliest type 2/3)
- **German Theatrical Release** — DE theatrical (earliest type 2/3)

Rows are sorted by country-of-origin theatrical release, newest first; dates
are shown as `YYYY-MM-DD`.

## Usage

The script auto-picks the newest `letterboxd-*.zip` next to the repo (or pass
`--export PATH`). It needs a TMDB API key in `../.env`
(`TMDB_API_KEY=...`), in the `TMDB_API_KEY` environment variable, or via
`--api-key`.

```sh
python3 release-dates.py              # look up everything, write index.html
python3 release-dates.py --limit 5    # test with the first 5 films
python3 release-dates.py --no-lookup  # just list the diary films
```

Results are cached in `release-cache.json` (gitignored), so re-runs and crash
recovery cost no extra TMDB calls.

## Output

A single self-contained `index.html` — dark, mobile-friendly, with stat cards
and a sortable-scroll table of every film and its release dates.

## Data sources

- Letterboxd data export: watch dates via `diary.csv` inside the
  `letterboxd-*-utc.zip` backup (https://letterboxd.com/settings/data/)
- TMDB: `search/movie`, `movie/{id}` with `credits` and `release_dates`
  appended (https://www.themoviedb.org/)

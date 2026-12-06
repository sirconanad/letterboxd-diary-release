# letterboxd-diary-release

Theatrical release dates for every film in the Letterboxd diary, rendered as
a static highlights page.

For each film logged in the diary (read from the official **Letterboxd data
export** — no HTML scraping, no Letterboxd API), this script looks up on The
Movie Database (TMDB):

- **Director** — first crew member with the job "Director"
- **Studio** — the first production company
- **Distributor** — best-effort: only release-date notes that name a company
  (TMDB's note field is free text that often holds venues/festivals instead)
- **German Theatrical Release** — DE theatrical (earliest type 2/3)
- **Country of Origin Theatrical Release** — earliest theatrical in the
  film's `origin_country`
- **USA Theatrical Release** — US theatrical (earliest type 2/3)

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

# Saved availability (snapshots)

One gzipped JSON file per campground-month per moment, named
`<YYYY-MM-DD>/<campground_id>_<YYYY-MM>_<HHMM>.json.gz` (UTC). Code: `monitor/snapshot.py`,
`monitor/repository.py`. Format: see the top of `monitor/snapshot.py`.

- **`origin`** in every file says `real` (an answer from Recreation.gov) or `synthetic` (made by
  us for a test or demo). Anything built on these files must say which it used. The demo and the
  speed test replay these files, so they must say "replay", not "live" (docs/decisions/006).
- **Real data so far:** the four campgrounds, November 2026, taken once on 13 Nov 2026 from the
  one-off probe. Nothing is recorded automatically.
- **`probe/`** holds the raw answers from the probe and is ignored by git. Make snapshots from
  it with `python -m monitor.import_raw --raw data/snapshots/probe/<date>`. That reads local
  files only and makes no request.

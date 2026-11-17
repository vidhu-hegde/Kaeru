# 006. Where the Monitor gets campsite availability

**Status:** accepted 2026-11-13: option 1 now, option 2 started in parallel. Votes on PR #38: Vidhatri, Supriya, Hussain, Sahana and Francesca. Rodrigo has not voted yet. **Date:** 2026-11-13.

## Context
The Availability Monitor must notice when a campsite opens up. Recreation.gov has no official
availability API. RIDB (the official API we use for campground data) has no availability. The
website itself loads availability from an unofficial JSON endpoint:

`GET https://www.recreation.gov/api/camps/availability/campground/<id>/month?start_date=<YYYY-MM-01>T00:00:00.000Z`

## What we found (probe on 2026-11-13: 4 requests, one per campground, plus `robots.txt`)
- **It works for all 4 IDs** (232447, 232449, 232508, 234674). Each answered HTTP 200 in under 2.2 s.
- **Format:** `{"campsites": {"<campsite_id>": {site, loop, campsite_type, type_of_use,
  min/max_num_people, quantities, availabilities: {"<night>T00:00:00Z": "<status>"}}}, "count": N}`.
  One request covers every site for one month. Raw answers: `data/snapshots/probe/2026-11-13/`
  (not committed); trimmed copies are the test fixtures in `tests/francesca/fixtures/recgov/`.
- **Statuses seen:** `Available`, `Reserved`, `Closed`, `Not Reservable`, `Not Available`.
  Only `Available` is free.
- **Upper Pines (open):** 235 sites; in November 63 sites had at least one free night (166 nights).
- **North Pines, Blackwoods (closed for the season):** the sites are listed but `availabilities` is
  empty. Seawall shows every night as `Not Available`. The parser treats "no data" as closed,
  never as available.
- **Rate limits:** none visible. No `X-RateLimit-*` or `Retry-After` headers, no 429 in 5 requests.
  Five requests do not tell us where a limit would be.
- **Caching:** answers come through CloudFront (`x-cache: Hit from cloudfront`, `age: 11`). The
  data can be a little behind, and polling faster than the cache refreshes returns the same
  answer. We do not know the cache lifetime yet. It limits how fast an alert can be, so it matters
  for the alert speed test.
- **robots.txt (the problem):**
  ```
  User-agent: *
  Disallow: /api
  Disallow: /api/*
  Crawl-delay: 10
  ```
  The availability endpoint is under `/api`, so robots.txt asks every automated client not to use
  it, and to wait 10 seconds between requests. There are no published terms that allow
  automated use either. We have not read Recreation.gov's Terms of Use in full, so we cannot say
  more than "the site asks automated clients to stay away from `/api`".
- **What went wrong on our side:** the probe fetched `robots.txt` in the same run as the 4
  availability requests, so the rule was read after those requests were sent, and they were 2 s
  apart, not 10 s. No other requests were made. The probe now refuses to run without an explicit
  flag and spaces requests by the Crawl-delay.

## Options
1. **No automated polling of `/api`. Use saved real answers and replay.** Build the Monitor on a
   replay source (real answers saved once, plus synthetic cancellations). Say openly in the report
   that the real source disallows automated use, and what we would need to go live.
2. **Ask Recreation.gov for permission** (or another sanctioned route). Option 1 is the demo until
   they answer.
3. **A small recorder anyway** (one run a day, 10 s apart, generic User-Agent). Smaller than a
   crawler, but still against robots.txt. Needs a team decision and a line in the report.

## Decision
**Option 1, with option 2 started in parallel.** The Monitor is built behind an
`AvailabilitySource` interface: `ReplaySource` (the demo and the speed test) and
`LiveRecreationGovSource` (written, but only run on purpose, never on a schedule). This follows
CLAUDE.md: external services sit behind ports with a real adapter and a fake one, and we back off
and tell the user when the source refuses us.

## Consequences
- The Monitor does not "watch live" in the demo. Openings come from replayed files; the demo says so.
- The speed test (Nov 26) uses: the 4 real files, a synthetic timeline of cancellations (labelled
  `synthetic`), and any real snapshots the team agrees to take. Results show a `real` or
  `synthetic` column.
- Daily snapshot recording (planned for Nov 13) is **on hold** until the team chooses.
- If the team picks option 3, the changes are small: a daily job, a 10 s `PoliteClient`
  interval (already the default for the probe), and a note in the report.
- Everything built here (parser, snapshot format, polite client, replay) is needed in every option.

## Follow-ups from the review of PR #38
- **Say it plainly everywhere:** `CLAUDE.md`, the README, the demo, the app and alert wording, and the
  report must say the Monitor replays saved answers plus synthetic cancellations; it does not watch
  Recreation.gov live. The speed test keeps its `real` / `synthetic` column. (Sahana is changing the
  Intake message; Supriya covers it in the ethics section.)
- **Terms of Use:** read them before anyone considers live polling. The official data page
  (recreation.gov/use-our-data) says nothing about automated access or availability.
- **Raw probe answers** stay local: `data/snapshots/probe/` is in `.gitignore`. `CLAUDE.md` says
  `data/snapshots/` is committed; only reviewed, small snapshot files will be added deliberately.
- **IDs line up with Hussain's data (checked on #38):** all 24 sample campsites match
  `data/clean/campsites.csv` by `campsite_id` (same campground, site name, loop, type). Upper Pines
  has 235 sites in both. So the Monitor joins an opening to `campsites.csv` by `campsite_id` for the
  Watch filters (`equipment`, `vehicle_length_ft`, `min_people`, `accessible`).
- **Booking links:** `https://www.recreation.gov/camping/campsites/<campsite_id>` opens the exact
  site (Hussain checked site 100 = Upper Pines 044). The Notifier links to the exact site, and falls
  back to the campground link `/camping/campgrounds/<id>`. Both are built by code.
- **Status per night, not per site:** `reservable` in `campsites.csv` is per site; the statuses are
  per night. Only `Available` counts as an opening.
- **Live source default:** `PoliteClient` now waits 10 s between requests by default (the
  Crawl-delay), and the live source is never scheduled.

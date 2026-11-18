-- Loads Hussain's clean CSVs (data/clean/) into Postgres the first time the database starts.
-- A .sql file on purpose: Docker runs .sql files with psql, so this needs no execute permission
-- (a .sh loader failed on Macs with 'bad interpreter: Permission denied').
-- If a CSV is missing or its header changed, psql prints the error and goes on, so the database
-- still starts. tests/rodrigo/test_db_init.py checks these column lists against the CSV headers.
\set ON_ERROR_STOP off

\echo load: campgrounds
\copy campgrounds ("campground_id", "name", "park", "park_code", "nps_campground_id", "latitude", "longitude", "booking_url", "nps_page_url", "phone", "reservable", "fee_min_per_night_usd", "fee_details", "season", "closed_from", "closed_to", "stay_limit_peak_nights", "stay_limit_peak_period", "stay_limit_peak_scope", "stay_limit_peak_scope_code", "stay_limit_peak_start", "stay_limit_peak_end", "stay_limit_year_nights", "reservation_rules", "sites_total_nps", "sites_total_ridb", "sites_reservable_ridb", "potable_water", "toilets", "showers", "cell_reception", "food_storage_lockers") FROM '/data/clean/campgrounds.csv' WITH (FORMAT csv, HEADER true)

\echo load: campsites
\copy campsites ("campsite_id", "campground_id", "site_name", "loop", "site_type", "type_of_use", "latitude", "longitude", "reservable", "accessible", "site_access", "max_people", "min_people", "max_vehicles", "max_vehicle_length_ft", "allowed_equipment", "pets_allowed", "campfire_allowed", "shade", "checkin_time", "checkout_time", "source_url", "fetched_at") FROM '/data/clean/campsites.csv' WITH (FORMAT csv, HEADER true)

\echo load: sources
\copy sources ("table", "record_id", "field", "source", "source_url", "fetched_at") FROM '/data/clean/sources.csv' WITH (FORMAT csv, HEADER true)

\echo load: trails
\copy trails ("trail_id", "name", "park_code", "route_type", "trailhead_lat", "trailhead_lon", "distance_miles", "elevation_gain_ft", "trailhead_elevation_ft", "max_elevation_ft", "difficulty", "difficulty_score", "difficulty_reason", "technical", "cliff_exposure", "storm_exposure", "needs_low_tide", "tide_window_hours", "overlaps_with", "season_ok_months", "closed_months", "uncertain_months", "icy_months", "nps_seasons", "access_extra_months", "access_extra_miles", "access_extra_gain_ft", "hazards", "seasonal", "season_sources", "nps_distance_miles", "nps_elevation_gain_ft", "nps_difficulty", "distance_vs_nps_pct", "gain_vs_nps_pct", "check", "ors_gain_ft", "nps_url", "source", "fetched_at") FROM '/data/clean/trails.csv' WITH (FORMAT csv, HEADER true)

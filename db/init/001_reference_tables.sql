-- Reference tables for the clean data in data/clean/ (owner of the data: Hussain).
-- Column names match the CSV headers exactly, so the loader can copy them as they are.
-- Runs automatically the first time the Postgres container starts.
-- After changing this file, reset the local database:  docker compose down -v && docker compose up --build

CREATE TABLE IF NOT EXISTS campgrounds (
    campground_id           TEXT PRIMARY KEY,        -- RIDB facility id, used in booking links
    name                    TEXT NOT NULL,
    park                    TEXT NOT NULL,           -- Yosemite or Acadia
    park_code               TEXT NOT NULL,           -- yose or acad
    nps_campground_id       TEXT,
    latitude                DOUBLE PRECISION,
    longitude               DOUBLE PRECISION,
    booking_url             TEXT,
    nps_page_url            TEXT,
    phone                   TEXT,
    reservable              BOOLEAN,
    fee_min_per_night_usd   NUMERIC(8, 2),
    fee_details             TEXT,
    season                  TEXT,
    closed_from             DATE,
    closed_to               DATE,
    stay_limit_peak_nights  INTEGER,
    stay_limit_peak_period  TEXT,
    stay_limit_peak_scope   TEXT,
    stay_limit_peak_scope_code TEXT,                 -- added in hussain/data-followups
    stay_limit_peak_start   DATE,
    stay_limit_peak_end     DATE,
    stay_limit_year_nights  INTEGER,
    reservation_rules       TEXT,
    sites_total_nps         INTEGER,
    sites_total_ridb        INTEGER,
    sites_reservable_ridb   INTEGER,
    potable_water           TEXT,
    toilets                 TEXT,
    showers                 TEXT,
    cell_reception          TEXT,
    food_storage_lockers    TEXT
);

CREATE TABLE IF NOT EXISTS campsites (
    campsite_id             TEXT PRIMARY KEY,        -- RIDB campsite id
    campground_id           TEXT NOT NULL REFERENCES campgrounds (campground_id),
    site_name               TEXT NOT NULL,
    loop                    TEXT,
    site_type               TEXT,
    type_of_use             TEXT,
    latitude                DOUBLE PRECISION,
    longitude               DOUBLE PRECISION,
    reservable              BOOLEAN,
    accessible              BOOLEAN,
    site_access             TEXT,
    max_people              INTEGER,
    min_people              INTEGER,
    max_vehicles            INTEGER,
    max_vehicle_length_ft   INTEGER,
    allowed_equipment       TEXT,
    pets_allowed            BOOLEAN,
    campfire_allowed        BOOLEAN,
    shade                   TEXT,
    checkin_time            TEXT,
    checkout_time           TEXT,
    source_url              TEXT,
    fetched_at              TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS campsites_campground_idx ON campsites (campground_id);

-- Where each value came from
CREATE TABLE IF NOT EXISTS sources (
    id                      SERIAL PRIMARY KEY,
    "table"                 TEXT NOT NULL,           -- campgrounds or campsites
    record_id               TEXT NOT NULL,
    field                   TEXT NOT NULL,
    source                  TEXT NOT NULL,
    source_url              TEXT,
    fetched_at              TEXT                     -- a time, or a note like "checked by hand 2026-11-10"
);
CREATE INDEX IF NOT EXISTS sources_record_idx ON sources ("table", record_id);

-- App tables (users, watches, trips, check-ins) will follow the shared formats in schemas/.
-- LangGraph's Postgres checkpointer creates its own tables when the app starts.

-- Hussain's 30 curated trails (data/clean/trails.csv). Lists like months use ";" between items.
CREATE TABLE IF NOT EXISTS trails (
    trail_id               TEXT PRIMARY KEY,
    name                   TEXT NOT NULL,
    park_code              TEXT NOT NULL,
    route_type             TEXT,
    trailhead_lat          DOUBLE PRECISION,
    trailhead_lon          DOUBLE PRECISION,
    distance_miles         NUMERIC(6,2),
    elevation_gain_ft      INTEGER,
    trailhead_elevation_ft INTEGER,
    max_elevation_ft       INTEGER,
    difficulty             TEXT,
    difficulty_score       INTEGER,
    difficulty_reason      TEXT,
    technical              BOOLEAN,
    cliff_exposure         BOOLEAN,
    storm_exposure         BOOLEAN,
    needs_low_tide         BOOLEAN,
    tide_window_hours      NUMERIC(4,2),
    overlaps_with          TEXT,
    season_ok_months       TEXT,
    closed_months          TEXT,
    uncertain_months       TEXT,
    icy_months             TEXT,
    nps_seasons            TEXT,
    access_extra_months    TEXT,
    access_extra_miles     NUMERIC(6,2),
    access_extra_gain_ft   INTEGER,
    hazards                TEXT,
    seasonal               TEXT,
    season_sources         TEXT,
    nps_distance_miles     NUMERIC(6,2),
    nps_elevation_gain_ft  INTEGER,
    nps_difficulty         TEXT,
    distance_vs_nps_pct    INTEGER,
    gain_vs_nps_pct        INTEGER,
    "check"                TEXT,
    ors_gain_ft            INTEGER,
    nps_url                TEXT,
    source                 TEXT,
    fetched_at             TEXT
);
CREATE INDEX IF NOT EXISTS trails_park_idx ON trails (park_code);

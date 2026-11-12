# Recorded GPS hikes (off-route demo)

**Owner:** Supriya Patil · **Used by:** the off-route check (`agents/checkin/offroute.py`)

Two GPS tracks on **Jordan Pond Path** (Acadia), in GPX, the format most GPS apps export.

| File | What happens | Off-route check should say |
|---|---|---|
| `jordan_pond_on_route.gpx` | Walks the whole 3.6 mi loop at 2 mph (108 min). Normal phone-GPS wobble, never more than about 18 m from the trail. | Stayed on the trail |
| `jordan_pond_off_route.gpx` | Same walk, but about 40% of the way round the hiker takes a wrong turn, walks about 350 m away, wanders for 8 minutes, then comes back and finishes (128 min). | Off route about 5 minutes after leaving the trail, then back on the trail |

## These are simulated, not real recordings

Nobody on the team has walked these trails with a GPS logger, so the tracks were made by
`make_tracks.py` from Hussain's route line (`data/clean/trails.geojson`, PR #8). It walks the line
at 2 mph, adds random GPS wobble with a fixed seed, and for the second track adds the wrong turn.
The tracks are made-up data; the report says so. If anyone records a real hike on one of our
30 trails, it can be added here.

```bash
python eval/gps_tracks/make_tracks.py data/clean/trails.geojson       # rebuild the files
python -m agents.checkin.offroute acad-jordan-pond-path eval/gps_tracks/jordan_pond_off_route.gpx
```

Replay output:

```
257 GPS points on acad-jordan-pond-path
13:49 UTC  OFF ROUTE: 256 m from the trail since 13:44 UTC
14:02 UTC  back on the trail
```

(13:44 UTC is 9:44 am in Acadia.)

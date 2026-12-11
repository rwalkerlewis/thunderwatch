# ThunderWatch

Lightning nowcasting and hazard planning along a hiking route. Forecast
probability is sampled at the hiker's projected position for each hour, not at
a fixed point, and combined with terrain exposure into an hour by hour hazard
profile. Live radar cell tracking and GOES GLM lightning give the short range
tier (NONE / ADVISORY / WATCH / WARNING). Reports render for a terminal, for an
inReach screen, and as a single line under 160 characters.

Calibrated against four days of ground truth from the Four Pass Loop (Aug 2026):
GLM archive scoring of the forecast, and three Garmin FIT files scoring the
pace model. See CLAUDE.md for the doctrine, constants, and everything already
found and fixed.

## Quick start

```
# live point check
python3 thunder_watch.py 36.5785 -118.2925

# full day report for a route: forecast, timeline, hazard, inReach text, oneline
python3 daily_report.py examples/hswp_d3d.gpx 2026-09-13T05:00 \
  --pace-factor 0.70 --climb-factor 0.62 --descent-factor 0.90 \
  --utc-offset -7 --units km --dates

# maps
python3 route_map.py examples/hswp_d3d.gpx --out day3.png \
  --start-local 2026-09-13T05:00 --utc-offset -7 --water
python3 trip_map.py --out trip.png --utc-offset -7 --water \
  --day "examples/hswp_late_d1.gpx,2026-09-11T10:00,Day 1" \
  --day "examples/hswp_late_d2.gpx,2026-09-12T06:00,Day 2"
python3 situation_map.py examples/hswp_d3d.gpx --out now.png --radius-km 150

# water sources with arrival times
python3 water_sources.py examples/hswp_d1b.gpx --start-local 2026-09-11T06:00 \
  --utc-offset -7 --climb-factor 0.62 --descent-factor 0.90

# score a trip against a recorded FIT file
python3 fit_analyze.py activity.fit --route examples/hswp_d3d.gpx --pace-factor 0.70
python3 fit_vs_plan_figure.py activity.fit examples/hswp_d3d.gpx --out plan_vs_fit.png
```

## Scripts

Forecast and hazard
- `thunder_watch.py` core: forecast, cells, GLM, tier, route timeline, hazard, crest classification
- `hrrr_direct.py` HRRR GRIB fetch from AWS with multi point extraction
- `daily_report.py` one command for the full report, inReach text, and oneline
- `trip_report.py`, `inreach_report.py` the renderers behind it

Delivery
- `inreach_gateway.py` send to an inReach over Twilio (device must prime the thread; see INREACH_SETUP.md)
- `inreach_ondemand.py` the device requests forecasts by command (WX, WX SUN 3, NOW, ALL)

Maps
- `route_map.py`, `trip_map.py`, `situation_map.py` on 3DEP, SRTM, or ETOPO relief via `relief.py`
- `render_route_maps.py` the older GMT path

Terrain and water
- `water_sources.py` NHD crossings and lakes placed on the timeline
- crest classification (summit / pass / return crossing) lives in `thunder_watch.py`

Verification
- `glm_hourly.py` observed hourly flashes from the GLM archive
- `hindcast_curves.py` archived same morning HRRR and blend curves
- `verify_forecast.py`, `verify_figures.py` Brier, reliability, contingency, figures
- `fit_analyze.py`, `fit_vs_plan_figure.py` plan versus recorded, pace factors, moving versus stopped
- `pace_calibrate.py`, `route_replay.py`, `cache_glm.py` earlier tools, still working

Planning documents
- `ROADMAP.md` development plan
- `thunderwatch_web_outline.md`, `thunderwatch_phase1.md` agentic web application plan and first phase prompt

## Dependencies

Core is stdlib. Optional, each with a graceful fallback:
`netCDF4` (GLM lightning, ETOPO), `pygrib` or `eccodes` (HRRR), `rasterio`
(3DEP relief), `fitparse` (FIT files), `numpy` and `matplotlib` (maps and
figures). GMT is no longer required.

## Data

`examples/` holds the routes used in this work: Four Pass Loop (Elks), the
Horseshoe Meadows to Whitney Portal traverse with its day splits, the North
Lake loop, and a Venice pier walk used for a coastal test. `runs/` holds the
verification CSVs and scores from the Four Pass Loop study and the trip
definition read by the on demand responder. Elevation and relief caches
(`dem/`, `relief/`) are fetched on first use and not committed.

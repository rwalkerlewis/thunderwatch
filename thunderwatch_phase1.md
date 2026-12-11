You are working in the ThunderWatch repository. Read CLAUDE.md first. It records the operating doctrine, calibration constants, regression anchors, and every bug already found and fixed; do not re-derive any of it. Then read ROADMAP.md and thunderwatch_web_outline.md for where this phase sits.

This phase has two outcomes: a Python package exposing the engine with no command line coupling, and a FastAPI service over that package with background jobs for the slow work. The existing scripts must keep working as thin wrappers. Nothing about what the engine computes changes.

## Part A: the package

Create `thunderwatch/` as an installable package (`pyproject.toml` already exists; extend it). Move pure functions out of the scripts into modules. Do not change their behavior; move, type, and document them.

Target layout:

```
thunderwatch/
  __init__.py
  routes.py        load_gpx, smooth_profile, route_timeline, hiker_pos,
                   find_crest_marks, classify_crest, dem_elev (SRTM reader)
  forecast.py      hourly_lightning_prob, fetch_convective_forecast,
                   fetch_convective_forecast_track, blend and NWS fallbacks,
                   calibration constants
  hrrr.py          from hrrr_direct.py
  observe.py       GLM fetch and parse, radar cell fetch, cell analysis,
                   tier logic
  hazard.py        exposure_factor, hazard_profile, hazard_band, route_briefing
  water.py         from water_sources.py: find_sources, drainage_area_km2
  relief.py        fetch_3dep, fetch_relief (ETOPO), draw_relief, SRTM mosaic
  maps.py          route map, trip map, situation map (from the three
                   map scripts), returning matplotlib figures or PNG bytes
  fit.py           from fit_analyze.py and fit_vs_plan_figure.py
  inreach.py       from inreach_gateway.py and inreach_ondemand.py: split,
                   register, send, command handling
  reports.py       the text renderers from trip_report.py and
                   inreach_report.py, returning strings
  verify.py        from glm_hourly.py, hindcast_curves.py, verify_forecast.py
  models.py        dataclasses or pydantic models: Route, Trip, Day,
                   Timeline, Forecast, HazardProfile, WaterSource, CrestMark,
                   FitResult
```

Rules for the move:

- Every public function gets type hints and a docstring stating units (meters, km, UTC datetimes) and what it returns.
- No `print` in the package. Return values. Logging through the `logging` module.
- No `argparse` in the package. The scripts at the repo root import the package and keep their current flags and output byte for byte where feasible. Run each script before and after on the same inputs and diff the output. Where the diff is unavoidable (for example a timestamp), note it.
- The DEM reader, relief fetcher, and GLM fetch keep their existing on disk caches at the same paths.
- Preserve every regression anchor listed in CLAUDE.md: the 2024-08-05 replay value, hlp(300,0,0) and hlp(600,0,0) under calibration v0, the Four Pass Loop day 3 oneline, the Sierra day 1 and day 3 crest classifications. Run them before touching anything to capture the baseline; run them after; report both.

Add `tests/` with pytest covering: route_timeline on the hswp_d3d example (summit time within one minute of the current output), find_crest_marks on hswp_d1b and hswp_d3d (same kinds and elevations), split_message on the day 3 inReach text (same fragments), hourly_lightning_prob at the anchor values, and the smoothing fix (modeled Whitney descent must be between 5 and 7 hours at descent factor 0.90). These tests encode what CLAUDE.md says is true.

## Part B: the service

Create `service/` with a FastAPI app. SQLite via SQLAlchemy for persistence. Tables: routes, trips, days, jobs, forecast_runs, fit_scores, device_routes. Keep the file caches where they are.

Endpoints:

```
POST /routes                 upload GPX; returns route id, length, gain, loss,
                             crest marks (classified), bounding box
GET  /routes/{id}
POST /routes/{id}/split      body: list of cut distances in km; returns new
                             route ids for the segments
POST /trips                  body: list of days {route_id, start_local,
                             label}, utc_offset, units, factors; returns trip
GET  /trips/{id}
POST /trips/{id}/forecast    starts a background job; returns job id
GET  /jobs/{id}              status, progress text, result when done
GET  /trips/{id}/days/{n}/report?style=full|inreach|oneline&dates=true
GET  /trips/{id}/days/{n}/timeline
GET  /trips/{id}/days/{n}/hazard
POST /trips/{id}/days/{n}/water     background job; result: source list
GET  /trips/{id}/days/{n}/map.png   route map with crests and water
GET  /trips/{id}/map.png            trip overview map
GET  /situation.png?route_id=..&radius_km=..   live cells and flashes
POST /fit                    upload FIT; body includes trip id and day n;
                             returns plan vs recorded score and figure url
POST /inreach/register       body: label, handshake word
POST /inreach/send           body: label, text, force
POST /inreach/poll           one pass of on demand command handling
GET  /health
```

Job runner: a single worker thread or process consuming a jobs table, so the service runs in one container with no Redis. Jobs record status, started and finished times, progress text (the engine already prints staged progress; route it to the job record instead), and the result as JSON. HRRR fetch, GLM archive reads, 3DEP tiles, water queries, and FIT scoring all run as jobs. Everything else answers inline.

Pydantic models for every request and response. Units stated in field descriptions. Times as ISO 8601 with offset.

Static maps are rendered on request and cached to disk keyed by the inputs; the second request for the same map is a file read.

## Part C: packaging and running

- `Dockerfile` building one image with the package, the service, and the optional dependencies (rasterio, netCDF4, pygrib or eccodes as currently used). Document which engine features degrade without each.
- `docker compose` with the service and a volume for caches and the SQLite file.
- `make run`, `make test`, `make regress` targets. `make regress` runs the CLAUDE.md anchors and prints before and after.
- A short `service/README.md`: how to run, how to call each endpoint with curl, where caches live.

## Acceptance

1. All pytest tests pass.
2. `make regress` shows every anchor unchanged.
3. The three example trips (Four Pass Loop day 3, Sierra three day traverse, Venice pier walk) produce the same oneline through the service as through the CLI.
4. A forecast job for the Sierra day 3 route completes end to end through the API and the resulting map renders with classified crests and water sources.
5. The old scripts still run with their old flags.

Report at the end: what moved where, every behavior difference found, regression numbers before and after, test coverage of the engine, and anything deferred to phase 2 with the reason. Update CLAUDE.md with the new layout and any new invariants.

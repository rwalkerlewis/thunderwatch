You are working on ThunderWatch, a lightning nowcasting and route hazard tool
in this repository. Read CLAUDE.md first: it carries the operating doctrine,
calibration history, and the failure modes already found and fixed. Do not
re-derive decisions recorded there.

Work items are grouped by cost. Each is independent unless stated. After any
change to the pace or hazard model, rerun the regressions named in CLAUDE.md
and report before and after numbers.

## Context you need before touching the pace model

Pace factors were measured from three Garmin FIT files (Four Pass Loop, Aug
2026) and are route-file-relative. The party profile is climb 0.62, descent
0.48, flat 0.55 for that party on recorded geometry. A separate user descending
maintained trail runs closer to descent 0.90. Route elevation profiles are
smoothed over a 60 m running mean before slope evaluation (`_smooth_profile`)
because raw traces carry metre-scale noise at ~10 m point spacing and Tobler
penalises deviation in both directions; skipping this inflated a Whitney
descent from about 6 h to 12.7 h.

---

## Tier 1: cheap, high value

### 1. Bail-point analysis
For each hour of a route timeline, compute time and distance from the hiker's
projected position to the nearest safe ground: below treeline, or a marked exit
waypoint. Add a `--exits "km=label"` flag for exits that are not treeline.
Output a column in the full report and a compressed form in the inReach report.
This converts a hazard number into a decision.

### 2. Multi-day trip report
One command that takes several route files with start times and emits a single
document covering the whole trip, rather than one run per day. Keep the
existing per-day format as sections. Support `--units` throughout.

### 3. FIT auto-calibration
Extend `fit_analyze.py` into a mode that takes several FIT files and emits a
party profile (climb, descent, flat factors) computed on smoothed geometry,
writing it to a small config the reports can load. Replaces hand-passed
factors. Report per-file spread so the user can see whether the factors are
stable or noisy.

### 4. Sunrise and civil twilight
The timeline shows sunset only. Add sunrise and both civil twilight bounds,
so alpine starts show how much of the approach is in the dark.

### 5. Verify the climb factor against smoothed geometry
The climb factors in CLAUDE.md were fitted before `_smooth_profile` existed.
Re-derive them from the three FIT files with smoothing applied, and if they
shift, update CLAUDE.md and the defaults. Show old vs new.

---

## Tier 2: moderate effort, real gain

### 6. Storm motion vectors
Cell tracking currently reports current position and distance. Add velocity
estimation from successive radar scans and report time-to-arrival at the
hiker's projected position, not just present separation.

### 7. Hail, wind, precipitation
HRRR already provides these fields and the download is per-field, so the cost
is extraction and thresholds, not bandwidth. Add them to the hourly curve and
the report, with their own bands.

### 8. Snow level and freezing level
Same source. Needed for shoulder-season trips where the hazard is not
convective.

### 9. Route builder
`route_fetch.py`: pull trail geometry from OpenStreetMap via Overpass and the
USFS ArcGIS trails service, stitch segments by endpoint proximity, drape
elevations from the local DEM, and write indexed GPX into `routes/`. Include an
import mode that ingests downloaded GPX (Wikiloc, Gaia, CalTopo) or FIT exports
into the same store with a provenance tag of recorded vs drawn, because timing
projections should prefer recorded geometry. Note: Overpass was unavailable
when this was first attempted; handle mirror failover and degrade gracefully.

### 10. Static web view
Render the daily report and route map as a single static HTML page so output is
readable without a terminal. No server, no framework.

### 11. Automated post-trip verification
One command that takes a FIT file plus the route and start time used, and emits
the scored comparison (`fit_vs_plan_figure.py` output plus the numeric ledger)
without further arguments.

---

## Tier 3: larger

### 12. Ensemble forecasts
Replace single-run HRRR probability with a spread across ensemble members or
across successive cycles, so the report can show uncertainty rather than one
number.

### 13. Season-scale calibration
Current calibration rests on 67 hours and 3 events. Replay whole past monsoon
seasons in high-storm areas (southern Sierra, San Juans, Tetons) through the
existing hindcast and verification scripts, and refit `CAL_EXP` and the blend
discount on that. This is the change that makes the skill scores defensible.
The harness already exists: `glm_hourly.py`, `hindcast_curves.py`,
`verify_forecast.py`, `verify_figures.py`.

### 14. Optimal start time solver
Given a route and a forecast, compute the departure time minimising cumulative
exposure, subject to constraints (daylight finish, camp arrival before dark).
Report the exposure curve across candidate start times, not just the optimum.

### 15. Multi-party tracking
Several parties on different schedules against one forecast, each with its own
position-time curve and its own hazard profile.

---

## Tier 4: different hazard, same architecture

### 16. Canyon flash flood mode
Replace lightning with upstream basin rainfall as the hazard driver: delineate
the contributing basin above each point on a canyon route, integrate forecast
and observed precipitation over that basin, and estimate arrival timing.
Everything else in the pipeline (position-time conditioning, reports, inReach
delivery, verification) carries over unchanged.

---

## Standing requirements

- Any change to probability or hazard values must be checked against the
  regression anchors in CLAUDE.md and the anchors updated if they move.
- New thresholds must be stated in calibrated-P terms, not raw.
- Report every finding with numbers before and after.
- Do not add dependencies without noting them in CLAUDE.md.

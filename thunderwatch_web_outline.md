You are working in the ThunderWatch repository. It is a working set of Python command line tools for lightning nowcasting along hiking routes: HRRR and blended forecasts sampled at the hiker's projected position, GLM lightning observations, radar cell tracking, route timelines from Tobler's function with calibrated pace factors, DEM based pass and summit classification, water source lookup from NHD, relief maps from 3DEP and ETOPO, inReach delivery over Twilio, and a verification harness scored against FIT files and GLM archives. Read CLAUDE.md before anything else; it records the doctrine, calibration constants, and every bug already found and fixed. Do not re-derive those.

The goal across all phases is to turn these tools into an agentic web application without changing what the engine computes. Principles that hold in every phase:

- The engine is deterministic and the agent is not. Every number shown to a user (time, elevation, probability, distance, hazard) comes from engine code. The agent chooses which engine calls to make and explains results. It never invents or adjusts a value.
- Existing CLI scripts keep working throughout. They become thin wrappers over the package.
- Every phase ends with the regression checks in CLAUDE.md passing and with CLAUDE.md updated.
- No new external dependency without a note in CLAUDE.md and a graceful fallback if it is missing. rasterio and netCDF4 are already optional in this way.
- Elevations in meters, times in 24 hour format, no dashes in prose output.

## Phase 1: engine package and HTTP service

Refactor the pure functions out of the scripts into an importable package `thunderwatch/` with typed inputs and outputs and no argparse. Wrap it in a FastAPI service with endpoints for routes, trips, forecasts, hazard profiles, water sources, maps, FIT verification, and inReach delivery. Long running work (HRRR GRIB fetch, GLM archive reads, 3DEP tiles, water source queries) runs as background jobs with a job table; clients poll a job endpoint. SQLite for trips, routes, jobs, and verification records. File caches stay where they are. One Docker image. Static matplotlib maps served as PNG. This phase is detailed in a separate prompt.

## Phase 2: MCP tool server

Expose the service through an MCP server so Claude Code and Claude Desktop can drive it directly. Tools mirror the endpoints one for one: `create_trip`, `split_days`, `run_forecast`, `hazard_profile`, `find_water`, `render_map`, `send_inreach`, `score_fit`. Each tool description states what it returns and what it does not decide. This gives a working agent before any chat UI exists. Test by reproducing a known planning session end to end through MCP and confirming the numbers match the CLI.

## Phase 3: web UI

Browser frontend with a map panel (MapLibre GL with a terrain source; Leaflet acceptable to start), a timeline panel, and an agent chat panel. Map layers: route, projected hiker position, radar cells with motion vectors, GLM flashes with age, water sources with arrival times, classified crests, camps. Timeline shows hour by hour P and H with the hiker's position. Chat panel talks to the agent, which uses the phase 2 tools. Begin by rendering the phase 1 PNG maps; move to vector layers once the data endpoints return GeoJSON.

## Phase 4: scheduling, delivery, and on demand

Move the cron jobs into the service as scheduled jobs: daily forecast runs per trip, inReach delivery of onelines, on demand command polling from the device. Add a trip status page showing last run, last delivery, device route age, and the next scheduled action. Keep the existing scripts as the fallback path.

## Phase 5: verification and calibration loop

FIT upload scores the trip (plan versus recorded, factors, moving versus stopped) and stores results. Per user pace profiles derived from their own FIT history replace borrowed factors. Season scale replay of past storms through the hindcast harness refits the probability calibration. Expose skill scores on the trip page. This is the phase that distinguishes the product from a weather display.

## Phase 6: hardening for other users

Accounts, per user device routes and trips, rate limits on external fetches, request logging, a decision support disclaimer on every forecast view, and a liability review before any external user. Not before this point.

## Deliverables for each phase

A short DESIGN.md section for the phase, the code, tests for the engine functions touched, regression results against CLAUDE.md anchors, and an updated CLAUDE.md. Report numbers before and after any change to the pace or hazard model.

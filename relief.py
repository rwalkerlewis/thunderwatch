#!/usr/bin/env python3
"""Terrain and seafloor relief for map rendering.

Pulls ETOPO 2022 (15 arc-second, land and seafloor in one grid) from the
NOAA CoastWatch ERDDAP server and caches subsets on disk, then renders a
hillshaded basemap with land and bathymetry coloured separately, a
coastline at z=0, and depth contours. Used by route_map.py and
situation_map.py. Falls back to cached SRTM .hgt tiles for land detail
when they cover the box, since those are 1 arc-second.
"""
import hashlib
import math
import os
import urllib.request

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource, LinearSegmentedColormap

DEP = ("https://elevation.nationalmap.gov/arcgis/rest/services/"
       "3DEPElevation/ImageServer/exportImage")

ERDDAP = ("https://coastwatch.pfeg.noaa.gov/erddap/griddap/"
          "ETOPO_2022_v1_15s.nc?z%5B({lat0}):({lat1})%5D%5B({lon0}):({lon1})%5D")
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "relief")

LAND = LinearSegmentedColormap.from_list("land", [
    (0.00, "#7d9a6a"), (0.15, "#95a870"), (0.35, "#bfae82"),
    (0.60, "#d6c49c"), (0.85, "#ece2cf"), (1.00, "#faf7f0")])
SEA = LinearSegmentedColormap.from_list("sea", [
    (0.00, "#0b2d4d"), (0.35, "#14507f"), (0.65, "#2b7fb8"),
    (0.88, "#79bede"), (1.00, "#c6e6f2")])


def fetch_3dep(lat0, lat1, lon0, lon1, max_px=2000, timeout=180):
    """USGS 3DEP elevation for the box, at up to max_px per side.
    Source data is 1/3 arc-second (10 m) across CONUS and 1 m lidar in
    places, so this resolves far more than the 1 arc-second SRTM tiles
    and is preferred wherever it covers the area. Land only: no
    bathymetry, so coastal boxes still need ETOPO. Returns (Z, extent)
    with Z's first row at the NORTH edge, or (None, None)."""
    try:
        import rasterio
    except Exception:
        return None, None
    import urllib.parse
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"dep,{lat0:.4f},{lat1:.4f},{lon0:.4f},{lon1:.4f},"
                      f"{max_px}".encode()).hexdigest()[:16]
    path = os.path.join(CACHE, f"dep_{key}.tif")
    if not os.path.exists(path):
        aspect = ((lon1 - lon0) * math.cos(math.radians((lat0 + lat1) / 2))
                  / max(lat1 - lat0, 1e-9))
        if aspect >= 1:
            nx, ny = max_px, max(64, int(max_px / aspect))
        else:
            ny, nx = max_px, max(64, int(max_px * aspect))
        p = {"bbox": f"{lon0},{lat0},{lon1},{lat1}", "bboxSR": "4326",
             "imageSR": "4326", "size": f"{nx},{ny}", "format": "tiff",
             "pixelType": "F32", "f": "image",
             "interpolation": "RSP_BilinearInterpolation"}
        try:
            data = urllib.request.urlopen(
                DEP + "?" + urllib.parse.urlencode(p), timeout=timeout).read()
        except Exception:
            return None, None
        if len(data) < 1000:
            return None, None
        with open(path, "wb") as f:
            f.write(data)
    try:
        with rasterio.open(path) as ds:
            Z = ds.read(1).astype(float)
            b = ds.bounds
    except Exception:
        return None, None
    Z[Z < -1e4] = np.nan
    if np.all(np.isnan(Z)):
        return None, None
    return Z, [b.left, b.right, b.bottom, b.top]


def fetch_relief(lat0, lat1, lon0, lon1, timeout=120):
    """Return (Z, extent) for the box, or (None, None) on failure.
    Z is metres, positive up, NaN-free; extent is [lon0, lon1, lat0, lat1]
    with Z's first row at the NORTH edge."""
    import netCDF4
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{lat0:.4f},{lat1:.4f},{lon0:.4f},{lon1:.4f}"
                      .encode()).hexdigest()[:16]
    path = os.path.join(CACHE, f"etopo_{key}.nc")
    if not os.path.exists(path):
        url = ERDDAP.format(lat0=lat0, lat1=lat1, lon0=lon0, lon1=lon1)
        try:
            data = urllib.request.urlopen(url, timeout=timeout).read()
        except Exception:
            return None, None
        with open(path, "wb") as f:
            f.write(data)
    try:
        nc = netCDF4.Dataset(path)
        zname = next(k for k in nc.variables
                     if k not in ("latitude", "longitude", "lat", "lon"))
        lats = nc.variables["latitude"][:]
        lons = nc.variables["longitude"][:]
        Z = np.array(nc.variables[zname][:], dtype=float)
    except Exception:
        return None, None
    if lats[0] < lats[-1]:          # ERDDAP returns south-up; flip
        Z = Z[::-1, :]
        lats = lats[::-1]
    return Z, [float(lons.min()), float(lons.max()),
               float(lats.min()), float(lats.max())]


def draw_relief(ax, lat0, lat1, lon0, lon1, vert_exag=None,
                depth_contours=(-2000, -1000, -500, -200, -100, -50),
                land_contours=None, srtm_loader=None, prefer_3dep=True,
                max_3dep_km=60.0, max_px=2000):
    """Draw a hillshaded land + bathymetry basemap on ax. Returns the
    grid used, or None if no relief source was reachable."""
    Z = ext = None
    span_km_probe = (lat1 - lat0) * 111.195
    if prefer_3dep and span_km_probe <= max_3dep_km:
        Z, ext = fetch_3dep(lat0, lat1, lon0, lon1, max_px=max_px)
        if Z is not None and np.count_nonzero(np.isnan(Z)) > 0.35 * Z.size:
            Z = ext = None      # mostly ocean or outside coverage
    if Z is None and srtm_loader is not None:
        Z, ext = srtm_loader(lat0, lat1, lon0, lon1)
        if Z is not None and np.nanmin(Z) >= 0 and (
                np.count_nonzero(np.isnan(Z)) > 0.02 * Z.size):
            Z = ext = None          # SRTM has voids over water; use ETOPO
    if Z is None:
        Z, ext = fetch_relief(lat0, lat1, lon0, lon1)
    if Z is None:
        return None
    Z = np.nan_to_num(Z, nan=0.0)

    span_km = (lat1 - lat0) * 111.195
    # cell size in metres, from the grid actually in hand (SRTM ~30 m,
    # ETOPO 15s ~450 m); hillshade contrast is wrong if this is assumed
    dy_m = (ext[3] - ext[2]) * 111.195 * 1000.0 / max(Z.shape[0] - 1, 1)
    dx_m = ((ext[1] - ext[0]) * 111.195
            * math.cos(math.radians((lat0 + lat1) / 2))
            * 1000.0 / max(Z.shape[1] - 1, 1))
    if vert_exag is None:
        # fine grids (metres per cell) need less exaggeration than coarse
        # ones to read the same; scale on cell size, floor on map span
        vert_exag = max(0.8, min(3.0, 0.18 * max(dx_m, dy_m)))
    ls = LightSource(azdeg=315, altdeg=45)

    # One combined colormap: sea ramp below 0, land ramp above, joined at
    # the shoreline. Shading two masked arrays separately renders NaN as
    # black regardless of alpha, so the whole grid is shaded at once.
    zmin, zmax = float(np.nanmin(Z)), float(np.nanmax(Z))
    # Below-sea-level LAND (Death Valley, Salton Sink) must not render as
    # ocean. Ocean floor near any coast drops well past -150 m; inland
    # depressions do not. If nothing in the frame is deeper than that,
    # treat the whole grid as land and put the colour boundary below it.
    inland = zmin > -150.0
    sea_level = zmin - 1.0 if inland else 0.0
    zmin = min(zmin, sea_level - 1.0)
    zmax = max(zmax, sea_level + 1.0)
    frac = (sea_level - zmin) / (zmax - zmin)
    stops = []
    for i in range(64):
        t = i / 63.0
        stops.append((t * frac, SEA(t)))
    for i in range(64):
        t = i / 63.0
        stops.append((frac + t * (1 - frac), LAND(t)))
    stops[0] = (0.0, stops[0][1])
    stops[-1] = (1.0, stops[-1][1])
    combo = LinearSegmentedColormap.from_list("combo", stops)
    rgb = ls.shade(Z, cmap=combo, blend_mode="soft", vert_exag=vert_exag,
                   dx=dx_m, dy=dy_m, vmin=zmin, vmax=zmax)
    ax.imshow(rgb, extent=ext, origin="upper", interpolation="bilinear",
              zorder=1)

    X = np.linspace(ext[0], ext[1], Z.shape[1])
    Y = np.linspace(ext[3], ext[2], Z.shape[0])
    levels = [] if inland else [d for d in depth_contours
                                if d > np.nanmin(Z)]
    if levels:
        cs = ax.contour(X, Y, Z, levels=sorted(levels), colors="#0d3b5c",
                        linewidths=0.5, alpha=0.55, zorder=2)
        ax.clabel(cs, fontsize=6, fmt="%d m", inline=True)
    if land_contours is None:
        top = float(np.nanmax(Z))
        # contour interval scales with map span, not just elevation: a
        # 10 km alpine frame supports 40 m lines, a 200 km frame does not
        if span_km <= 15:
            step = 40
        elif span_km <= 40:
            step = 100
        elif top > 1500:
            step = 200
        else:
            step = 100
        base = max(0.0, float(np.nanmin(Z)))
        land_contours = np.arange(math.floor(base / step) * step + step,
                                  max(top, step) + step, step)
    lc = [c for c in land_contours if c < np.nanmax(Z)]
    if lc:
        major = [c for c in lc if c % (5 * (lc[1] - lc[0]
                                            if len(lc) > 1 else 100)) == 0]
        ax.contour(X, Y, Z, levels=lc, colors="k", linewidths=0.25,
                   alpha=0.22, zorder=2)
        if major:
            cs2 = ax.contour(X, Y, Z, levels=major, colors="k",
                             linewidths=0.6, alpha=0.4, zorder=2)
            ax.clabel(cs2, fontsize=6, fmt="%d", inline=True)
    if not inland:
        ax.contour(X, Y, Z, levels=[0], colors="k", linewidths=1.1,
                   zorder=3)
    return Z

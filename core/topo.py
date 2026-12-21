# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Topografia para o 3D: superfície gerada pelas cotas dos collars ou recortada de um MDE importado.

- from_collars(): interpola Z dos collars (inverso da distância com vizinhos, suave) numa grade que cobre os
  furos com margem e grava um GeoTIFF no CRS do projeto – serve para o visualizador e para o terreno da Vista 3D.
- from_dem(): reprojeta e recorta o MDE para a caixa dos furos (com margem), no CRS do projeto.
- grid_for_scene(): lê o GeoTIFF numa grade leve (até ~90×90 nós) para o visualizador HTML.
"""
from .i18n import tr_
import math
import os

from osgeo import gdal, ogr, osr

NODATA = -99999.0


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def collar_points(gpkg):
    """[(x, y, z)] dos collars com cota (no CRS do projeto)."""
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("collar") if ds else None
    out = []
    if lyr is None:
        return out
    for f in lyr:
        g = f.GetGeometryRef()
        z = f.GetField("z") if lyr.GetLayerDefn().GetFieldIndex("z") >= 0 else None
        if g is None:
            continue
        if z is None and g.GetCoordinateDimension() == 3:
            z = g.GetZ()
        if z is None:
            continue
        out.append((g.GetX(), g.GetY(), float(z)))
    return out


def extent(points, margin=0.25, min_size=200.0):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    m = max(max(w, h) * margin, min_size / 2)
    return (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)


def from_collars(gpkg, out_tif, epsg, cell=None, margin=0.25):
    """Superfície pelas cotas dos collars. Retorna (caminho, nº de collars usados)."""
    pts = collar_points(gpkg)
    if len(pts) < 1:
        raise ValueError(tr_("nenhum collar com cota (Z) no banco"))
    x0, y0, x1, y1 = extent(pts, margin)
    size = max(x1 - x0, y1 - y0)
    cell = cell or max(5.0, round(size / 150.0, 0))
    nx, ny = max(2, int(math.ceil((x1 - x0) / cell))), max(2, int(math.ceil((y1 - y0) / cell)))
    os.makedirs(os.path.dirname(out_tif) or ".", exist_ok=True)
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(out_tif, nx, ny, 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE"])
    ds.SetGeoTransform((x0, cell, 0, y1, 0, -cell))
    ds.SetProjection(_srs(epsg).ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(NODATA)
    # inverso da distância ao quadrado, com suavização (evita "picos" em cada collar) e os 12 mais próximos
    rows = _idw(pts, x0, y1, cell, nx, ny, smooth=cell * 2, k=min(12, len(pts)))
    import struct
    for j, row in enumerate(rows):
        band.WriteRaster(0, j, nx, 1, struct.pack(f"{nx}f", *row), buf_type=gdal.GDT_Float32)
    band.FlushCache()
    ds = None
    return out_tif, len(pts)


def _idw(pts, x0, y1, cell, nx, ny, smooth, k):
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        P = np.array(pts, dtype=float)
        xs = x0 + (np.arange(nx) + 0.5) * cell
        out = []
        for j in range(ny):
            yc = y1 - (j + 0.5) * cell
            d2 = (xs[:, None] - P[None, :, 0]) ** 2 + (yc - P[None, :, 1]) ** 2
            if k < len(pts):
                idx = np.argpartition(d2, k - 1, axis=1)[:, :k]
                d2 = np.take_along_axis(d2, idx, axis=1)
                zz = P[idx, 2]
            else:
                zz = np.broadcast_to(P[:, 2], d2.shape)
            w = 1.0 / (d2 + smooth * smooth)
            out.append(((w * zz).sum(axis=1) / w.sum(axis=1)).tolist())
        return out
    out = []
    for j in range(ny):
        yc = y1 - (j + 0.5) * cell
        row = []
        for i in range(nx):
            xc = x0 + (i + 0.5) * cell
            d = sorted(((xc - px) ** 2 + (yc - py) ** 2, pz) for px, py, pz in pts)[:k]
            ws = [1.0 / (dd + smooth * smooth) for dd, _ in d]
            row.append(sum(w * z for w, (_, z) in zip(ws, d)) / sum(ws))
        out.append(row)
    return out


def from_dem(dem_path, out_tif, epsg, bounds, max_cells=600):
    """Recorta e reprojeta o MDE para a caixa `bounds` (xmin, ymin, xmax, ymax) no CRS do projeto."""
    src = gdal.Open(dem_path)
    if src is None:
        raise ValueError(tr_("não foi possível abrir o MDE: {0}").format(dem_path))
    x0, y0, x1, y1 = bounds
    res = max(x1 - x0, y1 - y0) / max_cells
    gt = src.GetGeoTransform()
    try:                                     # não reamostra mais fino que o próprio MDE
        s = osr.SpatialReference(wkt=src.GetProjection())
        if s.IsProjected():
            res = max(res, abs(gt[1]))
    except (RuntimeError, TypeError):
        pass
    os.makedirs(os.path.dirname(out_tif) or ".", exist_ok=True)
    out = gdal.Warp(out_tif, src, dstSRS=f"EPSG:{int(epsg)}", outputBounds=(x0, y0, x1, y1),
                    xRes=res, yRes=res, resampleAlg="bilinear", dstNodata=NODATA,
                    creationOptions=["COMPRESS=DEFLATE"])
    if out is None:
        raise ValueError(tr_("o MDE não cobre a área dos furos ou não pôde ser reprojetado"))
    band = out.GetRasterBand(1)
    stats = band.ComputeRasterMinMax(False) if band else None
    out = None
    if not stats or stats[0] == NODATA:
        raise ValueError(tr_("o MDE não cobre a área dos furos"))
    return out_tif


def grid_for_scene(tif, origin, max_nodes=90):
    """Grade leve para o HTML: {'x0','y0','dx','dy','nx','ny','z':[...], 'zr':[min,max]} relativa à origem."""
    ds = gdal.Open(tif)
    if ds is None:
        return None
    gt = ds.GetGeoTransform()
    w, h = ds.RasterXSize, ds.RasterYSize
    step = max(1, int(math.ceil(max(w, h) / float(max_nodes))))
    nx, ny = max(2, w // step), max(2, h // step)
    band = ds.GetRasterBand(1)
    nd = band.GetNoDataValue()
    arr = band.ReadRaster(0, 0, w, h, nx, ny, buf_type=gdal.GDT_Float32,
                          resample_alg=gdal.GRIORA_Average if hasattr(gdal, "GRIORA_Average") else 0)
    import struct
    vals = list(struct.unpack(f"{nx * ny}f", arr))
    z = [None if (nd is not None and abs(v - nd) < 1e-3) or v != v or v <= NODATA + 1 else round(v, 1)
         for v in vals]
    good = [v for v in z if v is not None]
    if not good:
        return None
    dx, dy = gt[1] * w / nx, gt[5] * h / ny
    return {"x0": round(gt[0] + dx / 2 - origin[0], 2), "y0": round(gt[3] + dy / 2 - origin[1], 2),
            "dx": round(dx, 3), "dy": round(dy, 3), "nx": nx, "ny": ny, "z": z,
            "zr": [min(good), max(good)], "source": os.path.basename(tif)}


def holes_bounds(scene, margin=0.25):
    """Caixa dos furos (coordenadas reais) para recortar o MDE."""
    ox, oy = scene["origin"]
    pts = [(p[0] + ox, p[1] + oy, 0) for h in scene["holes"] for p in h["pts"]]
    return extent(pts, margin)

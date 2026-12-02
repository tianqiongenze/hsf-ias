"""HSF rs 输入适配器。

SAMPLE JSON remains the current registered-API data path. ``geotiff_bands`` is a
separate offline/controlled rehearsal adapter for R-30: it reads an authorized local
B04/B08 pair, checks grid/CRS/scale, transforms WGS84 parcel rings into raster CRS,
crops to the parcel AOI, and returns in-memory arrays plus exact pixel masks.
It does NOT upload/store the source asset or enable live API ingestion. Production
activation remains blocked until ADR-HSF-031 storage/retention/licensing/CRS gates pass.
"""
from __future__ import annotations

import os

MAX_PIXELS = 262144      # AOI-cropped in-memory rehearsal bound (~26.2 km² at 10m)
MIN_PIXELS = 2           # 至少 2 像元（1×2 起可算 NDVI）
WGS84 = "EPSG:4326"


class IngestError(ValueError):
    """输入适配失败（登记请求 400 INVALID_ARGUMENT 的唯一来源）。"""


def json_bands(body: dict) -> dict:
    """SAMPLE 适配器：登记请求体 → 统一 scene 字典（矩阵行列一致性与规模校验）。"""
    try:
        scene_code = str(body["sceneCode"])
        acquired_at = str(body["acquiredAt"])
        bands = body["bands"]
        red = bands["red"]
        nir = bands["nir"]
    except KeyError as e:
        raise IngestError(f"缺少必填字段：{e}") from None
    if not (isinstance(red, list) and isinstance(nir, list) and red and nir):
        raise IngestError("波段矩阵为空")
    h = len(red)
    w = len(red[0])
    if not (len(nir) == h and all(len(r) == w for r in red)
            and all(len(n) == w for n in nir)):
        raise IngestError("波段矩阵行列不一致")
    if not MIN_PIXELS <= w * h <= MAX_PIXELS:
        raise IngestError(f"栅格规模超界（{MIN_PIXELS}~{MAX_PIXELS} 像元）")
    try:
        cell = float(body.get("cellSizeM") or 10.0)
    except (TypeError, ValueError):
        raise IngestError("cellSizeM 非法（须为数字，米/像元）") from None
    return {"sceneCode": scene_code, "source": str(body.get("source") or "SAMPLE"),
            "acquiredAt": acquired_at, "bands": {"red": red, "nir": nir},
            "width": w, "height": h, "cellSizeM": cell}


def _parcel_geometries(parcels: list[dict], src_crs) -> dict[str, dict]:
    """Convert existing land parcel rings (WGS84 GeoJSON coordinate order) to raster CRS."""
    try:
        from rasterio.warp import transform_geom
    except ImportError as e:  # pragma: no cover - depends on optional geospatial runtime
        raise IngestError("R-30 rehearsal requires the pinned rasterio dependency") from e
    result = {}
    for parcel in parcels:
        rings = parcel.get("rings") or []
        if not rings:
            continue
        geometry = {"type": "Polygon", "coordinates": rings}
        try:
            result[str(parcel["code"])] = transform_geom(
                WGS84, src_crs, geometry, antimeridian_cutting=False, precision=9)
        except Exception as e:
            raise IngestError(f"地块 {parcel.get('code')} 几何不能转换到影像 CRS: {type(e).__name__}") from e
    if not result:
        raise IngestError("AOI 中没有可用地块几何")
    return result


def geotiff_bands(scene_code: str, red_path: str, nir_path: str, parcels: list[dict], *,
                  red_scale: float, nir_scale: float,
                  qa_mask_path: str | None = None, max_pixels: int = MAX_PIXELS) -> dict:
    """Read an authorized local red/NIR pair into a georeferenced, AOI-cropped scene.

    Paths are local files only; no URL fetching or upload endpoint is provided. The
    caller must source ``red_scale``/``nir_scale`` from the product metadata (e.g.
    Sentinel-2 BOA quantification/offset) rather than guessing. Optional QA mask must
    share the exact source grid and use nonzero=invalid. Parcel geometries are RFC7946
    WGS84 GeoJSON ``rings`` as returned by the current land repository.

    Returns NumPy arrays, per-parcel center-of-pixel masks and a common valid-pixel
    mask. This helper is suitable for the offline rehearsal only; never pass its arrays
    into ``repo.insert_scene`` (which persists JSON matrices) for production assets.
    """
    try:
        import math
        import numpy as np
        import rasterio
        from rasterio.features import geometry_mask
        from rasterio.mask import mask as rio_mask
    except ImportError as e:  # pragma: no cover - depends on optional geospatial runtime
        raise IngestError("R-30 rehearsal requires the pinned rasterio dependency") from e

    for name, value in (("red_scale", red_scale), ("nir_scale", nir_scale)):
        if not math.isfinite(float(value)) or float(value) <= 0:
            raise IngestError(f"{name} must be a finite positive product scale")
    for path in (red_path, nir_path, qa_mask_path):
        if path is None:
            continue
        if not os.path.isabs(path) or not os.path.isfile(path):
            raise IngestError("影像/QA 输入必须是存在的本地绝对文件路径")

    try:
        with rasterio.open(red_path) as red_src, rasterio.open(nir_path) as nir_src:
            if red_src.crs is None or nir_src.crs is None:
                raise IngestError("B04/B08 必须包含 CRS 元数据")
            if (red_src.crs != nir_src.crs or red_src.transform != nir_src.transform
                    or red_src.width != nir_src.width or red_src.height != nir_src.height):
                raise IngestError("B04/B08 必须在同一 CRS、transform、宽高网格；不得隐式重采样")
            if red_src.count < 1 or nir_src.count < 1:
                raise IngestError("B04/B08 raster 无 band")

            geometries = _parcel_geometries(parcels, red_src.crs)
            shapes = list(geometries.values())
            red_crop, out_transform = rio_mask(red_src, shapes, crop=True,
                                               indexes=1, filled=False, all_touched=False)
            nir_crop, nir_transform = rio_mask(nir_src, shapes, crop=True,
                                               indexes=1, filled=False, all_touched=False)
            if out_transform != nir_transform or red_crop.shape != nir_crop.shape:
                raise IngestError("AOI 裁剪后 B04/B08 网格不一致")

            red_raw = np.ma.asarray(red_crop, dtype=np.float32)
            nir_raw = np.ma.asarray(nir_crop, dtype=np.float32)
            red = (red_raw.filled(np.nan) * float(red_scale)).astype(np.float32)
            nir = (nir_raw.filled(np.nan) * float(nir_scale)).astype(np.float32)
            valid = (~np.ma.getmaskarray(red_raw) & ~np.ma.getmaskarray(nir_raw)
                     & np.isfinite(red) & np.isfinite(nir))
            if qa_mask_path:
                with rasterio.open(qa_mask_path) as qa_src:
                    if qa_src.crs is None:
                        raise IngestError("QA mask 必须包含 CRS 元数据")
                    if (qa_src.crs != red_src.crs or qa_src.transform != red_src.transform
                            or qa_src.width != red_src.width or qa_src.height != red_src.height):
                        raise IngestError("QA mask 必须与 B04/B08 共网格；请先显式重投影")
                    qa_crop, qa_transform = rio_mask(qa_src, shapes, crop=True,
                                                     indexes=1, filled=False, all_touched=False)
                    if qa_transform != out_transform or qa_crop.shape != red.shape:
                        raise IngestError("QA AOI 裁剪网格与 B04/B08 不一致")
                    qa = np.ma.asarray(qa_crop)
                    valid &= ~np.ma.getmaskarray(qa) & (qa.filled(1) == 0)

            height, width = red.shape
            if not MIN_PIXELS <= width * height <= min(int(max_pixels), MAX_PIXELS):
                raise IngestError(f"裁剪后 AOI 栅格规模超界（{MIN_PIXELS}~{min(int(max_pixels), MAX_PIXELS)} 像元）")

            parcel_masks = {}
            for code, geometry in geometries.items():
                mask = geometry_mask([geometry], out_shape=(height, width), transform=out_transform,
                                     all_touched=False, invert=True)
                mask &= valid
                if mask.any():
                    parcel_masks[code] = mask
            if not parcel_masks:
                raise IngestError("AOI 地块内没有有效影像像元")
            valid &= np.logical_or.reduce(list(parcel_masks.values()))
            return {"sceneCode": str(scene_code), "source": "SENTINEL", "crs": red_src.crs.to_string(),
                    "transform": tuple(out_transform), "width": int(width), "height": int(height),
                    "cellSizeM": float(abs(out_transform.a)),
                    "bands": {"red": red, "nir": nir}, "valid_mask": valid,
                    "parcel_masks": parcel_masks,
                    "metadata": {"red_path": os.path.basename(red_path),
                                 "nir_path": os.path.basename(nir_path),
                                 "qa_mask_path": os.path.basename(qa_mask_path) if qa_mask_path else None,
                                 "red_scale": float(red_scale), "nir_scale": float(nir_scale),
                                 "valid_pixels": int(valid.sum()), "aoi_pixels": int(width * height)}}
    except IngestError:
        raise
    except Exception as e:
        raise IngestError(f"GeoTIFF read/crop failed: {type(e).__name__}") from e

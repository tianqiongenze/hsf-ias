"""R-30 controlled GeoTIFF ingest tests using synthetic local rasters only."""
import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin
from rasterio.warp import transform

from app import ingest, ndvi, rehearsal


def _write_band(path, array, transform_, crs="EPSG:32648"):
    profile = {"driver": "GTiff", "height": array.shape[0], "width": array.shape[1],
               "count": 1, "dtype": array.dtype, "crs": crs, "transform": transform_}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(array, 1)


def _parcel_half_tile(code="L5306000001"):
    points = [(500000, 1000), (500040, 1000), (500040, 920),
              (500000, 920), (500000, 1000)]
    xs, ys = transform("EPSG:32648", "EPSG:4326",
                       [p[0] for p in points], [p[1] for p in points])
    ring = [[x, y] for x, y in zip(xs, ys)]
    return {"code": code, "rings": [ring]}


def test_geotiff_pair_uses_crs_aware_parcel_mask_and_qa(tmp_path):
    affine = from_origin(500000, 1000, 10, 10)
    red = np.full((8, 8), 1000, dtype=np.uint16)
    nir = np.full((8, 8), 4000, dtype=np.uint16)
    qa = np.zeros((8, 8), dtype=np.uint8)
    qa[0, 0] = 1
    red_path, nir_path, qa_path = (tmp_path / "B04.tif", tmp_path / "B08.tif", tmp_path / "QA.tif")
    _write_band(red_path, red, affine)
    _write_band(nir_path, nir, affine)
    _write_band(qa_path, qa, affine)

    scene = ingest.geotiff_bands("R30-SYNTHETIC", str(red_path), str(nir_path),
                                 [_parcel_half_tile()], red_scale=0.0001,
                                 nir_scale=0.0001, qa_mask_path=str(qa_path))
    report = rehearsal.validate_scene(scene)
    interpreted = ndvi.process(scene, [_parcel_half_tile()])

    assert scene["crs"] == "EPSG:32648"
    assert report["width"] == 4 and report["height"] == 8
    assert report["ndvi_valid"] == 31
    assert report["valid_fraction"] < 1.0
    assert interpreted["vigors"][0]["parcel_code"] == "L5306000001"
    assert interpreted["vigors"][0]["pixel_count"] == 31
    assert abs(interpreted["vigors"][0]["ndvi_mean"] - 0.6) < 0.001


def test_geotiff_ingest_rejects_misaligned_bands(tmp_path):
    affine = from_origin(500000, 1000, 10, 10)
    red_path, nir_path = tmp_path / "B04.tif", tmp_path / "B08.tif"
    _write_band(red_path, np.ones((8, 8), dtype=np.uint16), affine)
    _write_band(nir_path, np.ones((8, 8), dtype=np.uint16), from_origin(500010, 1000, 10, 10))
    with pytest.raises(ingest.IngestError, match="同一 CRS、transform"):
        ingest.geotiff_bands("bad-grid", str(red_path), str(nir_path),
                             [_parcel_half_tile()], red_scale=0.0001, nir_scale=0.0001)


def test_geotiff_ingest_requires_explicit_reflectance_scale(tmp_path):
    affine = from_origin(500000, 1000, 10, 10)
    red_path, nir_path = tmp_path / "B04.tif", tmp_path / "B08.tif"
    _write_band(red_path, np.ones((8, 8), dtype=np.uint16), affine)
    _write_band(nir_path, np.ones((8, 8), dtype=np.uint16), affine)
    with pytest.raises(ingest.IngestError, match="red_scale"):
        ingest.geotiff_bands("no-scale", str(red_path), str(nir_path),
                             [_parcel_half_tile()], red_scale=0, nir_scale=0.0001)


def test_geotiff_ingest_rejects_non_absolute_paths():
    with pytest.raises(ingest.IngestError, match="本地绝对文件路径"):
        ingest.geotiff_bands("relative", "B04.tif", "B08.tif", [_parcel_half_tile()],
                             red_scale=0.0001, nir_scale=0.0001)

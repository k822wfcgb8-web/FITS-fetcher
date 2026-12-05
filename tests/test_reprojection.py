"""Reprojection of a colour set onto its finest image's grid (REQ-24, REQ-29, REQ-105 to REQ-110)."""
import numpy as np
from astropy.io import fits

from fakes import DEC, RA, wcs_header
from fits_fetcher.masks import mask_path, write_mask
from fits_fetcher.reprojection import (SUBFOLDER, _resample, choose_reference, reproject_folder, same_grid,
                                       set_images)


def save_image(path, data, scale, exptime=100.0, ra=RA, dec=DEC, mask=None):
    h = wcs_header(data.shape[1], data.shape[0], scale, ra, dec)
    h["FFVER"] = "test"
    h["EXPTIME"] = exptime
    h["FILTER"] = path.stem
    h["FFREPROJ"] = False
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.PrimaryHDU(data.astype(np.float32), h).writeto(path, overwrite=True)
    if mask is not None:
        write_mask(mask_path(path), mask, h, path.name, [])
    return path


def test_reference_is_finest_then_centre_then_deepest(tmp_path):
    a = save_image(tmp_path / "a.fits", np.ones((20, 20)), 0.3)
    b = save_image(tmp_path / "b.fits", np.ones((20, 20)), 0.1, exptime=50)
    c = save_image(tmp_path / "c.fits", np.ones((20, 20)), 0.1, exptime=500)
    far = save_image(tmp_path / "d.fits", np.ones((20, 20)), 0.1, exptime=9000, ra=RA + 0.1)
    headers = {p: fits.getheader(p) for p in (a, b, c, far)}
    assert choose_reference(headers, RA, DEC) == c      # finest; of those, holding the centre; then deepest
    del headers[c]
    assert choose_reference(headers, RA, DEC) == b


def test_set_images_skips_masks_and_foreign_files(tmp_path):
    img = save_image(tmp_path / "F1.fits", np.ones((10, 10)), 1.0, mask=np.ones((10, 10), bool))
    fits.PrimaryHDU(np.ones((5, 5), np.float32)).writeto(tmp_path / "someone_else.fits")
    (tmp_path / "x.partial.fits").write_bytes(b"")
    assert set_images(tmp_path) == [img]


def test_coarse_image_resampled_onto_fine_grid(tmp_path):
    fine = save_image(tmp_path / "F814W.fits", np.full((90, 90), 2.0), 0.1)
    coarse_data = np.full((40, 40), 5.0)
    coarse_data[:, :10] = 0  # blank strip: must never be blended into the data
    coarse = save_image(tmp_path / "F435W.fits", coarse_data, 0.4)
    report = reproject_folder(tmp_path, RA, DEC, data_mask=False)
    assert report.state == "done" and report.reference == "F814W.fits"
    out_c, out_f = tmp_path / SUBFOLDER / "F435W.fits", tmp_path / SUBFOLDER / "F814W.fits"
    with fits.open(out_c) as h:
        data, hdr = h[0].data, h[0].header
    assert data.shape == (90, 90)
    assert set(np.unique(data)) <= {0.0, 5.0}           # constant stays constant; blanks stay 0, nothing in between
    assert (data == 5.0).sum() > 0.5 * data.size
    assert hdr["FFREPROJ"] is True and hdr["FFREPGRD"] == "F814W.fits" and hdr["FFREPMTH"] == "bilinear"
    assert same_grid(hdr, fits.getheader(fine))
    assert np.array_equal(fits.getdata(out_f), fits.getdata(fine))  # the target image is copied, not resampled
    assert fits.getheader(coarse)["FFREPROJ"] is False             # originals untouched (REQ-105)
    assert np.array_equal(fits.getdata(coarse), coarse_data.astype(np.float32))


def test_resampling_is_linear(tmp_path):
    rng = np.random.default_rng(1)
    img = rng.normal(100, 10, (40, 40)).astype(np.float32)
    src = wcs_header(40, 40, 0.37, RA + 1e-4, DEC)
    src.update(NAXIS=2, NAXIS1=40, NAXIS2=40)
    ref = wcs_header(70, 70, 0.2)
    ref.update(NAXIS=2, NAXIS1=70, NAXIS2=70)
    a, b = _resample(img, src, ref), _resample(3 * img + 7, src, ref)
    ok = np.isfinite(a)
    assert ok.sum() > 1000
    np.testing.assert_allclose(b[ok], 3 * a[ok] + 7, rtol=1e-5)


def test_data_mask_keeps_real_zeros_and_new_masks_are_written(tmp_path):
    save_image(tmp_path / "fine.fits", np.full((60, 60), 1.0), 0.1)
    data = np.full((30, 30), 4.0)
    data[10:20, 10:20] = 0.0                             # genuine zero sky, marked as data by the mask
    mask = np.ones((30, 30), bool)
    save_image(tmp_path / "coarse.fits", data, 0.25, mask=mask)
    report = reproject_folder(tmp_path, RA, DEC, data_mask=True)
    assert report.state == "done"
    out = tmp_path / SUBFOLDER
    m = fits.getdata(mask_path(out / "coarse.fits"))
    assert m.shape == (60, 60) and (m == 255).all()      # every target pixel has data: the zeros counted as data
    assert (out / "Grid_reprojected_mask.fits").exists()  # REQ-103 for the reprojected set


def test_too_few_images(tmp_path):
    save_image(tmp_path / "only.fits", np.ones((10, 10)), 1.0)
    report = reproject_folder(tmp_path, RA, DEC, data_mask=False)
    assert report.state == "skipped" and not (tmp_path / SUBFOLDER).exists()


def test_cancel_stops_between_images(tmp_path):
    save_image(tmp_path / "a.fits", np.ones((10, 10)), 1.0)
    save_image(tmp_path / "b.fits", np.ones((10, 10)), 2.0)
    assert reproject_folder(tmp_path, RA, DEC, False, cancelled=lambda: True).state == "cancelled"

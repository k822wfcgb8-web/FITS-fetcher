"""Reprojection of a colour set onto one pixel grid (REQ-24, REQ-29, REQ-105 to REQ-110).

Runs once a download has finished, for each set folder it saved into (REQ-108):
- The target grid is the finest-resolution image's own grid and size (REQ-29, REQ-106). Ties go to the image
  holding the object's centre, then the deepest.
- Every image in the set folder is resampled onto it by bilinear interpolation (`reproject_interp`) and saved
  under the same name in `<set>/Reprojected/` (REQ-105, REQ-107). The originals are kept as they are.
- Images already on the target grid are copied, not resampled.
- Blank pixels come from the image's data mask when it has one, else exact zeros count as blank (REQ-108), and are
  NaN while resampling, so they are never interpolated into data. NaN becomes 0 again last (REQ-22).
- Values stay per pixel; nothing is rescaled for the change in pixel area. Interpolation is linear in the data,
  so linearity is kept.
- Planet and moon sets are not reprojected (REQ-109): the WCS lines up the stars, not the moving body.
"""
from __future__ import annotations

import hashlib
import logging
import textwrap
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS, FITSFixedWarning

from fits_fetcher.masks import MASK_SUFFIX, combine_grid, mask_path, pixel_scale_arcsec, write_mask
from fits_fetcher.processing import ProcessingError, Result, save

log = logging.getLogger(__name__)

SUBFOLDER = "Reprojected"
METHOD = "bilinear"
SCALE_TIE = 0.01        # pixel scales within 1% count as equally fine
SAME_GRID_PX = 0.01     # images whose WCS agree to this many pixels at every corner share the target grid
GRID_NAME = "reprojected"


@dataclass
class SetReport:
    folder: str
    state: str = "skipped"  # done | skipped | failed | cancelled
    message: str = ""
    reference: str = ""
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"set": Path(self.folder).name, "state": self.state, "message": self.message,
                "reference": self.reference, "files": self.files}


def _wcs(header: fits.Header) -> WCS:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        return WCS(header).celestial


def set_images(folder: Path) -> list[Path]:
    """The FITS-fetcher images saved in a set folder: not masks, grid masks or unfinished files."""
    out = []
    for p in sorted(folder.glob("*.fits")):
        if p.name.endswith(MASK_SUFFIX) or p.name.endswith(".partial.fits") or p.name.startswith("Grid_"):
            continue
        try:
            h = fits.getheader(p)
        except (OSError, ValueError):
            continue
        if h.get("NAXIS") == 2 and "FFVER" in h:
            out.append(p)
    return out


def _contains(header: fits.Header, ra: float, dec: float) -> bool:
    try:
        x, y = _wcs(header).all_world2pix([[ra, dec]], 0)[0]
    except Exception:
        return False
    return bool(np.isfinite(x) and np.isfinite(y) and -0.5 <= x < header["NAXIS1"] - 0.5
                and -0.5 <= y < header["NAXIS2"] - 0.5)


def choose_reference(headers: dict[Path, fits.Header], ra: float | None, dec: float | None) -> Path:
    """REQ-29, REQ-106: the finest pixel scale; ties to the image holding the object's centre, then the deepest."""
    scales = {p: pixel_scale_arcsec(h) for p, h in headers.items()}
    finest = min(scales.values())
    tied = [p for p in headers if scales[p] <= finest * (1 + SCALE_TIE)]

    def rank(p: Path):
        h = headers[p]
        inside = ra is not None and dec is not None and _contains(h, ra, dec)
        depth = float(h.get("EXPTIME") or h.get("TEXPTIME") or h.get("XPOSURE") or 0)
        return (not inside, -depth, p.name)

    return min(tied, key=rank)


def same_grid(a: fits.Header, b: fits.Header) -> bool:
    """Same size and the same sky position at every corner pixel, to a hundredth of a pixel."""
    if (a["NAXIS1"], a["NAXIS2"]) != (b["NAXIS1"], b["NAXIS2"]):
        return False
    nx, ny = a["NAXIS1"], a["NAXIS2"]
    corners = np.array([[0, 0], [nx - 1, 0], [0, ny - 1], [nx - 1, ny - 1]], dtype=float)
    try:
        sky = _wcs(a).all_pix2world(corners, 0)
        back = _wcs(b).all_world2pix(sky, 0)
    except Exception:
        return False
    return bool(np.all(np.abs(back - corners) < SAME_GRID_PX))


def _read(path: Path) -> tuple[np.ndarray, fits.Header]:
    """The image with blank pixels as NaN: from its data mask when it has one, else exact zeros (REQ-108)."""
    with fits.open(path) as h:
        data = np.array(h[0].data, dtype=np.float32)
        header = h[0].header.copy()
    m = mask_path(path)
    blank = None
    if m.exists():
        try:
            with fits.open(m) as hm:
                layer = hm[0].data
                if layer is not None and layer.shape == data.shape:
                    blank = layer == 0
        except (OSError, ValueError):
            blank = None
    if blank is None:
        blank = data == 0
    data[blank | ~np.isfinite(data)] = np.nan
    return data, header


def _resample(data: np.ndarray, header: fits.Header, ref: fits.Header) -> np.ndarray:
    from reproject import reproject_interp  # imported here: only needed when reprojection is switched on
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out, footprint = reproject_interp((data, _wcs(header)), _wcs(ref), shape_out=(ref["NAXIS2"], ref["NAXIS1"]),
                                          order=METHOD, return_footprint=True)
    out = out.astype(np.float32, copy=False)
    out[footprint == 0] = np.nan
    return out


def _header(src: fits.Header, ref: fits.Header, ref_name: str, grid: str, note: str) -> fits.Header:
    """The image's own header with the target grid's WCS, and the reprojection recorded (REQ-54, REQ-107)."""
    h = src.copy()
    for key in list(_wcs(src).to_header(relax=True).keys()):
        h.remove(key, ignore_missing=True, remove_all=True)
    for key in ("FFTRIMBX", "FFBLANK"):
        h.remove(key, ignore_missing=True)
    h.extend(_wcs(ref).to_header(relax=True).cards, unique=True)
    h["FFREPROJ"] = (True, "reprojected onto a common grid")
    h["FFREPGRD"] = (ref_name[:68], "target grid (finest image in the set)")
    h["FFREPMTH"] = (METHOD, "resampling method (values kept per pixel)")
    h["FFGRID"] = (grid, "FITS-fetcher pixel-grid ID")
    for part in textwrap.wrap(note, 70):
        h.add_history(part)
    return h


def reproject_folder(folder: Path, ra: float | None, dec: float | None, data_mask: bool,
                     cancelled: Callable[[], bool] = lambda: False) -> SetReport:
    """Reproject every image in one set folder onto its finest image's grid (REQ-105 to REQ-108)."""
    report = SetReport(str(folder))
    images = set_images(folder)
    if len(images) < 2:
        report.message = "Not reprojected: fewer than two images in this set."
        return report
    headers = {p: fits.getheader(p) for p in images}
    ref_path = choose_reference(headers, ra, dec)
    ref = headers[ref_path]
    report.reference = ref_path.name
    out_dir = folder / SUBFOLDER
    out_dir.mkdir(parents=True, exist_ok=True)
    grid = hashlib.sha1(f"reprojected|{folder.name}|{ref_path.name}".encode()).hexdigest()[:12]
    ref_scale = pixel_scale_arcsec(ref)
    notes = []
    for p in images:
        if cancelled():
            report.state, report.message = "cancelled", "Reprojection cancelled."
            return report
        dst = out_dir / p.name
        data, src = _read(p)
        scale = pixel_scale_arcsec(src)
        if p == ref_path or same_grid(src, ref):
            note = (f"Reprojection: this image's grid is the set's target grid (finest pixel scale, "
                    f"{ref_scale:.4g} arcsec); copied, not resampled." if p == ref_path else
                    f"Reprojection: already on the target grid of {ref_path.name}; copied, not resampled.")
            out = data
        else:
            note = (f"Reprojected onto the grid of {ref_path.name} ({ref_scale:.4g} arcsec/px, from {scale:.4g}) by "
                    f"bilinear interpolation. Values are per pixel, not rescaled for the pixel area; blank pixels "
                    f"were left out of the interpolation.")
            out = _resample(data, src, ref)
            if scale / ref_scale >= 4:
                notes.append(f"{p.name} was enlarged {scale / ref_scale:.0f}× and will look soft.")
        del data
        valid = np.isfinite(out)
        if not valid.any():
            notes.append(f"{p.name} doesn't overlap the target grid and was left out.")
            dst.unlink(missing_ok=True)
            continue
        header = _header(src, ref, ref_path.name, grid, note)
        blank = 1 - float(np.count_nonzero(valid)) / out.size
        header["FFBLANK"] = (round(100 * blank, 1), "[%] blank pixels")
        zeros = int((~valid).sum())
        out[~valid] = 0  # REQ-22: last, so zeros were never interpolated into data
        if zeros:
            header.add_history(f"{zeros} blank (NaN) pixels set to 0.")
        try:
            save(Result(out, header, []), dst)
        except ProcessingError as e:
            notes.append(f"{p.name}: {e}")
            continue
        if data_mask:
            write_mask(mask_path(dst), valid, header, dst.name, [])
        else:
            mask_path(dst).unlink(missing_ok=True)  # a mask from an earlier reprojection no longer matches
        report.files.append(str(dst))
        del out, valid
    if data_mask and len(report.files) >= 2:
        try:
            combine_grid(out_dir, grid, GRID_NAME)
        except (OSError, ValueError) as e:
            log.warning("Could not write the reprojected grid mask in %s: %s", out_dir, e)
    if len(report.files) < 2:
        report.state = "failed"
        report.message = " ".join(["Reprojection made fewer than two images."] + notes)
        return report
    report.state = "done"
    report.message = " ".join([f"{len(report.files)} images reprojected onto the grid of {ref_path.name} "
                               f"in {SUBFOLDER}/."] + notes)
    return report


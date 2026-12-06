"""Verification 26: the CADC module against live CADC (REQ-95 to REQ-97), 2026-12.

Checks the quirks met while building the module, for a spread of objects:
- filter names as CAOM2 gives them (r.MP9601 / r.MP9602, blank Hα/[OIII], Suprime-Cam W-S-*), and any the module
  doesn't turn into a filter;
- product IDs whose tile the module can't read (odd target / tile names), and target names CAOM2 gives;
- calibration levels present in the three collections (the module asks for level 3 only);
- MegaPipe rows without a proposal ID (they are processed stacks, not proposals);
- how many rows TESS and the other excluded mirrors would add at the same position;
- blank (masked) values in any column the module reads;
- the module's own search: row count, filters per collection, time, and any exception.
Run: .venv/bin/python verify/26_cadc_live.py   (output also goes to verify/downloads/26_cadc_live.txt)
"""
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

import numpy as np
import pyvo

from fits_fetcher.archives import cadc
from fits_fetcher.config import Settings
from fits_fetcher.resolve import resolve

OBJECTS = ["M51", "M87", "NGC 891", "M42", "M31", "M1", "NGC 7293", "M101", "NGC 4565", "M27", "NGC 7000"]
COLLS = ("CFHTMEGAPIPE", "CFHTWIRWOLF", "SUBARUCADC")
out = Path(__file__).parent / "downloads" / "26_cadc_live.txt"
out.parent.mkdir(exist_ok=True)
log = open(out, "w")


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    log.write(s + "\n")
    log.flush()


tap = pyvo.dal.TAPService(cadc.services(60)["tap"])
say("services:", cadc.services(60))
names = ", ".join(f"'{c}'" for c in COLLS)

for name in OBJECTS:
    say(f"\n==================== {name} ====================")
    try:
        (t,) = resolve(name)[:1]
    except Exception as e:
        say("  resolve failed:", e)
        continue
    say(f"  {t.matched_id} ra={t.ra:.5f} dec={t.dec:.5f} size={t.size_arcmin}")
    pos = f"CONTAINS(POINT('ICRS', {t.ra:.7f}, {t.dec:.7f}), p.position_bounds) = 1"

    # 1. Raw rows of the three collections, every calibration level, with proposal and target names.
    q = (f"SELECT o.collection, o.proposal_id, o.target_name, p.calibrationLevel, p.dataProductType, p.productID, "
         f"p.energy_bandpassName, p.energy_bounds_lower, p.energy_bounds_upper, p.time_exposure, "
         f"p.position_sampleSize, p.position_dimension_naxis1, p.position_bounds_size, p.metrics_magLimit, "
         f"p.dataRelease, a.uri, a.productType FROM caom2.Plane p JOIN caom2.Observation o ON p.obsID = o.obsID "
         f"JOIN caom2.Artifact a ON a.planeID = p.planeID WHERE o.collection IN ({names}) AND {pos}")
    t0 = time.time()
    try:
        raw = tap.run_sync(q, maxrec=50000).to_table()
    except Exception as e:
        say("  raw query failed:", e)
        raw = None
    if raw is not None:
        say(f"  raw rows: {len(raw)} ({time.time() - t0:.1f} s)")
        say("  levels:", dict(Counter((str(r["collection"]), str(r["calibrationLevel"]), str(r["dataProductType"]))
                                      for r in raw)))
        sci = [r for r in raw if str(r["productType"]) == "science"]
        bands = Counter((str(r["collection"]), cadc._text(r["energy_bandpassName"]),
                         cadc.filter_name(str(r["collection"]), cadc._text(r["energy_bandpassName"]),
                                          cadc._text(r["productID"]))) for r in sci)
        say("  bandpass -> app filter:")
        for (c, b, f), n in sorted(bands.items()):
            say(f"    {c:13} {b!r:16} -> {f!r:8} n={n}")
        notile = Counter(cadc._text(r["productID"]) for r in sci
                         if str(r["calibrationLevel"]) == "3" and not cadc.tile(str(r["collection"]),
                                                                                  cadc._text(r["productID"])))
        say(f"  level-3 product IDs with no tile ({len(notile)}):", list(notile)[:15])
        say("  target names:", dict(Counter((str(r["collection"]), cadc._text(r["target_name"])) for r in sci).most_common(12)))
        noprop = Counter(str(r["collection"]) for r in sci if not cadc._text(r["proposal_id"]))
        say("  science rows without proposal_id:", dict(noprop))
        masked = Counter(col for r in sci for col in raw.colnames if r[col] is np.ma.masked)
        say("  masked values per column (science rows):", dict(masked))
        nonfits = Counter(cadc._text(r["uri"]).rsplit(".", 1)[-1] for r in sci)
        say("  science file endings:", dict(nonfits))

    # 2. What the excluded mirrors would add here.
    q = (f"SELECT o.collection, COUNT(*) AS n FROM caom2.Plane p JOIN caom2.Observation o ON p.obsID = o.obsID "
         f"WHERE {pos} GROUP BY o.collection")
    t0 = time.time()
    try:
        counts = tap.run_sync(q, maxrec=1000).to_table()
        say(f"  planes by collection ({time.time() - t0:.1f} s):",
            dict(sorted(((str(r["collection"]), int(r["n"])) for r in counts), key=lambda kv: -kv[1])))
    except Exception as e:
        say("  count query failed:", e)

    # 3. The module's own search.
    t0 = time.time()
    try:
        products = cadc.CadcArchive(Settings()).search(t, 0.02)
        say(f"  module: {len(products)} rows ({time.time() - t0:.1f} s)")
        by = {}
        for p in products:
            by.setdefault(p.instrument, Counter())[p.filter] += 1
        for inst, c in by.items():
            say(f"    {inst:12} {dict(c)}")
        for p in products[:40]:
            say(f"    {p.instrument:11} {p.filter:5} {p.obs_id:38} {p.width}x{p.height} wl={p.wavelength_um} "
                f"exp={p.exptime_s} grid={p.grid!r} date={p.obs_date}")
        bad = [p for p in products if not p.filter or not p.wavelength_um or not p.width or not p.height]
        say(f"  rows with no filter, wavelength or size: {[(p.obs_id, p.filter, p.wavelength_um) for p in bad]}")
    except Exception:
        say("  module search FAILED:\n" + traceback.format_exc())

say("\nDone. Output in", out)
sys.exit(0)

# FITS-fetcher

Find calibrated, linear, multi-filter images of an astronomical object in public professional archives, and
download just the science image from each, ready to open in PixInsight or Siril for colour processing.

The full specification is in [REQUIREMENTS.md](REQUIREMENTS.md). Results of checking it against the live
archives are in [verify/FINDINGS.md](verify/FINDINGS.md).

## Status

| Part | State |
|---|---|
| Object lookup (names, designations, RA/Dec, choosing between matches) | Working |
| Planets, Pluto and major moons, by visit, in Hubble and JWST | Working |
| MAST search: Hubble, JWST, Pan-STARRS1 | Working |
| ESO search: VISTA, VST, HAWK-I, SOFI | Working |
| IRSA search: Spitzer, WISE, 2MASS | Working |
| Colour sets, filters, pixel-grid groups, coverage, previews, selection | Working |
| Download, science-image extraction, linearisation, star-core repair, cut-outs, blank-border trim | Working |
| CADC search: CFHT MegaCam and WIRCam stacks, Subaru Suprime-Cam stacks | Working (choices awaiting review: spec Q-89–Q-93) |
| Reprojection of each set onto its finest image's grid (copies in `Reprojected/`) | Working |

## Install

Needs Python 3.10 or newer.

```bash
git clone https://github.com/k822wfcgb8-web/FITS-fetcher.git
cd FITS-fetcher
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Run

```bash
.venv/bin/fits-fetcher
```

This starts a small server on your own computer (reachable only from it) and opens the search page in your
browser. Stop it with the page's **Quit** button or Ctrl+C in the terminal. Options: `--port N`, `--no-browser`.

Settings are stored in your platform's standard settings folder (on macOS,
`~/Library/Application Support/fits-fetcher/settings.json`), and a log file is written to the standard log folder.

## Tests

```bash
.venv/bin/python -m pytest              # offline tests
.venv/bin/python -m pytest -m network   # live checks against the archives
```

## Licence

GNU General Public License v3 or later (see REQUIREMENTS.md, REQ-34).

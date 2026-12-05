# FITS-fetcher: brief for Claude Code

Finds calibrated, linear, multi-filter images of an astronomical object in public archives
(MAST, ESO, IRSA, CADC) and downloads the science image from each for PixInsight or Siril.

## Sources of truth
- `REQUIREMENTS.md` is the specification. New questions go in its Question Log (§12) and get
  answered by Robert before code changes behaviour.
- `verify/FINDINGS.md` records what was checked against the live archives. Add to it when a
  verify script teaches something new.

## Run and test
- Run: `.venv/bin/fits-fetcher` (local server, opens the search page). App output goes to `~/Documents/Claude Projects/FITS-Fetcher` by default (settings panel can change it).
- Tests: `.venv/bin/pytest` (offline). Archive tests: `.venv/bin/pytest -m network`.
- Add or update a test with every change; keep the offline suite passing.

## Rules
- Never alter linearity of science data. Processing aids must stay optional and documented.
- Never commit anything in `verify/downloads/` or `.venv/` (both gitignored).
- Keep the Status table in `README.md` current when a part changes state.

## Open items
- Reprojection onto a common pixel grid: not built.
- CADC choices awaiting review: spec Q-89 to Q-93.

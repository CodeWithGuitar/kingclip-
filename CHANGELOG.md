# Changelog

## 2026-12-04

- **Web:** Keep only personal kill counter (`kills`) and kill-announcement (`broadcast`) as selectable recognition methods. Both are presented as general choices for personal landscape recordings; team-score (`score`) submissions are rejected by the API.
- The standalone CLI score-scanning commands remain separate legacy tooling and are not exposed by the Web workflow.
- See `docs/IMPLEMENTATION_REPORT.md` for validation results and limitations.

## 2026-12-03

- **P0:** Preserve multi-count `kills` and `score` changes as uncertain intervals needing review; keep each anchor source distinct.
- **P0:** Add broadcast-lag compensation, contiguous-fight clip merging, and source-event to output-clip timeline mapping.
- **P0:** Set reliable candidate windows to three seconds on each side; make Web integration tests required in CI and install the Web extras.
- **P1:** Show actual upload request progress, make submissions idempotent, persist task results across restarts, and add bounded polling retries.
- **P1:** Replace dynamic `innerHTML` insertion with text nodes; add playback diagnostics and byte-range support.
- **P2:** Improve portrait phone layout with touch-sized controls, a persistent safe-area-aware action bar, and stacked result actions.
- See `docs/IMPLEMENTATION_REPORT.md` for validation results and limitations.

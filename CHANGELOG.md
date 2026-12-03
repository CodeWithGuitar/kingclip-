# Changelog

## 2026-12-03

- **P0:** Preserve multi-count `kills` and `score` changes as uncertain intervals needing review; keep each anchor source distinct.
- **P0:** Add broadcast-lag compensation, contiguous-fight clip merging, and source-event to output-clip timeline mapping.
- **P0:** Set reliable candidate windows to three seconds on each side; make Web integration tests required in CI and install the Web extras.
- **P1:** Show actual upload request progress, make submissions idempotent, persist task results across restarts, and add bounded polling retries.
- **P1:** Replace dynamic `innerHTML` insertion with text nodes; add playback diagnostics and byte-range support.
- See `docs/IMPLEMENTATION_REPORT.md` for validation results and limitations.

# Implementation report

## P0 — Event confidence and clip planning (2026-12-03)

**Scope:** Keep `kills` (the player's counter), `score` (team score), and `broadcast` (OCR announcements) distinct; avoid fabricated timestamps for counter jumps; merge continuous fights while retaining event-to-output mapping.

**Changes:** `kill_counter.py` and `scoreboard.py` now emit one interval-backed candidate for a multi-count jump, including `change_count`, observed bounds, and `needs_review`. Their serialized event records retain the anchor source. CLI status/timestamp output and Web jobs carry the same uncertainty instead of presenting interval midpoints as exact kills. `plan_clips()` applies a configurable 1.5-second broadcast lag correction, defaults to a ±3-second candidate window, merges windows with up to a 2-second gap, and retains source events. Render reports and Web job snapshots include clip IDs and output timeline bounds. CI installs `.[dev,web]` and no longer treats slow integration tests as soft failures. Export quality parameters were not changed.

**Validation:**
- `ruff check src tests web` — passed.
- `pytest --basetemp <ASCII temp path>` — all 415 tests passed, including the slow FFmpeg integration tests.
- Targeted P0 unit tests and the broadcast cut-position regression — passed.
- `git diff --check` — passed.
- Pytest emitted an existing Starlette `TestClient` deprecation warning about `httpx`; it did not affect test results.
- Pytest's default temp path can include the non-ASCII Windows username, which causes FFprobe to emit invalid JSON in one integration test. Running with an ASCII `--basetemp` avoids the environment issue.

**Not validated:** No representative real gameplay video was used to measure detector accuracy; no physical phone playback was performed. The new broadcast lag value is a configurable conservative correction, not a real-video calibration result.

**Rollback:** Revert the P0 checkpoint commit (recorded in git history after the stage commit). Do not revert local `.venv`; it is ignored and only supports validation.

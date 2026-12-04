# Implementation report

## P0 — Event confidence and clip planning (2026-12-03)

**Scope:** Keep `kills` (the player's counter), `score` (team score), and `broadcast` (OCR announcements) distinct; avoid fabricated timestamps for counter jumps; merge continuous fights while retaining event-to-output mapping.

**Changes:** `kill_counter.py` and `scoreboard.py` now emit one interval-backed candidate for a multi-count jump, including `change_count`, observed bounds, and `needs_review`. Their serialized event records retain the anchor source. CLI status/timestamp output and Web jobs carry the same uncertainty instead of presenting interval midpoints as exact kills. `plan_clips()` applies a configurable 1.5-second broadcast lag correction, defaults to a ±3-second candidate window, merges windows with up to a 2-second gap, and retains source events. Render reports and Web job snapshots include clip IDs and output timeline bounds. CI installs `.[dev,web]` and no longer treats slow integration tests as soft failures. Export quality parameters were not changed.

**Validation:**
- `ruff check src tests web` — passed.
- `pytest --basetemp <ASCII temp path>` — all 415 tests passed, including the slow FFmpeg integration tests.
- `pytest --basetemp <ASCII temp path> -m slow -q` — all 56 slow tests passed after updating expectations for merged windows and broadcast lag.
- Targeted P0 unit tests and the broadcast cut-position regression — passed.
- `git diff --check` — passed.
- Pytest emitted an existing Starlette `TestClient` deprecation warning about `httpx`; it did not affect test results.
- Pytest's default temp path can include the non-ASCII Windows username, which causes FFprobe to emit invalid JSON in one integration test. Running with an ASCII `--basetemp` avoids the environment issue.

**Not validated:** No representative real gameplay video was used to measure detector accuracy; no physical phone playback was performed. The new broadcast lag value is a configurable conservative correction, not a real-video calibration result.

**Rollback:** Revert P0 checkpoint `eed0dc0` (`Improve event confidence and clip mapping`). Do not revert local `.venv`; it is ignored and only supports validation.

## P1 — Upload, task, and playback resilience (2026-12-03)

**Scope:** Report actual upload bytes, prevent duplicate job creation, recover task status across service restarts, back off and recover status polling, and diagnose browser playback failures.

**Changes:** The browser now uses upload progress events from the actual multipart request, sends an idempotency key, prevents repeated clicks, backs off unchanged job polling and transient failures, and offers a manual reconnect after bounded retries. Job manifests are atomically saved under `web_runs/jobs/.state/`; completed outputs survive a service restart, while interrupted work is explicitly restored as failed without pretending it completed. Failed jobs retain their last real progress. Dynamic file and clip labels are built with text nodes rather than `innerHTML`. The preview reports metadata/readiness and identifies likely unsupported-codec or decode failures. The video endpoint supports HTTP byte-range requests for seeking and playback.

**Validation:**
- `pytest --basetemp <ASCII temp path>` — all 420 tests passed, including slow FFmpeg and Web integration tests.
- `ruff check src tests web` and `git diff --check` — passed.
- Focused tests cover restored interrupted and completed jobs, progress preservation on failure, duplicate request idempotency, and HTTP byte-range responses.
- Local Browser preview loaded the updated JavaScript; a filename containing an HTML injection payload rendered as text with zero injected image elements.
- The result-video range endpoint returned HTTP 206 with the requested byte range.

**Not validated:** No real multi-gigabyte browser upload was performed; byte progress was verified in the client implementation but not through a human-driven large-file transfer. No physical phone playback was performed. Persisted state is local to one process/worktree; interrupted tasks are not resumed, they are marked failed and must be resubmitted.

**Rollback:** Revert P1 checkpoint `56e37c0` (`Harden upload and job recovery experience`). Keep P0 commit `eed0dc0`.

## P2 — Portrait mobile web UX (2026-12-03)

**Scope:** Polish the existing mobile web flow for portrait phones only; no desktop-workbench or tablet-specific redesign.

**Changes:** The upload prompt now reflects phone file picking. At phone widths, cards and selection rows reflow vertically, event span inputs and buttons meet touch-friendly minimum sizes, the main action stays above the safe-area inset, and result actions stack. Long filenames and clip labels wrap safely, focus indicators remain visible, and reduced-motion preferences are respected. Fixed an existing input text color token so time-span values remain legible.

**Validation:**
- Browser canvas loaded the current page in 375px and 320px portrait iframes: no horizontal overflow; fixed action remained within the viewport; primary action was 48px high; radio option rows exceeded 62px; time inputs were 44px high.
- `pytest --basetemp <ASCII temp path>` — all 420 tests passed across P0–P2.
- `ruff check src tests web` and `git diff --check` — passed.

**Not validated:** The narrow viewports are browser-based layout checks, not physical phones. Mobile browser file-picker behavior and actual video playback remain unverified on devices.

**Rollback:** Revert P2 checkpoint `88cb57a` (`Polish portrait mobile editing flow`). Keep P0 `eed0dc0` and P1 `56e37c0`.

## Web recognition options update (2026-12-04)

**Scope:** Keep only the personal kill counter (`kills`) and kill-announcement text (`broadcast`) as Web recognition choices. Present both as general options for personal landscape recordings and remove team score (`score`) from the Web flow.

**Changes:** The UI now offers only the two supported choices without tying either to spectator or POV footage. The API accepts only `kills` and `broadcast`, rejects `score`, and defaults to `kills` consistently across form submission and job creation. Existing standalone CLI score-scanning commands remain unchanged and are not exposed by the Web workflow. The P0 time-uncertainty, clip-merging, and event-to-output mapping behavior and all export quality parameters are unchanged.

**Validation:**
- `.\.venv\Scripts\python.exe -m pytest tests\unit\test_web_api_reliability.py tests\integration\test_web_api.py --basetemp C:\Temp\kingclip-web-mode-tests -q` — 15 passed.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-web-mode-full -q` — full regression suite passed.
- `.\.venv\Scripts\ruff.exe check src tests web` and `git diff --check` — passed.
- Restarted the local preview on port 8018 from this worktree; HTTP 200 confirmed, and the rendered page shows both `kills` and `broadcast` with no score option or team-score copy.

**Not validated:** No real gameplay video or physical phone was used to assess recognition accuracy or playback compatibility. The standalone CLI score tool was not changed.

**Rollback:** Revert the focused Web recognition-options commit; keep the P0, P1, and P2 checkpoints unchanged.

## Personal counter OCR failure diagnosis (2026-12-04)

**Root-cause findings:** The Web upload path accepts the video and dispatches `anchor=kills` to `scan_kill_counter`; no Web mode/endpoint mismatch was found. The counter ROI is the normalized digit box immediately right of the sword icon (`x=1448..1486`, `y=128..170` on 1920×1080), not the top-center team score. OCR crops this box, enlarges it, then parses a one- or two-digit value. The parser accepted `0` but not the common OCR confusion `O`/`o`, which could make a visible zero count as unreadable. Separately, a generic static tip under the error card appeared for every failure and could be mistaken for the actual error.

The reported `POST /api/jobs` HTTP 400 was reproduced with a valid synthetic MP4 uploaded as both the gameplay video and reference video. The actual body was `{"detail":"参考视频无法解析: ffprobe 输出无法解析"}`. Direct probing raised `ProbeError` caused by `JSONDecodeError: Invalid \\escape`: FFprobe JSON included the Windows input path with backslashes, which are invalid JSON escapes in that output. In this path, `extract_audio()` probes the reference synchronously and converts the error into HTTP 400. A normal gameplay-only upload returns HTTP 202 and probes asynchronously, so a later scan failure appears in task status rather than the POST response; without the user's exact request and media, the 400 reproduction cannot be assumed to be their precise request. The reported GBK `_readerthread` `UnicodeDecodeError` was not the propagated exception in this reproduction: `subprocess.run(text=True)` returned decoded text and the application then failed parsing JSON. It is still unsafe to rely on the Windows locale for UTF-8 FFmpeg output.

**Changes:** Pass slash-normalized absolute input paths to ffprobe, preserving valid JSON on Windows; use explicit UTF-8 decoding with `errors="replace"` for FFmpeg/FFprobe text output across media subprocess calls. Normalize `O`/`o` to `0` only in the digits-only personal-counter OCR result. Keep the existing ROI, sampling cadence, multi-count uncertainty intervals, jump handling, and user-configurable clip windows unchanged. Low OCR read rates now identify the personal-counter OCR path and report the normalized ROI; readable-but-unchanged counters report that no kill timestamp was found, distinct from unreadable digits. The error card no longer shows the generic format/HUD hint and gives mode-specific guidance. Version the script URL to invalidate stale cached error-display JavaScript.

**Validation:**
- `.\.venv\Scripts\python.exe -m pytest tests\unit\test_probe.py tests\unit\test_kill_counter.py tests\integration\test_web_api.py --basetemp C:\Temp\kingclip-utf8-tests -q` — 38 passed, including probing a video under a non-ASCII Windows path and the Web upload flow with a localized work root.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-final-verified -q` — full suite passed (428 tests collected).
- `.\.venv\Scripts\ruff.exe check src tests web` and `git diff --check` — passed.
- After the fix, a live upload to the refreshed 8018 service using a valid synthetic MP4 as both gameplay and reference material returned HTTP 202; processing reached the kills OCR stage and correctly reported 0/40 readable frames for the synthetic no-HUD image. The service remained healthy (HTTP 200 and `/api/health` OK).
- Regressions cover `O`/`o` zero parsing, the exact sword-adjacent ROI bounds, zero-to-one detection, readable zero with no increment, displayed mode choices, and preservation of OCR failures in task status.

**Not validated:** No user gameplay source was available in the worktree, so OCR accuracy for that exact recording and the highlighted HUD could not be inspected. Synthetic and mocked tests do not establish recognition accuracy on real gameplay.

**Rollback:** Revert this focused OCR-diagnostics commit; the preceding Web modes update and P0/P1/P2 checkpoints remain separate.

## SaaS frontend prototype (2026-12-04)

**Scope:** Add mobile-first signed-out entry, project/media library, and a rough-cut timeline editor as a presentable frontend prototype. Keep the existing local automatic clipping workflow. Do not connect real mainland China identity, payment, storage, or export services.

**Changes:** Added three in-page views with 360–430px layouts. The login dialog offers WeChat and QQ options labeled as OAuth pending Workbuddy integration and never marks the user signed in. The project/video library contains only visibly labeled examples and explains the proposed 30-day media retention policy is not yet enforced. The editor uses clearly marked sample clips and supports local-only clip selection/reordering, in/out trim, playhead seeking/splitting, speed, filter preview, and transition selection. Save/export controls explain that persistence and rendering are not connected. A visual polish pass standardizes dark native control appearance, primary/secondary button hierarchy, selected timeline styling, 44px touch targets, and versioned stylesheet loading. Added `docs/WORKBUDDY_INTEGRATION.md` describing proposed auth, project/media, retention, timeline, export APIs, validation, security, and acceptance criteria.

**Validation:**
- Browser iframe checks at 360px, 390px, and 430px CSS viewport widths: no horizontal overflow; 44px workspace tabs and editor controls; login dialog stays within 360px and reports signed-out provider state. At 390px, verified library search/reset and editor trim, playhead split, reorder, speed, filter, transition, and honest save/export notices. Refreshed the editor screenshot after the visual polish pass and confirmed dark controls, visible selected states, and no default white browser controls.
- `.\.venv\Scripts\python.exe -m pytest tests\integration\test_web_api.py tests\unit\test_web_api_reliability.py --basetemp C:\Temp\kingclip-saas-focused -q` — 19 passed.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-saas-stage-final -q` — full suite passed (430 tests).
- `.\.venv\Scripts\ruff.exe check src tests web` and `git diff --check` — passed.
- Refreshed 8018 preview returns HTTP 200 and `/api/health` is healthy; confirmed the versioned app bundle and prototype sections are served.

**Not validated:** No real OAuth, remote data persistence, file uploads to cloud, retention cleanup, backend timeline storage, or rendering/export integration exists. The sample preview is not a real gameplay video; editor interactions change only page-local prototype state. The browser check is not a physical-device test.

**Rollback:** Revert the focused SaaS frontend prototype commit; keep the local automatic clipping workflow and earlier recognition/diagnostic changes.

## Result-launched mobile fine editor (2026-12-04)

**Scope:** Replace the independent editor-tab prototype with a focused mobile workflow from the completed rough-cut result. Keep the existing auto-clip pipeline, recognition semantics, project-library separation, and export quality unchanged.

**Changes:** Removed the persistent editor tab and library shortcuts. The result card now reveals “进入精剪” only after a completed job has a real output and at least one clip. The dedicated editor view hides the general header/navigation, previews that job's output, and initializes its timeline from the returned clip-to-output ranges. Its compact timeline/tools provide draggable in/out trim ranges, playhead splitting, clip ordering/deletion, speed, filters, and transitions. Back/return controls lead to the result. Edits remain page-local and explicitly unsaved/unrendered; an empty editor draft shows a separately labeled prototype sample rather than inventing a generated clip.

**GitHub UX references:** Reviewed [LibreCuts](https://github.com/tharunbirla/LibreCuts) (MIT) for simple trim/timeline/reorder affordances and [Open Video Editor](https://github.com/devhyper/open-video-editor) (GPL-3.0) for a mobile preview with a compact set of editing controls. Only general interaction patterns informed this design; no source code, assets, or media were copied.

**Validation:**
- `.\.venv\Scripts\python.exe -m pytest tests\integration\test_web_api.py tests\unit\test_web_api_reliability.py --basetemp C:\Temp\kingclip-result-editor -q` — 19 passed.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-result-editor-full -q` — full regression suite passed (430 tests).
- `.\.venv\Scripts\ruff.exe check src tests web` and `git diff --check` — passed.
- Refreshed the 8018 browser preview and exercised synthetic, visibly labeled prototype job data at 360px, 390px, and 430px CSS viewport widths: no horizontal overflow; editor touch controls measured at least 44px; failed/no-clip results hid the entry, while a completed result with real clip ranges exposed it and hid the global navigation.
- In those browser checks, trim, split, speed, filter, transition, reorder, delete, labeled empty-state sample, and return-to-result interactions all behaved as expected.
- The refreshed preview's `/api/health` endpoint returned HTTP 200.

**Not validated:** The browser interaction fixture was explicitly labeled `Prototype sample` and was not a real generated result; no representative gameplay video or physical phone was tested. The editor's save/export and rendering/re-rendering remain unimplemented pending Workbuddy.

**Rollback:** Revert the dedicated result-launched editor checkpoint; the existing local auto-clip and SaaS sign-in/library prototype remain separate.

## Fine trim and split interaction follow-up (2026-12-04)

**Reference:** Checked 快影's official App Store listing, which describes video split and crop as core editing tools. The public listing did not provide enough detail to verify its exact gesture behavior; this update uses familiar mobile-editor affordances (selected clip, direct in/out handles, visible playhead, interior split) without copying app code or assets.

**Changes:** Added a dedicated trim rail for the selected rough-cut clip. The in/out handles are directly draggable, expose keyboard-accessible slider semantics, and stay synchronized with precise adjustment sliders. Tapping the rail moves the playhead; a white marker shows the cut position. Split is disabled at either edge and splits only at a valid interior time. Fixed tool selection resetting the playhead, which could discard the desired split point. Edit changes remain page-local and do not alter or re-render the source rough-cut video.

**Validation:**
- `.\.venv\Scripts\python.exe -m pytest tests\integration\test_web_api.py tests\unit\test_web_api_reliability.py --basetemp C:\Temp\kingclip-trim-focused -q` — 19 passed.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-trim-full-retry -q` — full regression suite passed (430 tests). One earlier full-suite run hit a transient Windows `WinError 5` while replacing a job-state file; the failing integration test passed in isolation and the complete rerun passed.
- `.\.venv\Scripts\ruff.exe check src tests web` — passed.
- Browser interaction checks at 360px, 390px, and 430px CSS viewport widths: no horizontal overflow; minimum visible control height 44px. At 390px, pointer-dragged in/out handles reached 0.8s/3.2s and rendered at 20%/80%; keyboard adjustment changed the in-point by 0.1s; rail tap placed the playhead at the expected 1.1s; switching tools preserved that position; a valid interior split created two clips while an edge split remained disabled. Deleting the final draft clip hid the trim rail and retained the explicitly labeled prototype empty state.
- Refreshed 8018 browser preview; editor loaded the new bundle, showed the trim rail and handles against a clearly labeled prototype sample, and `/api/health` returned HTTP 200.
- `git diff --check` — passed.

**Not validated:** No live KuaYing app session or real gameplay video was available for direct side-by-side validation. Save/export and re-render remain pending Workbuddy.

**Rollback:** Revert this focused trim/split interaction checkpoint; retain the result-launched editor flow.

## Original-source fine-editing and reference-video visibility (2026-12-04)

**Scope:** Make the selected background-music reference video visible after picking it. Base precision editing on uploaded original footage, while preserving access to the generated rough-cut result and allowing original footage to be added into the page-local edit draft.

**Changes:** The reference-video picker now displays a local preview, the selected filename/size, upload timing, and a remove action. Completed jobs retain a source-media index and duration metadata in their job state; source paths are persisted privately and restored only when they remain under the local upload root. Added a job-scoped, byte-range source-video route that rejects non-completed jobs, unknown source IDs, missing files, and paths outside that root. The fine editor now seeks the mapped original source for each rough-cut clip; trim handles use the full source duration and begin at the detected clip's real source-time bounds, so extending them can include footage outside the rough-cut window. Users can add another uploaded original to the local draft and trim it. “原片编辑” and “本次粗剪成片” are now distinct workspaces: the former contains the source-based editing timeline, while the latter has its own output player and selectable rough-cut clip list. The result is explicitly labeled as the immutable auto-rough-cut snapshot; save/export remain unimplemented.

**Validation:**
- `.\.venv\Scripts\python.exe -m pytest tests\unit\test_web_jobs.py tests\unit\test_web_api_reliability.py --basetemp C:\Temp\kingclip-source-unit -q` — 9 passed.
- `.\.venv\Scripts\python.exe -m pytest tests\integration\test_web_api.py::test_index_page_served tests\integration\test_web_api.py::test_result_launched_editor_script_is_served tests\integration\test_web_api.py::test_roughcut_editor_styles_include_mobile_timeline_controls tests\integration\test_web_api.py::test_full_job_without_bgm tests\unit\test_web_jobs.py tests\unit\test_web_api_reliability.py --basetemp C:\Temp\kingclip-source-web-check-retry -q` — 13 passed, including a real synthetic upload job and range-read of its retained original.
- `.\.venv\Scripts\python.exe -m pytest --basetemp C:\Temp\kingclip-source-full -q` — full regression suite passed.
- `.\.venv\Scripts\ruff.exe check src tests web` and `git diff --check` — passed.
- Browser checks at 360px, 390px, and 430px: no horizontal overflow; editor controls at least 44px tall; confirmed source-time mapping (8–13 seconds on a 20-second source), playhead seeking, adding another original source, and switching between distinct original-edit and rough-cut-result workspaces. The rough-cut workspace has its own output player and selectable clip list; the original-edit workspace has the source preview and editing timeline. Simulated reference-file selection displayed its filename/size and local blob preview.
- Refreshed 8018 preview; `/api/health` returned HTTP 200 and `/` served the updated `roughcut-editor-6` assets.

**Not validated:** No user gameplay source or physical phone was available; the browser fixture was explicitly prototype data, and no real footage accuracy or playback compatibility is claimed. The generated rough-cut preview remains an immutable snapshot; page-local changes are not persisted or re-rendered. The local demo retains uploaded source files with its job data and does not yet enforce a 30-day expiry.

**Rollback:** Revert this focused original-source editor checkpoint; retain the previous fine-trim interaction and result-launched editor flow.

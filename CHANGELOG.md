# Changelog

## 2026-12-04

- **参考视频选择：** 从参考视频提取音乐时，在选择控件下方显示已选文件名、体积和本机预览，并支持移除；素材仅在提交剪辑任务时上传。
- **原片基准精剪：** 成片结果仍可单独对照预览；精剪时间轴改为映射回上传原片的真实时间范围，裁切可扩展到粗剪窗口之外，并可把任一原片加入成片草稿后再裁切。原片通过仅限本任务、支持 Range 的本地媒体路由预览；改动仍未保存或渲染。
- **精剪工作区区分：** 将“原片编辑”与“本次粗剪成片”做成内容独立的两个工作区。粗剪页有独立成片播放器、片段清单与成片时间跳转；原片页保留原素材时间轴和编辑工具。
- **精剪裁切/分割：** 在选中片段上增加可拖动的入/出点把手、播放头标记和时间读数；时间轴可直接定位播放头，分割按钮仅在有效切点启用。工具切换不再重置播放头，无片段时隐藏裁切轨道；精细滑块仍可调整，所有更改仍只保存在页面草稿中。更新脚本与样式资源版本以刷新预览缓存。
- **精剪流程：** 移除顶栏独立编辑器入口；仅在自动粗剪成功且有实际片段时，从结果页进入全屏手机精剪页。编辑器使用本次粗剪结果预览与片段映射，并提供裁切、分割、排序、删除、速度、滤镜和转场操作；页面状态不冒充已保存或已重新渲染。
- **SaaS frontend prototype:** Add mobile views for sign-in entry, example project/media library with a clearly stated 30-day policy, and a stateful rough-cut timeline editor. OAuth, persistence, uploads, and exports remain marked as pending Workbuddy integration; the existing local auto-clip flow is retained.
- **Prototype visual polish:** Unify dark native controls, button hierarchy, selected timeline styling, and 44px touch targets; version the stylesheet to invalidate stale browser cache.
- Add `docs/WORKBUDDY_INTEGRATION.md` with proposed identity, project/media, retention, edit-document, and export contracts plus acceptance requirements.
- **Web:** Keep only personal kill counter (`kills`) and kill-announcement (`broadcast`) as selectable recognition methods. Both are presented as general choices for personal landscape recordings; team-score (`score`) submissions are rejected by the API.
- **Kills OCR:** Normalize OCR `O`/`o` to zero in the digits-only personal-counter crop; clarify the distinction between unreadable digits and a readable counter that never changes.
- **Web diagnostics:** Replace the generic format/HUD failure hint with mode-specific guidance and report the exact personal-counter ROI in OCR read failures.
- **Windows media probing:** Pass slash-normalized paths to ffprobe so its JSON filename is valid, and decode FFmpeg/FFprobe text output as UTF-8 with replacement for malformed diagnostic bytes.
- Version the Web script URL so browsers do not keep the previous error-display logic after a page refresh.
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

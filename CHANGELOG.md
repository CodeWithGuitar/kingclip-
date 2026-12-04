# Changelog

## 2026-12-04（本轮汇总：一键精剪、引导页、账号、滤镜转场、线上部署）

- **一键精剪：** 新增 `kingclip/oneclick.py` 与 `POST /api/oneclick`。给参考视频 + 原始素材 → 一步出片：分析参考风格 → 找高光 → 按参考节奏切片 → 套滤镜转场 → 混入参考音乐。真实素材实测 34 秒出片。
- **参考风格逆向：** 新增 `kingclip/refstyle.py`，识别切点、转场类型、整体调色、BPM 与卡点率。调色匹配改用「预设原型」，已知滤镜回测 10 中 9。
- **未登录引导页：** 三层卡片（标语定位 / 交流互动与一键剪辑 / 一键精剪 + 登录引导）。未登录每次展示，已登录直接进工作台。
- **登录强制落地到后端：** 提交任务、查询任务、渲染、下载全部要求登录，不再只是前端隐藏按钮。
- **滤镜 22 → 51，转场 21 → 59：** 8 个滤镜分组，覆盖 FFmpeg 6.1 xfade 全部可用类型。全部逐个实测可执行。
- **缩略图不再空白：** 内联 SVG 场景底图，滤镜色调差异与转场形状一眼可辨。
- **分割说明白：** 面板显示「当前片段 / 分割位置」，按钮文案说明切完变几段。
- **精剪可真实导出：** `kingclip/timeline.py` 按草稿重新编码，滤镜与转场写入成片。
- **账号接通：** 注册/登录/登出/会话，OAuth 骨架（微信 QQ 未配置凭据时如实禁用）。
- **历史任务列表：** 刷新或重启后仍可列出，解决「记录消失」。
- **留存 30 → 15 天：** 后台真实删除文件与记录，写审计日志。
- **下线「项目 · 素材」：** 该页仅含示例数据，已被「最近任务」覆盖。
- **线上部署：** 支持 `PORT` 环境变量与 `0.0.0.0`；FFmpeg 缺失不再阻止启动；大文件上传前给出体积预警。
- **修复：** `app.js` 重复声明导致整个前端脚本崩溃；430px 顶栏横向溢出；`media.user_id` 允许为空；`on_event` 改 `lifespan`。
- **新增文档：** `docs/HANDOVER.md` 接手须知（环境坑、设计决策、已知限制、支付路线）。

## 2026-12-04（本轮：账号、滤镜转场、留存与信息架构）

- **账号接通：** 登录弹窗接入真实后端（`/api/v1/auth/register|login|logout`），支持用户名密码注册、登录、登出；顶栏显示当前用户并可打开账号信息；会话使用 HttpOnly + SameSite Cookie。微信/QQ 按钮改为读取 `/api/v1/auth/providers`，未配置凭据时明确显示“未配置凭据，暂不可用”并禁用，不再假称可登录。
- **会员字段预留：** `users` 表新增 `member_until`，账号弹窗显示到期日（当前均为未开通）；旧库启动时自动补列，无需手工迁移。
- **滤镜扩容：** 新增 `kingclip.looks` 作为前后端唯一事实来源，提供 22 个滤镜（基础/调色/氛围/质感四组）；每个滤镜同时具备 FFmpeg 滤镜链（导出真实生效）与 CSS 近似（浏览器预览）。已逐个用 FFmpeg 实际执行验证通过。
- **转场扩容：** 提供 21 个真实 xfade 转场（擦除/滑动/形状/特效等），逐个执行验证通过。
- **精剪界面重做：** 滤镜由 4 个硬编码按钮改为分组网格 + 实时预览缩略图 + 强度滑块；转场改为带动效示意网格；面板信息层级与触控尺寸统一。
- **精剪可真实导出：** 新增 `kingclip.timeline.render_timeline` 与 `POST /api/v1/jobs/{id}/render`，按草稿重新编码并写入滤镜与转场；含转场时走 `xfade` 链并如实报告缩短后的时长；`/api/jobs/{id}/video|download?edit=1` 提供精剪成片。
- **草稿保存：** 精剪草稿存浏览器 localStorage（时间点/滤镜/转场），刷新可恢复。
- **留存改为 15 天：** 成片与任务保留期由 30 天调整为 15 天，后台按 `expires_at` 真实删除文件与记录并写审计日志。
- **下线「项目 · 素材」：** 该页为纯示例数据，已被「最近任务」覆盖，删除整块界面、导航与相关样式脚本。
- **窄屏修复：** 顶栏徽章原为 `flex: none`，在 430px 下会把整行撑出视口；改为可收缩并保留省略号，430px 实测无横向溢出。
- **修复：** 任务提交兼容字符串路径（避免 `p.name` 崩溃）；`media.user_id` 允许为空以支持匿名媒体；FastAPI `on_event` 改为 `lifespan`，消除弃用告警。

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

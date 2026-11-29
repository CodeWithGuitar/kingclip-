# 架构设计

## 1. 核心原则

**一个引擎，三种外壳。** 识别能力是纯函数库：不连数据库、不发网络请求、不依赖全局状态。
CLI 先跑通，未来的 Worker 与 FastAPI 只是它的调用方。这样 V0.1 无需服务器即可验收，V0.4 也不必重写。

```
┌──────────────────────────────────────────────────────────┐
│  V0.4 接入层   React + TS + Vite（上传/进度/预览/会员）      │
├──────────────────────────────────────────────────────────┤
│  V0.4 业务层   FastAPI（鉴权/任务/额度/支付回调/签名 URL）   │
├──────────────────────────────────────────────────────────┤
│      执行层    Worker 进程（轮询任务表 → 调 analyze → 回写）│
├──────────────────────────────────────────────────────────┤
│ ★ 引擎层（V0.1 已实现，核心资产）kingclip 包                │
│   probe → sampler → roi → [gate] → ocr → matcher →       │
│   dedupe → report                                        │
├──────────────────────────────────────────────────────────┤
│  基础设施   FFmpeg 二进制 / PostgreSQL / S3 兼容存储        │
└──────────────────────────────────────────────────────────┘
```

## 2. 模块与接口

```
web/                         # Demo 外壳（不参与引擎逻辑）
├─ app.py                    FastAPI 路由：上传 / 任务 / 预览 / 下载
├─ jobs.py                   任务队列（单 worker）、状态机、编排
├─ bgm.py                    音轨提取与混音
└─ static/                   index.html / app.js / style.css（无构建链）
```


```
src/kingclip/
├─ config.py          PipelineConfig / RoiProfile / KeywordsConfig（Pydantic 校验）
├─ cli.py             argparse 入口
├─ pipeline.py        analyze() —— 唯一对外编排入口
├─ metrics.py         RunMetrics + peak_rss_mb()
├─ report.py          控制台摘要 / Markdown 片段
├─ video/
│  ├─ probe.py        probe(path) -> VideoMeta
│  └─ sampler.py      iter_frames(meta, fps, ...) -> Iterator[Frame]
├─ imaging/
│  └─ roi.py          select_profile / crop_roi / imwrite_unicode
├─ ocr/
│  ├─ engine.py       RapidOcrEngine.recognize(image) -> OcrResult
│  └─ gate.py         has_text(roi, min_ratio) -> (bool, ratio)
├─ detect/
│  ├─ keywords.py     KeywordMatcher.match(texts) -> Match | None
│  └─ dedupe.py       dedupe([Detection], config) -> [Event]
├─ evaluate.py        evaluate(标注, 预测) -> EvalReport（P/R/F1）
├─ dataset.py         审计样本与标注：一致性、覆盖度、规模门槛
├─ clip.py            plan_clips / render / verify（V0.2 裁剪与拼接）
├─ subtitle.py        build_ass（ASS 字幕，交给 libass 渲染）
├─ conform.py         多规格归一：目标规格选择 + 缩放补边滤镜
├─ style.py           参考视频风格分析：切点 / 镜头时长 / BPM / 节拍 / 疑似慢动作段
├─ restyle.py         按参考节奏重组素材（节奏形状迁移、跳切、卡点、慢动作复制、参考原声）
├─ select.py          素材优先选段：击杀密度评分 + 时间桶均衡 + 预算内择优
├─ screen_filter.py   复活/观战界面检测（灰度 + 量化颜色数双阈值）
├─ motion.py          运动强度曲线 + 锚点扩窗 + 窗口内部收边（保住锚点）
├─ scoreboard.py      观战/回放比分锚点：扫描 N vs M → KillMark → Event
├─ kill_counter.py    个人击杀计数锚点：小剑旁数字 +1 检测（主锚点）
├─ score_eval.py      比分锚点时间戳误差（一对一匹配 + 误差分布，纯函数）
├─ audio.py           音轨提取与混音（CLI 与 Web 共用）
└─ testing/
   └─ synth.py        build_video(...) 合成时间轴已知的测试视频
```

### 关键接口约定

| 接口 | 输入 | 输出 | 副作用 |
| --- | --- | --- | --- |
| `probe()` | 文件路径 | `VideoMeta` | 无（只读） |
| `iter_frames()` | `VideoMeta`, fps | `Iterator[Frame]` | 起一个 ffmpeg 子进程，退出时回收 |
| `RapidOcrEngine.recognize()` | BGR ndarray | `OcrResult(items, elapsed_ms)` | 无 |
| `KeywordMatcher.match()` | `list[str]` | `Match`/`None` | 无 |
| `dedupe()` | `[Detection]` | `[Event]` | 无（纯函数） |
| `evaluate()` | 标注 CSV + 预测目录 | `EvalReport` | 无（纯函数） |
| `audit()` | 样本元数据 + 标注行 | `DatasetReport` | 无（纯函数） |
| `plan_clips()` | `[Event]` + ClipConfig + 时长 | `[ClipPlan]` | 无（纯函数） |
| `render()` | 视频 + 事件 + 配置 | `ClipResult` | 写片段、成片、报告 |
| `analyze()` | 路径 + 配置 + 输出目录 | `AnalyzeResult` | 写 `events.json` / `metrics.json` / 截图 |
| `diff_scores()` | `[(t, 比分或 None)]` | `[KillMark]` | 无（纯函数，比分状态机） |
| `scan_scoreboard()` | `VideoMeta` + fps/rect | `ScoreScan` | 起 ffmpeg 子进程读帧，结果可缓存 JSON |
| `merge_anchors()` | `[Event]` + `[KillMark]` | `[Event]` | 无（纯函数，≤2s 去重保留播报） |
| `trim_quiet_edges()` | `[MotionPoint]` + 窗口 + 锚点 | `HighlightWindow` | 无（纯函数，收边但保住锚点与最短时长） |
| `compare_marks()` | 预测 + 独立真值 `[KillMark]` | `ScoreEvalReport` | 无（纯函数，一对一匹配 + 误差分布） |

> 除 `analyze()` / `scan_scoreboard()` 外**全部是纯函数或无状态对象**，可独立单测。
> 344 项测试里纯逻辑部分秒级跑完，含真实 OCR / FFmpeg 的集成测试约 1 分钟。

## 3. 数据流

```
F1  probe        读分辨率/时长/fps/旋转 → 选 ROI profile（按画幅）
F2  sampler      ffmpeg -vf fps=N → rawvideo → numpy（不落盘、不整段载入）
F3  roi          按归一化坐标裁剪播报区（1080p/720p 同一套配置）
F4  gate         [可选，默认关] 局部对比度判"有没有字"
F5  ocr          RapidOCR(limit_side_len=320) → 文本 + 置信度
F6  matcher      关键词精确/模糊匹配 → (event_type, tier, score)
F7  dedupe       ① 同类型按时间窗合并 ② 级联抑制 + 起点回溯
F8  report       events.json / metrics.json / 截图
```

## 4. 两个关键设计决策

### 4.1 为什么 ROI 要在 OCR 之前裁

实测：RapidOCR 对 110×280 的小图耗时 **657ms**，把 `limit_side_len` 降到 320 后 **50ms**。
原因是默认会把短边放大到 736。先裁 ROI 再识别，是 13 倍的性能差，不是微优化。

### 4.2 为什么抽帧默认 2 FPS 而不是蓝图写的 1 FPS

播报常驻约 2 秒。1 FPS 只有 2 个采样点，OCR 抖动一次就整条漏掉；2 FPS 有 4~5 个点，
配合"同类型合并"不会产生重复事件。代价是解码量翻倍，但实测 1080p 仍有 12.4× 实时余量。

## 5. 扩展点（不改变现有代码即可扩展）

| 需求 | 做法 |
| --- | --- |
| 支持新机型/画幅 | 在 `configs/roi/profiles.yaml` 加 profile |
| 识别新事件（终结/超神） | 在 `configs/keywords.yaml` 加 `events` 条目 + `tier` |
| 调整级联策略 | 改 `configs/default.yaml` 的 `dedupe` 段 |
| 换 OCR 引擎 | 实现同签名的 `recognize()` 即可替换 `RapidOcrEngine` |
| 加音频辅助 | 在 `pipeline.analyze` 的帧循环旁挂一个 `audio_detector`，产出 `Detection` 后与 OCR 结果一起进 `dedupe()` |
| 接 SaaS | Worker 调 `analyze()`，把 `AnalyzeResult.events` 写库，输入输出改走对象存储 |

## 6. 未来 SaaS 架构（V0.4，未实现）

```
浏览器 ──①申请上传凭证──> FastAPI ──> 签发预签名 URL
   │                              │
   └──②直传对象存储（不经后端）────┘
                                  │
                         ③建任务（状态=queued）
                                  │
   Worker ──④取任务──> analyze() ──⑤写结果──> 对象存储 + DB
                                  │
   浏览器 <──⑥轮询状态/短签名下载────┘
```

要点：
- 大文件**不经过 API 进程**（避免长连接与内存爆掉）。
- 队列先用**数据库任务表 + 单 Worker 轮询**，不引入 Redis（许可证风险 + 初期无必要）。
- 视频 TTL 自动删除；对象存储私有桶 + 短时签名 URL。

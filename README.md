# KingClip

《王者荣耀》横屏录屏 → 自动识别击杀高光 → 按参考视频的节奏，剪成带 BGM 的成片（识别在后台，不往画面上烧字幕）。

**当前状态：可用的本地产品（引擎 + 剪辑 + 风格重组 + 图形界面）**

| 项 | 现状 |
| --- | --- |
| 自动化测试 | 单元测试与 CI 状态以 `docs/IMPLEMENTATION_REPORT.md` 最新阶段记录为准 |
| 能做什么 | 录屏 → 识别一血/连杀/团灭（POV）或读顶部比分（观战）→ 按参考节奏裁剪拼接 → 混 BGM → 预览导出 |
| 性能 | 1080p 下约 4~5× 实时（10 分钟录屏约 2 分钟出片），峰值内存 <200MB，纯 CPU |
| 准确率 | 3 段真实素材 / 6 个事件上 P=R=F1=1.0，但**样本量不足，不作为产品结论**，见 docs/TEST_REPORT.md |
| 真实长片 | 12 分钟观战录像已跑通：读取率 97.3% / 31 次击杀 → 73.90s 成片、踩拍 95%；独立路径交叉验证匹配 90.3%、最大时间误差 0.17s，但**目视发现 3 次误报**，见「观战 / 回放素材」 |
| 尚缺 | 真实多机型样本、可商用字体、竖版 9:16、变速与转场 |

---

## 最快上手（图形界面，双击即用）

1. 首次使用，双击运行 `启动.bat`（它会调用 `python -m kingclip web`）
2. 浏览器自动打开 `http://127.0.0.1:8000`
3. 把录屏拖进去 → **选「怎么找击杀」** → 选背景音乐 → 点「开始剪辑」→ 预览 → 导出

命令行等价写法：

```bash
python -m kingclip web              # 默认 8000 端口，自动开浏览器
python -m kingclip web --port 8010  # 端口被占用时
```

> 首次使用前需装依赖：`pip install -e ".[dev,web]"`，并确保 FFmpeg 在 PATH 中。

### 「怎么找击杀」怎么选

| 选项 | 适用素材 | 依据 |
| --- | --- | --- |
| **个人击杀计数**（默认） | 观战 / 回放录像 | 右上角小剑旁的数字，每次 +1 是一次击杀 |
| **团队比分 N vs M** | 对局录像，双方击杀都要 | 顶部比分变化 |
| **击杀播报文字** | 自己打的 POV 录屏 | 「二连击破」「团灭」等字样 |

选前两种时还能填「每个击杀截取 前 X 秒 / 后 Y 秒」（默认各 3 秒），
以击杀时刻为中心左右定长截取。一次计数跳变多个数字时会保留时间区间并标记需复核，不会假造逐个击杀时刻。
选「击杀播报文字」时该项自动隐藏，按事件类型窗口截取，并对播报显示滞后作 1.5 秒锚点补偿。

---

## 它做什么

```
MP4 录屏 → FFmpeg 流式抽帧 → 裁剪播报 ROI → OCR 识别 → 关键词匹配 → 去重/级联抑制 → events.json
```

识别的六类事件：

| event_type | 画面文字 | 说明 |
| --- | --- | --- |
| `first_blood` | 一血 | 全局唯一，高价值 |
| `double_kill` | 二连击破 | |
| `triple_kill` | 三连决胜 | |
| `quadra_kill` | 四连超凡 | |
| `penta_kill` | 五连绝世 | |
| `team_wipe` | 团灭 | 团队事件，独立计数 |

## 环境要求

| 项 | 要求 | 本机实测 |
| --- | --- | --- |
| 系统 | Windows 10/11 / Linux / macOS | Windows 11 |
| Python | ≥ 3.11 | 3.13.14 |
| FFmpeg | ≥ 6.0（需含 ffprobe） | 6.1.1 |
| GPU | **不需要** | 无独显，纯 CPU |
| 内存 | ≥ 2GB 可用 | 峰值 183MB |

## 安装

```bash
# 1. 建虚拟环境（路径不要含中文，原因见 docs/TEST_REPORT.md 的缺陷 #6）
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS

# 2. 装依赖（建议先配国内镜像）
pip install -e ".[dev]"
```

## 快速开始

```bash
# 0. 确认 FFmpeg 可用
ffmpeg -version

# 1. 看视频元数据
python -m kingclip probe data/sample.mp4

# 2. ★ 校准 ROI：导出预览图，肉眼确认黄框是否框住播报文字
python -m kingclip roi-preview data/sample.mp4 --frames 8
#    打开 out/sample_roi/*_full.jpg 检查；不对就改 configs/roi/profiles.yaml

# 3. 分析
python -m kingclip analyze data/sample.mp4

# 4. 只看事件 JSON
python -m kingclip analyze data/sample.mp4 --json
```

其他常用参数：

```bash
--fps 3                 # 提高抽帧率，减少漏检
--roi-profile phone_20x9  # 指定机型画幅
--no-gate               # 关闭门控（默认本来就关）
--max-frames 100        # 只处理前 100 帧，调试用
--screenshot-mode frame # 保存整帧而非 ROI 图
```

## 裁剪成片（V0.2）

```bash
# 先识别，再裁剪（默认读 out/<视频名>/events.json）
python -m kingclip analyze data/sample.mp4
python -m kingclip clip data/sample.mp4

# 自定义前后摇 / 只要片段不拼接
python -m kingclip clip data/sample.mp4 --pre 8 --post 5 --no-concat
```

产出：

```
out/<视频名>/clips/
├─ segments/seg_000_*.mp4    # 逐个片段
├─ highlights.mp4            # 拼接成片（H.264/AAC，8Mbps 上限）
└─ clip_report.json          # 每段的规划区间、实测时长、误差
```

默认可靠候选窗前后各 3 秒；播报锚点另向前补偿 1.5 秒显示滞后。
相邻候选窗口之间最多相隔 2 秒仍会合并，避免连续团战被切碎；合并片段保留源事件映射。码率上限 8 Mbps —— 1080p60 游戏画面
只靠 CRF 会到 15~20 Mbps，5 分钟集锦就 700MB+，没法分享。

每个片段开头会烧录事件标题（如「二连击破」）。`--no-subtitles` 关闭，`--font` 换字体。
**字体必须可商用**：默认的微软雅黑只适合本地预览，正式出片请换思源黑体（SIL OFL）。

## Web Demo（图形界面）

不习惯命令行就用这个：上传 → 自动识别剪辑 → 加背景音乐 → 预览 → 导出。

```bash
pip install -e ".[web]"
python -m uvicorn web.app:app --host 127.0.0.1 --port 8000
# 浏览器打开 http://127.0.0.1:8000
```

功能：
- 一次上传 1~8 段横屏录屏，按你选的锚点方式（个人击杀计数 / 团队比分 / 击杀播报）识别击杀
- **每段击杀左右定长截取**（可调），观战视角也能剪
- 背景音乐：**不内置任何音乐素材**（避免版权问题），可上传自己的音频，
  或上传一段带音乐的参考视频，自动抽取音轨作为 BGM
- 上传显示浏览器报告的实际请求字节进度；任务状态轮询会退避，临时断线后可手动重连
- 片段预览（支持拖动进度条）、一键导出 MP4；预览载入或解码失败时会提示下载备用方式
- 手机竖屏布局提供大尺寸触控选项、固定底部操作区，并避开系统安全区域
- 结果页可分享：`http://127.0.0.1:8000/?job=<任务ID>`
- 任务元数据保存在 `web_runs/jobs/.state/`；服务重启后已完成结果可恢复，未完成任务会标为中断且需重新提交。重复提交使用幂等标识避免创建重复任务

已知限制（demo 阶段，够用但别当生产系统）：
- 仅本机运行，无鉴权、无多用户隔离 —— 不要暴露到公网
- 任务串行执行（OCR 是 CPU 密集型，并发只会互相拖慢）
- 多段视频规格不一致时自动统一（缩放+补黑边，不裁画面），但画幅差异越大黑边越宽
- 成片保存在 `web_runs/jobs/` 下，不会自动清理
- 预览诊断只反映当前浏览器的载入/解码状态；本轮没有用真实手机验证播放兼容性

## 个人击杀计数锚点（推荐，2026-11-29 新增）

**这是个人击杀计数**：右上角 `⚔ N / ☠ N / ✋ N` 里小剑旁边的数字，
每次自己击杀 +1。它和顶部 `N vs M` 团队比分是两回事（后者两侧都会涨）。
若采样间隔内数字跳变多次，只输出一个带时间区间和复核标记的变化，不会均分并伪造多个精确时刻。

```bash
# 1. 扫描个人击杀计数，导出每次 +1 的时刻
python -m kingclip kills data/match.mp4 --save out/kills/match.kills.json

# 2. 以每个时刻为锚点，向左 3s / 向右 2s 各截一段，直接拼接
python -m kingclip restyle data/match.mp4 --style out/style/ref.style.json \
  --anchors kills --kills-file out/kills/match.kills.json \
  --kill-pre 3 --kill-post 2
```

`kills` 模式**不按参考节奏切碎、不做候选评分**：几个击杀就出几段，
每段长度 = `kill-pre + kill-post`。真实 12 分钟素材实测读到 8 次击杀（0→8），
读取率 99.9%，8 段锚点帧目视全是战斗画面。ROI 按 1920×1080 标定，
换画幅用 `--rect` 指定。

## 观战 / 回放素材：比分锚点（旧，仍保留）

POV 录屏靠击杀播报（「二连击破」「团灭」）定位高光。但**观战和回放视角不显示播报**：
实测一段 12 分钟观战录像用 `analyze` 只检出 2 段（9.8 秒），等于失效。
这类画面顶部有稳定的 `N vs M` 比分，每次击杀必变，可以当第二套锚点。

```bash
# 1. 扫一遍比分，导出击杀时刻（首次要全片扫，结果存 JSON 供复用）
python -m kingclip score data/spectator.mp4 --save out/score/spectator.score.json

# 2. 重组时复用这份击杀表，不再重复扫描
python -m kingclip restyle data/spectator.mp4 --style out/style/ref.style.json \
  --anchors score --score-file out/score/spectator.score.json
```

`score` 会打印扫描帧数、比分读取率、击杀次数与首末比分；读取率低于 50% 直接判失败，
不拿不可信的锚点硬剪。`--rect x,y,w,h` 可手动指定比分区域（归一化坐标），
不指定时先自动找一次「N vs M」，找不到就回退到 16:9 HUD 的默认位置。

`--anchors` 四种取值：

| 取值 | 行为 |
| --- | --- |
| `auto`（默认） | 播报够用就用播报；**长视频却几乎没有播报**才自动补比分 |
| `broadcast` | 只用播报，完全不扫比分（等同旧行为） |
| `score` | 只认比分，适合纯观战录像 |
| `both` | 两者合并，时间相近（≤2s）算同一次，保留信息更全的播报 |

全片扫描较慢，结果会缓存在 `out/score/<视频名>.score.json`，下次 `restyle` 自动复用。

**必须说清楚的限制**：比分只能证明「某队多了一个人头」，不知道是谁杀的、
是不是连杀，所以由它生成的事件 `tier` 恒为 1，不冒充二连/三连。
回放面板遮住比分、OCR 把 `0` 读成 `O` 时会漏读——靠单调性约束、历史峰值去抖
和形近字符归一兜住，宁可少记也不凭空造高光。但**仍会误报**：独立路径交叉验证时
目视确认过「比分没变却记了 3 次击杀」的情况（见 TEST_REPORT 4.18）。

可以用另一条独立路径（6fps + 完整检测层）生成参考真值，再算时间戳误差：

```bash
python -m kingclip score data/raw.mp4 --fps 6 --use-det --save out/score/truth.json
python -m kingclip score-eval --pred out/score/raw.score.json --truth out/score/truth.json
```

这不是真人标注，不能当 P/R/F1；差异大的时刻必须抽帧目视核对。

## 参考风格重组（实验性）

照着一段「剪得好」的参考视频的节奏，剪自己的素材。

```bash
# 1. 拆参考视频的剪辑语法（切点 / 镜头时长 / BPM / 节拍）
python -m kingclip style data/ref.mp4

# 2. 按这个节奏重组自己的录屏
python -m kingclip restyle data/my_match.mp4 --style out/style/ref.style.json
```

产出 `out/restyled/restyled.mp4`。

**成片长度 = min(素材可用量, 参考音乐时长, 你设的上限)**，参考负责节奏：

```
时长预算 10.0s（参考音乐 10.0s）     ← 谁先卡住就报谁
成片      8 刀，平均 1.25s/刀，共 10.00s
```

- 参考音乐 30 秒、素材只有 12 秒 → 出 12 秒，并标注「素材只够」
- 素材有 40 秒好画面、参考音乐 10 秒 → 出 10 秒，并标注「参考音乐」
- `--max-total 6` 手动压到 6 秒（默认 0 = 自动）

补齐时长的方式是**延长收尾镜头**而不是新增一刀——新增的切点不会落在节拍上。

旧行为（参考 7 个镜头就切 7 刀、总长 = 参考总长）保留为 `--rhythm copy`。

默认行为：
- **不烧字幕**：识别在后台跑，不往画面上盖「二连击破」这类字（用户看的是操作，不是标签）
- **不自动复制慢动作**：`kingclip style` 会标出「疑似慢动作段」（定格/片头也会命中，需人工确认），
  确认后加 `restyle --slow-copy` 才复制到成片；取一半源画面放慢，总时长不变。
  **只在合成样本上验证过，真实参考视频没有可验证的慢动作真值**
- **用运动强度决定每一波的宽度**（`--select motion`，默认）：播报定位置，画面动作量定起止，
  不再用「固定前 12 秒后 8 秒」把走路也剪进去；窗口内部还会再裁一次平静尾巴，
  但保住击杀锚点和最短 2.5 秒
- **选段按击杀数绝对优先**：评分 = 击杀数 0.55 + 击杀密度 0.20 + 动作 0.20 + 档次 0.05。
  所有 2~3 杀窗口都排在 1 杀之前；同样人头下优先短的（密度高）。
  **代价**：素材前段若击杀少就可能整段不入选——这是"击杀优先"的取舍，不是 bug
- **自动剔除复活/观战界面**：灰度低且颜色数少的灰屏窗口整段丢弃。
  局限：只占 1 秒左右的短暂灰屏可能漏过（占比阈值 25%），尚未做到逐帧剔除
- **背景音乐直接取自参考视频**（`--bgm none` 可关，`--bgm-volume` / `--game-volume` 调音量配比）
- **切点吸附到节拍网格**（`--no-snap` 可关）——参考视频 86% 的切点在鼓点上，
  不吸附的话只是"时长抄对了"，听着不燃

**当前只做节奏层**：切点位置、镜头长度、卡点。变速、转场、特效是第二层，尚未实现。
切点检测实测：合成纯色硬切 7/7 命中；真实王者录屏自建集锦 **5/5 命中、0 误报、误差 ≤25ms**。
重组后闭环回检能恢复 3/4 个切点（漏掉的那处两侧画面过于相似）。

## 评估（算准确率）

```bash
# 1. 先审计数据集：一致性、覆盖度、规模够不够
python -m kingclip dataset --samples data/samples --annotations data/annotations

# 2. 为未标注的样本生成待填骨架
python -m kingclip dataset --init data/annotations/to_annotate.csv

# 3. 用人工标注对比识别结果，输出 P/R/F1/漏检率/重复率
python -m kingclip evaluate \
  --annotations data/annotations/labels.csv \
  --pred out \
  --tolerance 3.0
```

`dataset` 会提前暴露四类会让指标悄悄失真的问题：标注指向不存在的视频、样本没标注、
时间越界、样本全是同一分辨率。标注格式见 [docs/EVALUATION.md](docs/EVALUATION.md)。

## 输出

```
out/<视频名>/
├─ events.json        # 完整结果（事件 + 配置 + 指标 + 错误）
├─ metrics.json       # 仅性能指标
└─ screenshots/       # 每个事件一张图
```

`events.json` 结构：

```jsonc
{
  "schema_version": "1.0",
  "video":  { "width": 1280, "height": 720, "duration_sec": 40.0, "fps": 30.0, ... },
  "config": { "fps": 2.0, "roi_profile": "default_16x9", ... },
  "events": [
    {
      "timestamp": 6.0,          // 事件起点（秒）；级联时回退到第一次播报
      "end_timestamp": 9.0,      // 播报消失时间
      "event_type": "triple_kill",
      "label": "三连决胜",
      "tier": 3,                 // 连杀阶数，用于级联抑制
      "confidence": 0.982,       // 匹配相似度 × OCR 置信度
      "raw_text": "三连决胜",
      "frame_index": 12,
      "screenshot_path": "out/.../screenshots/xxx.jpg",
      "needs_review": false,     // 低置信度时置 true，便于人工复核
      "merged_count": 11,        // 合并了多少帧的同一播报
      "merged_from": ["double_kill"]  // 被并进来的低阶事件
    }
  ],
  "metrics": { "elapsed_sec": 5.56, "ocr_avg_ms": 30.0, "peak_memory_mb": 162.9, ... },
  "errors": []
}
```

## 设计要点

1. **引擎是纯函数库**：`analyze()` 不碰数据库、不发网络请求，CLI / 未来 Worker / FastAPI 都只是调用方。
2. **流式抽帧**：FFmpeg → rawvideo 管道 → numpy，内存占用与视频时长无关（10 分钟视频峰值 183MB）。
3. **ROI 归一化坐标**：配置用 0~1 比例，1080p / 720p / 2K 共用一套，换机型只改 YAML。
4. **连杀级联抑制**：一次团战会依次播「二连→三连→四连」，只保留最高阶，并把起点回退到第一杀。
5. **模糊容错**：OCR 错字（"二连击玻"）仍可命中；但 2~3 字短词强制精确匹配，避免误报。
6. **不假装成功**：单帧 OCR 失败不会中断整段视频，错误逐条写进 `errors[]`。

## 已知限制

- **可信准确率仍未建立**：只有 3 段短素材 / 6 个事件，且标注来自 OCR 扫描（循环验证）；
  需 ≥10 段完整对局 + 真人逐帧标注才算数（ROADMAP P1.5b）。
- ROI 坐标已用真实 1080p 素材人工校准，但只覆盖 16:9 横屏；20:9 / 4:3 未验证。
- 观战/回放素材只能靠比分定位击杀，时间精度受扫描帧率限制（2fps ≈ ±0.25s），且不知道连杀档次。
- 仅支持横屏、单条播报区域；竖屏 / 多区域 UI 未支持。
- 不识别「终结」「超神」「助攻」等事件（关键词表可扩展）。
- 门控（`gate.enabled`）默认关闭：真实游戏画面背景纹理丰富，局部对比度门控无法有效过滤。
- 暂不含音频分析、剪辑、SaaS（属 V0.2+）。

## 测试

```bash
python -m pytest -q                 # 全部 405 项
python -m pytest -m "not slow" -q   # 跳过需要真实 OCR 的集成测试
ruff check src tests
```

详见 [docs/TEST_REPORT.md](docs/TEST_REPORT.md)。

## 文档

| 文件 | 内容 |
| --- | --- |
| [docs/PRD.md](docs/PRD.md) | 产品需求与版本范围 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 架构、模块接口、数据流 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 路线图与当前进度 |
| [docs/TEST_REPORT.md](docs/TEST_REPORT.md) | 真实测试结果与缺陷记录 |
| [docs/EVALUATION.md](docs/EVALUATION.md) | 评估口径：标注格式、匹配规则、指标定义 |
| [docs/LICENSES.md](docs/LICENSES.md) | 依赖许可证清单 |
| [docs/SECURITY.md](docs/SECURITY.md) | 安全与隐私策略 |
| [docs/00_审查与实施计划.md](docs/00_审查与实施计划.md) | 首轮环境审查与实施计划 |

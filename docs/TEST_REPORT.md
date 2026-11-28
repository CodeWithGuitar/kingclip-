# 测试报告 —— V0.1 高光识别引擎

> 报告日期：2026-11-28
> 结论：**核心链路可运行，53 项自动化测试全绿；真实录屏准确率未验证（无样本）**

---

## 1. 测试环境

| 项 | 值 |
| --- | --- |
| OS | Windows 11（用户目录含中文：`Admin（无密码）`） |
| CPU | Intel Tiger Lake，8 核 |
| 内存 | 15.8GB（实测可用 6.9GB） |
| GPU | **无**（纯 CPU 推理） |
| Python | 3.13.14（venv 位于 `D:\2026-11-28-22-39-11\.venv`） |
| FFmpeg | 6.1.1-essentials（gyan.dev，GPL 构建） |
| onnxruntime | 1.32.0（CPUExecutionProvider） |
| OpenCV | 5.1.0（headless） |
| RapidOCR | 3.10.0（模型：PP-OCRv6_det_small / ch_ppocr_mobile_v2.0_cls / PP-OCRv6_rec_small，随包内置） |
| NumPy | 2.5.5 |
| Pydantic | 2.14.4 |

---

## 2. 测试策略（为什么用合成样本）

**没有真实录屏样本**，因此分两层验证：

| 层次 | 用什么东西 | 能证明什么 | 不能证明什么 |
| --- | --- | --- | --- |
| 单元测试 | 构造数据、纯逻辑 | 匹配、去重、坐标换算、容错的**正确性** | 真实画质下的表现 |
| 集成测试 | `kingclip.testing.synth` 生成的**时间轴已知**的 MP4 | 解码→抽帧→ROI→OCR→去重**端到端真的通** | 真实 UI、真实字体、真实压缩下的**准确率** |

合成样本由本仓库代码生成（`src/kingclip/testing/synth.py`），时间轴写进 `.truth.json`，因此可以**机器校验**而不是肉眼看着像。
合成样本 → 只能证明"逻辑对"，**不能**用来宣称 ≥90% 准确率。真实准确率必须在真人录屏 + 人工标注上测（见 ROADMAP 的 P1.5）。

---

## 3. 单元 / 集成测试结果

```
$ python -m pytest -q
.....................................................                    [100%]
53 passed
```

| 测试文件 | 用例数 | 覆盖内容 |
| --- | --- | --- |
| `tests/unit/test_keywords.py` | 13 | 六类关键词精确匹配、错字模糊命中、无关文本不误报、短词强制精确、多框拼接、全半角归一 |
| `tests/unit/test_dedupe.py` | 10 | 同类型合并、置信度取最优、超窗分离、级联抑制、起点回溯、tier 0 不被抑制、窗口边界、开关关闭 |
| `tests/unit/test_roi.py` | 10 | 归一化坐标换算（720p/1440p）、越界裁剪、非法 ROI 拒绝、按名称/画幅选配置、无匹配回退 |
| `tests/unit/test_probe.py` | 5 | 元数据读取、文件不存在/空文件/非视频的异常路径 |
| `tests/unit/test_gate.py` | 4 | 空白 ROI 判无字、文字 ROI 判有字、量级差异、空数组安全 |
| `tests/integration/test_pipeline_synthetic.py` | 11 | 端到端事件数/类型/时间戳、级联合并、JSON schema、metrics、截图落盘、孤儿截图清理、1 FPS 降采样 |
| **合计** | **53** | |

Lint：`ruff check src tests` → **All checks passed**。

---

## 4. 端到端实测（真实运行，非模拟）

### 4.1 720p / 40s 合成录屏

真值时间轴：`二连击破 6–9s`、`三连决胜 9.5–12s`、`团灭 20–23s`、`一血 30–32.5s`、`二连击玻 34–36.5s`（最后一条故意错一个字）

```
$ python -m kingclip analyze data/generated/synthetic_40s.mp4

── 性能 ────────────────────────────────
  总耗时    5.56s   实时倍率 7.46x
  抽帧      80 帧（门控丢弃 0，OCR 80）
  OCR      单帧均值 30.0ms
  峰值内存  162.9MB   CPU 8 核

── 事件 ────────────────────────────────
        时间  类型              置信度    合并  原文
      6.00  triple_kill   0.982    11  三连决胜
     20.00  team_wipe     1.000     6  团灭
     30.00  first_blood   1.000     5  一血
     34.00  double_kill   0.999     5  二连击玻
```

**判定：4/4 符合预期。** 其中：
- `二连击破` + `三连决胜` 被正确合并为一个 `triple_kill @6.00s`（`merged_count=11`、`merged_from=["double_kill"]`），起点回退到第一杀 —— 级联抑制生效。
- `二连击玻` 错一个字仍被识别为 `double_kill` —— 模糊容错生效。

### 4.2 1080p / 120s 合成录屏（性能压测）

真值：`二连击破 10s`、`团灭 30s`、`三连决胜 60s`、`一血 95s`

```
$ python -m kingclip analyze data/generated/synthetic_1080p_120s.mp4

  总耗时    9.68s   实时倍率 12.4x
  抽帧      240 帧（门控丢弃 0，OCR 240）
  OCR      单帧均值 22.2ms
  峰值内存  183.3MB

     10.00  double_kill   1.000     6  二连击破
     30.00  team_wipe     1.000     6  团灭
     60.00  triple_kill   0.964     6  三连决胜
     95.00  first_blood   0.999     6  一血
```

**判定：4/4 符合预期，时间戳零偏差。**

### 4.3 性能换算

| 指标 | 目标 | 实测 | 结论 |
| --- | --- | --- | --- |
| 吞吐（1080p） | ≥3× 实时 | **12.4×** | 达标 |
| 10 分钟 1080p 视频耗时 | ≤3.5 分钟 | **约 48 秒**（按 12.4× 折算） | 达标 |
| 峰值内存 | ≤1.5GB | **183MB** | 达标 |
| GPU 依赖 | 无 | 无 | 达标 |

> 注：以上为合成画面（大面积平滑背景、文字清晰）的数据。真实录屏背景更复杂、压缩更重，OCR 耗时可能上升，但**耗时主要取决于 ROI 像素数而非画面复杂度**，预计波动不大。

---

## 5. 开发过程中发现并修复的 7 个真实缺陷

如实记录，这些不是"为了填报告"编的，都是运行时真实报错或测试真实失败。

| # | 现象 | 根因 | 修复 | 验证 |
| --- | --- | --- | --- | --- |
| 1 | 单帧 OCR 耗时 **657ms**，10 分钟视频要 13 分钟 | RapidOCR 默认 `limit_side_len=736`，把 110×280 的小 ROI **放大 2.6 倍**再检测 | 设为 `320`；实测降到 **50ms**。仅识别层（跳过检测）可到 15ms，但会牺牲位置鲁棒性，未采用 | `bench-ocr` 对比：657→50ms |
| 2 | 所有含文字的帧报 `ValueError: truth value of an array is ambiguous`，27 帧全崩 | `getattr(out,"boxes",None) or []`，而 `boxes` 是 **numpy 数组**，`or` 触发逐元素真值判断 | 改成显式 `is None` 判断 | 错误数 27 → 0 |
| 3 | 跑完 **0 个事件**，但无任何报错（最危险的一类静默失败） | `analyze()` 的 `matcher` 参数默认 `None` 时没有默认加载关键词表，匹配全被跳过 | `if matcher is None: matcher = load_keywords(cfg)` | 0 → 4 个事件 |
| 4 | 抽帧 80、OCR 0，**播报帧全被门控丢弃** | 阈值 `min_text_ratio=0.012`，而实测播报帧只有 **0.0086**、空帧 0.0 | 阈值降到 0.002，**并将门控默认关闭**——真实游戏 ROI 背景是活的游戏画面，局部对比度门控会几乎放行全部帧，该启发式在真实场景不成立 | 单测 + 40s 样本 |
| 5 | 截图目录 **0 张图**（集成测试暴露） | `cv2.imwrite` 在 **非 ASCII 路径**（`C:\Users\Admin（无密码）\...`）下静默失败，只返回 False 不抛异常 | 改用 `cv2.imencode` + `Path.write_bytes`（封装为 `imwrite_unicode`） | 0 → 4 张，8.7~13KB |
| 6 | `peak_memory_mb` 恒为 `-1.0` | ctypes 调用未声明 `argtypes`，64 位进程句柄被截断成 32 位，`GetProcessMemoryInfo` 失败 | 显式声明 `argtypes` / `restype` | -1.0 → 183.3MB |
| 7 | 控制台被 RapidOCR 的 INFO/WARNING 刷屏 | `RapidOCR()` 构造时会把 logger 级别**重置回 INFO**，import 后设置无效 | 构造完成后再压到 ERROR | 输出干净 |

环境类问题（非代码缺陷）：
- `pip install -e .` 报 `Cannot import 'setuptools.build_meta'` —— Python 3.13 venv 不再预装 setuptools，补装即可。
- 阿里云 PyPI 镜像响应 8 秒触顶，大包需拆分逐个安装。

---

## 6. 未验证 / 已知限制

| 项 | 状态 | 影响 |
| --- | --- | --- |
| **真实录屏准确率** | ❌ 未验证 | 无法确认 ≥90% 目标；ROI 坐标是估计值 |
| 真实 HUD 下的 ROI 位置 | ❌ 未验证 | 可能整体偏移，需 `roi-preview` 校准 |
| 不同机型 / 画幅 / 压缩质量 | ❌ 未验证 | 只有 16:9 合成样本 |
| 播报被技能特效遮挡 | ❌ 未验证 | 可能漏检 |
| 竖屏录屏 | ❌ 不支持 | 不在 V0.1 范围 |
| 音频辅助定位 | ❌ 未实现 | 属 V0.2 增量 |
| OpenCV 5.1 大版本兼容性 | ⚠️ 仅验证了本项目用到的 API | 升级风险已记录 |

---

## 7. 复现方式

```bash
# 单元测试（秒级，不需要视频）
python -m pytest -m "not slow" -q

# 全部测试（含真实 OCR，约 40s）
python -m pytest -q

# 生成合成样本并端到端跑一遍
python -c "from kingclip.testing.synth import build_video; build_video('data/generated/synthetic_40s.mp4')"
python -m kingclip analyze data/generated/synthetic_40s.mp4

# 单图 OCR 性能基准
python -m kingclip bench-ocr data/generated/synthetic_40s.truth.json  # 需换成图片路径
```

---

## 8. 下一步验证计划（需要真实样本）

1. 收集 ≥10 段真人录屏（不同机型/画质/帧率）。
2. 用 `roi-preview` 校准 ROI，必要时新增 profile。
3. 人工标注每个播报的起止时间与类型（CSV）。
4. 跑 `analyze`，用标注集算 Precision / Recall / F1 / 漏检率 / 重复率。
5. 把实测值补进本报告的第 4 节，**不达标就写不达标**。

# ChatGPT 接手说明

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> **这份文档的目标：让 ChatGPT 在不读本次对话记录的前提下，独立理解 KingClip 的真实状态并继续推进。**

---

## 一、30 秒理解 KingClip

KingClip 是一个**《王者荣耀》录屏自动剪高光**的工具。
用户在网页上传录屏 → 程序识别击杀时刻 → 自动裁剪拼接 → 混 BGM → 出成片。

**当前它是什么**：一个功能扎实、但**只在本地跑**的工具。
**当前它不是什么**：不是 SaaS —— **没有数据库、没有用户、没有支付**。

**最重要的一个判断**：
> 项目的**技术内核（识别与剪辑）已经很成熟**，405 项测试、真实素材验证过；
> 而**产品外壳（Web 任务系统）几乎是空的**。
> 所以你的工作不是"重写这个项目"，而是**给一个可靠的引擎加上产品外壳**，
> 并且**先验证这个引擎在真实世界到底准不准**。

---

## 二、读代码的顺序（建议，2 小时内可完成全貌）

| 顺序 | 文件 | 读它为了知道 |
| --- | --- | --- |
| 1 | `README.md` | 用户视角怎么用、有哪些能力 |
| 2 | `handoff/项目总览.md` | 产品定位与原则 |
| 3 | `handoff/当前开发状态.md` | **哪些是真的、哪些是计划**（最重要） |
| 4 | `docs/TEST_REPORT.md` | **23 个真实缺陷及其修复** —— 里面有大量"为什么不能这么写"的教训 |
| 5 | `src/kingclip/cli.py` | 全部能力入口（13 个子命令） |
| 6 | `src/kingclip/kill_counter.py` | **主锚点**：个人击杀计数（小剑旁数字） |
| 7 | `src/kingclip/scoreboard.py` | 团队比分锚点 |
| 8 | `src/kingclip/select.py` + `motion.py` | 选段评分与窗口生成 |
| 9 | `src/kingclip/restyle.py` + `style.py` | **差异化能力**：参考风格重组 |
| 10 | `web/jobs.py` + `web/app.py` | 产品外壳现状（要重做的部分） |
| 11 | `web/static/*` | 前端（原生 JS/CSS，无构建链） |

**读代码时的三个坑**：
1. `docs/TEST_REPORT.md` 里的"实测"和"计划"是分开的，**别把前者当后者**。
2. `scoreboard.py`（团队比分）和 `kill_counter.py`（个人计数）是**两套不同的锚点**，
   历史上曾被混淆过一次（把团队比分当"击杀数"做了几轮评分权重，白干）。
   **动手前先确认你要的是哪个。**
3. 合成样本（`testing/synth.py`）与 ROI 配置是同步演进的，**合成测试全绿 ≠ ROI 定位正确**。

---

## 三、第一周该做什么（按此顺序）

### Day 1：跑起来 + 建立可信基线的准备

```bash
# 1. 环境（Windows）
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# 或手动：pip install -e ".[dev,web]"

# 2. 验证
python -m pytest -q                    # 期望 405 passed
ruff check src tests                   # 期望 All checks passed

# 3. 跑通一个真实任务
python -m kingclip web --host 0.0.0.0  # 手机可访问
```

**然后立刻开始收集真实样本**（这是最耗时、最容易被推迟、但最关键的事）：
- 目标：≥10 段**完整对局**录屏，覆盖 1080p/720p、30/60fps、19.5:9 全面屏、低码率、技能特效遮挡
- 每段需要真人逐帧标注（**标注者不能看到引擎输出**，否则就是循环验证）
- ≥50 个事件
- 标注格式见 `docs/templates/annotations.example.csv` 与 `docs/EVALUATION.md`

> ⚠️ **标注是瓶颈**。视频可以网上找，标注需要人或高质量工具。
> 这一步做不出来，后面所有商业化投入都是赌博。

### Day 2-3：修 P0 缺陷（不要碰架构）

按《半成品缺陷审查》：
- **D-05** 移动端横向溢出（`web/static/style.css`，约 0.5 天，收益最高）
- **D-01** 加 LICENSE
- **D-12** CI 去掉 `continue-on-error: true`
- **D-04** `.env` 要么接入要么标注为占位

### Day 4-5：锚点准确率

- **D-09** `score` 误报 → 加「连续两帧确认」
- **D-10** 灰屏逐帧剔除
- **D-08** `kills` ROI 移入配置
- **D-11** 慢动作真实素材验证（若拿不到样本，保持默认关闭）

### Day 6-7：可信基线报告

跑 `kingclip evaluate` 得到**真实的** P/R/F1，写回 `docs/TEST_REPORT.md`。
**不达标就写不达标。** 这是项目最重要的一个数字。

---

## 四、五个必须知道的风险

| # | 风险 | 后果 | 应对 |
| --- | --- | --- | --- |
| 1 | **产品是否成立尚未验证**（M2 未过） | 全部商业化投入可能白做 | **先做真人标注基线，再谈架构** |
| 2 | **无鉴权、无数据库** | 上公网 = 任意人可下载他人视频 | 阶段 C 补齐，别提前暴露公网 |
| 3 | **上传视频永不删除** | 磁盘膨胀 + 隐私承诺落空 | 阶段 C 加 TTL；对外承诺前必须先实现 |
| 4 | **FFmpeg 是 GPL 构建** | 将来做桌面客户端分发会触发 GPL 义务 | 服务端自用无碍；**分发前必须换 LGPL 构建**（见 `docs/LICENSES.md`） |
| 5 | **无 LICENSE 且仓库公开** | 别人不能用、也不能安全分发 | 立刻补 |

---

## 五、三条"不要做"

1. **不要重写引擎层。** 它有 405 项测试和真实素材数据，重写等于从零开始。
2. **不要现在上支付和微服务。** ROADMAP 自己写着「不提前搭微服务」「不为了看起来完整而加功能」。
   50 个内测用户量级，单 Worker + DB 队列足够。
3. **不要为了"看起来完成度高"而写空壳。** 本项目的历史里，
   合成样本全绿但 ROI 是错的、评分权重改了但用错了锚点 —— 这两个坑都踩过。
   **宁可标注为"未实现"，也不要写假实现。**

---

## 六、你可以直接用的现成资产

| 想要的能力 | 现成工具 | 怎么用 |
| --- | --- | --- |
| 评估准确率 | `kingclip evaluate` | `evaluate --annotations <csv> --pred out --tolerance 3.0` |
| 审计样本质量 | `kingclip dataset` | `dataset --samples data/samples --annotations data/annotations` |
| 校准 ROI | `kingclip roi-preview` | `roi-preview <video> --at <播报秒数>` → 看黄框 |
| 生成带真值的测试视频 | `scripts/make_sample.py` | 可指定时长/分辨率，产出 `.truth.json` |
| 交叉验证锚点时间戳 | `kingclip score-eval` | 用独立路径生成真值，算误差分布 |
| 生成候选真值标注骨架 | `kingclip dataset --init <csv>` | 自动生成待填骨架 |

---

## 七、常用命令速查

```bash
# 识别（POV 录屏）
python -m kingclip analyze <video>

# 个人击杀计数（观战/回放）
python -m kingclip kills <video> --save out/kills/x.kills.json

# 参考风格重组（核心差异化）
python -m kingclip style <ref.mp4>
python -m kingclip restyle <素材.mp4> --style out/style/ref.style.json \
  --anchors kills --kill-pre 3 --kill-post 2

# 网页（手机可访问）
python -m kingclip web --host 0.0.0.0 --port 8000

# 测试
python -m pytest -q
python -m pytest -m "not slow" -q
ruff check src tests
```

---

## 八、交接包清单

```
handoff/
├─ 项目总览.md              ← 你应该先读这个
├─ 当前开发状态.md          ← 「已实现/未实现」的唯一权威
├─ 项目技术架构.md          ← 分层、数据流、API、数据模型建议
├─ 项目目录结构.md          ← 每个文件干什么
├─ 半成品缺陷审查.md        ← 22 条缺陷，带文件行号与复现方式
├─ UI与交互问题清单.md      ← 21 条 UI 问题，带截图证据
├─ 运行与部署指南.md        ← 已实测过的命令
├─ GitHub交接说明.md        ← 仓库/提交/CI/协作规范
├─ 数据库与接口说明.md      ← API 全量 + 数据库现状（诚实标注未实现）
├─ 下一阶段开发建议.md      ← 保留/重做/优化 三分类
├─ ChatGPT接手说明.md       ← 本文
├─ CHANGELOG.md            ← 交接包版本记录
├─ screenshots/             ← 8 张页面/CLI 截图
└─ KingClip_Handoff_v1.0.zip  ← 完整包（源码+文档+截图）
```

**最后一句**：
> 这个项目最大的风险不是代码质量，是**它在"能不能被市场接受"这件事上还没被验证过**。
> 引擎做得再好，如果真实用户的录屏上识别不准、或者剪出来的片子他们不想发，
> 一切都要重来。所以请**优先做那件事**：找到真实用户、拿到真实素材、拿到真实反馈。

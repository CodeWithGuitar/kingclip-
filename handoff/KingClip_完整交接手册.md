# KingClip 完整交接手册

> 单文件完整版 · 生成日期 2026-12-01 · 基线提交 `16c6d1d`（交接包 v1.2）
> 仓库 `https://github.com/CodeWithGuitar/kingclip-` · 本手册替代此前分散的 13 份文档
>
> **本文档如实区分「已实现并验证」与「计划中」**，未实现的功能一律标注，不会美化。

---

## 目录

| 章 | 内容 | 读者 |
| --- | --- | --- |
| 0 | 如何使用本手册 | 全部 |
| 1 | 项目总览：定位、客群与产品原则 | 全部 |
| 2 | 当前开发状态：已实现 / 部分完成 / 未实现 | **全部（最重要）** |
| 3 | 技术架构：分层、数据流与扩展点 | 开发者 |
| 4 | 项目目录结构与逐文件职责 | 开发者 |
| 5 | **源码模块详解**（接口 / 算法 / 踩过的坑） | 开发者 |
| 6 | 界面与交互：页面构成、流程与问题清单 | 产品 / 设计 |
| 7 | 半成品缺陷审查（三视角，22 条） | 产品 / 技术负责人 |
| 8 | 数据库与接口（现状 + 建议模型 + API） | 开发者 |
| 9 | **API 完整参考 + 配置逐条 + 术语表 + 测试明细** | 开发者 |
| 10 | 运行与部署指南 | 接手者 |
| 11 | GitHub 交接说明 | 接手者 |
| 12 | 问题复现指南（12 条） | 接手者 / QA |
| 13 | **开发决策史与教训** | **接手者（避免重走弯路）** |
| 14 | 下一阶段开发建议 | 技术负责人 |
| 15 | ChatGPT 接手说明 | AI 接手者 |

## 第 0 章　如何使用本手册

> **v1.1** · 2026-11-30 · 基线提交 `16c6d1d` · 仓库 `https://github.com/CodeWithGuitar/kingclip-`

这是一份可以让**不了解历史对话的 AI 或工程师**独立接手 KingClip 的完整资料。

---

## 从哪开始读

| 你的身份 | 先读 | 再读 |
| --- | --- | --- |
| **ChatGPT / 接手开发者** | `ChatGPT接手说明.md` | `当前开发状态.md` → `下一阶段开发建议.md` |
| **产品负责人** | `项目总览.md` | `当前开发状态.md` → `UI与交互问题清单.md` |
| **投资人 / 评估** | `项目总览.md` | `当前开发状态.md` → `半成品缺陷审查.md` |
| **Copilot（要做工程）** | `项目技术架构.md` | `项目目录结构.md` → `GitHub交接说明.md` |
| **要复现问题** | `问题复现指南.md` | `半成品缺陷审查.md` |

---

## 资料包内容

### 文档（13 份）

| 文件 | 内容 |
| --- | --- |
| `项目总览.md` | 产品定位、目标客群、六条产品原则、技术内核 |
| `当前开发状态.md` | **已实现 / 部分完成 / 未实现** 全量清单（含真实准确率现状） |
| `项目技术架构.md` | 分层架构、三种锚点的数据流、API 全量、建议数据模型、扩展点 |
| `项目目录结构.md` | 完整目录树 + 每个重要文件的作用 |
| `半成品缺陷审查.md` | **22 条缺陷**，含文件行号、复现方式、影响、建议 |
| `UI与交互问题清单.md` | **21 条 UI 问题**，含截图证据与修复建议 |
| `问题复现指南.md` | **12 条复现步骤**（含命令与预期输出） |
| `运行与部署指南.md` | 环境、安装、启动、测试、配置、部署现状、**实测验证记录** |
| `GitHub交接说明.md` | 仓库、分支、26 个提交、CI、协作规范、Copilot 分工建议 |
| `数据库与接口说明.md` | API 全量文档 + **数据库现状（诚实标注未实现）** + 建议数据模型 |
| `下一阶段开发建议.md` | **保留 / 重做 / 优化** 三分类 + 三阶段路线 + 明确不要做的事 |
| `ChatGPT接手说明.md` | 读码顺序、第一周计划、五个风险、三条不要做 |
| `CHANGELOG.md` | 交接包版本记录 + 项目开发里程碑 |

### 截图（8 张，`screenshots/`）

| 文件 | 内容 |
| --- | --- |
| `01-desktop-home.png` | 桌面版首页（1280px） |
| `02-mobile-home.png` | **移动端首页（390px）—— 可见横向溢出被裁切** |
| `03-result-page.png` | 结果页（播放器 + 片段列表 + 导出按钮） |
| `04-mobile-result.png` | 移动端结果页（工具未能渲染出结果，见 UI-02） |
| `05-desktop-progress.png` | 进度页（击杀 K1~K8 列表） |
| `06-error-state.png` | 错误态（失败信息与引导文案） |
| `07-cli-help.png` | `kingclip --help` |
| `08-cli-restyle.png` | `kingclip restyle --help`（含新增锚点参数） |

### 源码

包含 `src/kingclip/`（引擎）、`web/`（Web）、`tests/`（405 项测试）、`configs/`、`docs/`、
`scripts/`、`.github/`、`pyproject.toml`、`.env.example`、`启动.bat`、原始资料包 `00_资料包/`。

---

## 三条最重要的结论

1. **引擎层是资产，不要重写。** 405 项测试、真实素材验证、踩拍 95%。
2. **产品层是空的。** 零数据库代码、零鉴权、零支付。`web/jobs.py` 建议重做而非打补丁。
3. **产品是否成立还没被验证。** M2（真实准确率报告）至今未完成 ——
   这是比写任何代码都更该先做的事。

---

## 安全声明

- 资料包内**不含任何真实密钥**（已自动扫描确认）；`.env.example` 全为占位值。
- 真实游戏录屏**未随包分发**（版权归腾讯游戏及原主播），来源记录见 `data/samples/SOURCES.txt`。
- 未修改任何业务代码；本次对仓库的唯一改动是 `.gitignore` 增加一行 `handoff/`。


---

## 第 1 章　项目总览：定位、客群与产品原则

> 交接资料包 v1.0 · 生成日期 2026-11-30 · 仓库 `https://github.com/CodeWithGuitar/kingclip-`
> 本文档基于对仓库的完整实测盘点，非产品宣传材料。**未实现的功能在本文档中一律标注为「未实现」**。

---

## 1. 产品定位

KingClip 是一个面向**王者荣耀玩家、游戏主播和视频创作者**的 AI 自动高光识别与视频剪辑 SaaS 产品。

**核心商业方向**

| 客群 | 需求 | 付费意愿 |
| --- | --- | --- |
| 普通玩家 | 免费体验、自动找到精彩击杀、快速生成可发布的高视频 | 低，导流层 |
| 专业创作者 | 批量处理、精准识别、自动剪辑、精细化模板、高质量导出 | **高，核心收入来源** |
| 游戏主播 | 直播回放自动切条、素材二次利用 | 中高 |

初期**只支持王者荣耀**，跑通后再考虑其他游戏。

**商业模式**：网页 SaaS + 会员订阅。参考定价假设（来自原始资料包，尚未验证）：免费版每月 3 次 / 10 分钟；普通版 ¥19.9/月；高级版 ¥39.9/月。**当前代码中没有任何计费逻辑**，定价仅为假设。

---

## 2. 六条产品原则（不可妥协）

1. **不能只是一个普通视频剪辑网站** —— 核心竞争力是自动识别长时间游戏录屏中的精彩瞬间。
2. **让用户尽可能少操作**，就能获得可以发布的高质量视频。
3. **产品界面要有专业 SaaS 产品的质感**，不能是"工程 Demo 感"。
4. **必须真正可用**，不能只有漂亮页面。
5. **架构需要支持未来商业化和功能扩展**。
6. **不自欺**：所有结论必须区分「已验证」和「待验证」，实测不达标就写不达标。

---

## 3. 技术内核：识别引擎

产品的技术护城河在 `src/kingclip/` —— 一个**不依赖 Web 框架的纯函数引擎库**，CLI 与 Web 共用同一套逻辑。

### 三种高光锚点（素材类型不同，用的锚点也不同）

| 锚点 | 读什么 | 适用素材 | 状态 |
| --- | --- | --- | --- |
| `broadcast` | 击杀播报文字（「二连击破」「团灭」） | 自己打的 POV 录屏 | 已实现，真实素材验证有限 |
| `kills` | 右上角小剑旁的**个人击杀计数**，每次 +1 算一次击杀 | **观战 / 回放录像** | 已实现，真实 12 分钟素材验证 8/8 |
| `score` | 顶部 `N vs M` **团队比分**变化 | 对局录像，双方击杀都要 | 已实现，真实素材验证 31 次 |

> ⚠️ 重要语义澄清（2026-11-29 用户纠正）：`kills` 读的数字**只统计「我方」击杀**，不是全场。
> 交叉验证：31 次比分变化中 7 次与剑计数同步，其余 24 次是对方击杀。同一素材剑计数封顶在 8，是正确行为而非漏读。

### 参考风格重组（差异化能力）

给一段「剪得好」的参考视频，系统拆解其剪辑语法并复刻：

- **切点检测**（自适应阈值）→ 镜头时长序列 → **BPM 与节拍网格**
- 按参考的**节奏形状**重组自己的素材（长短交替保留，镜头数不被参考锁死）
- **卡点吸附**：切点吸附到节拍网格（真实素材实测踩拍 95%）
- **窗口内部收边**：裁掉两端低动作帧，但保住击杀锚点与最短时长
- **慢动作复制**：检测参考视频疑似慢动作段并复制倍率（**仅合成样本验证过**）

---

## 4. 当前交付形态

| 形态 | 入口 | 状态 |
| --- | --- | --- |
| 命令行 | `python -m kingclip <子命令>` | 完整可用，11 个子命令 |
| 本地网页 | `python -m kingclip web`（或双击 `启动.bat`） | 可用，单机单用户 Demo |
| 网页 SaaS | — | **未实现**，无数据库、无鉴权、无计费 |

---

## 5. 现状一句话总结

> **引擎层（识别 + 剪辑 + 卡点）已经能真实出片，且在真实素材上跑通；产品层（数据库、用户、支付、模板体系、多用户隔离）几乎完全空白。**
> 当前是"可用的本地工具 + 单机网页 Demo"，距离可对外收费的 SaaS 还差一整个产品层。

详细功能清单见《当前开发状态.md》，缺陷清单见《半成品缺陷审查.md》。

---

## 6. 交接包内文件索引

| 文件 | 内容 |
| --- | --- |
| `项目总览.md` | 本文：定位、客群、原则、技术内核 |
| `当前开发状态.md` | 已完成 / 部分完成 / 未实现 全量功能清单 |
| `项目技术架构.md` | 分层架构、数据流、扩展点、技术选型理由与风险 |
| `项目目录结构.md` | 完整目录树 + 每个重要文件的作用 |
| `半成品缺陷审查.md` | 产品/UI/全栈三视角的缺陷清单（带文件行号） |
| `UI与交互问题清单.md` | 逐页面的 UI 问题与具体改进建议 |
| `运行与部署指南.md` | 环境、安装、启动、测试、部署现状 |
| `GitHub交接说明.md` | 仓库、分支、提交历史、协作规范 |
| `数据库与接口说明.md` | API 全量文档 + 数据库现状（诚实标注未实现） |
| `下一阶段开发建议.md` | 保留 / 重做 / 优化 三分类建议与优先级 |
| `ChatGPT接手说明.md` | 接手第一天的行动清单与关键风险 |
| `CHANGELOG.md` | 交接包版本变更记录 |


---

## 第 2 章　当前开发状态：已实现 / 部分完成 / 未实现

> 生成日期 2026-11-30 · 对应提交 `16c6d1d` · 工作区干净 · **405 项自动化测试全绿**（`ruff` 零告警）
>
> 本文档严格区分三种状态：
> **✅ 已实现并验证** = 有代码、有测试、且在真实素材或合成样本上跑通过
> **🟡 部分实现** = 有代码但仅在合成样本验证、或功能不完整、有已知缺陷
> **❌ 未实现** = 只有文档/规划，代码里不存在

---

## 1. V0.1 高光识别引擎

| 功能 | 状态 | 验证方式与实测数据 |
| --- | --- | --- |
| 视频元数据读取（分辨率/时长/fps/旋转/音轨/码率） | ✅ | 单元测试 + 真实素材 |
| FFmpeg 流式抽帧（内存与时长无关） | ✅ | 10 分钟素材峰值 183MB |
| ROI 归一化坐标 + 多机型 profile + 预览校准命令 | ✅ | 真实 1080p 素材人工校准过播报位置 |
| RapidOCR 集成（CPU，关闭检测层 15~50ms/帧） | ✅ | 性能实测 4~12× 实时 |
| 六类关键词精确/模糊匹配 | ✅ | 单元测试 13 项 + 真实素材 |
| 同类型事件合并 + 连杀级联抑制 + 起点回溯 | ✅ | 单元测试 10 项 + 集成测试 |
| `events.json` / `metrics.json` / 事件截图输出 | ✅ | 集成测试 11 项 |
| 单帧失败不中断，逐条记录错误 | ✅ | 代码在 `pipeline.py` |

### 真实准确率（**必须知道的短板**）

| 项 | 实测 | 说明 |
| --- | --- | --- |
| 样本量 | **3 段 / 6 事件** | 且标注来自 OCR 扫描，属循环验证 |
| P / R / F1 | 1.0 / 1.0 / 1.0 | **不可作为产品准确率** |
| 目标 | P≥0.90、漏检≤15%、重复≤5% | **尚未用真人标注验证过** |

**可信基线（P1.5b）仍处于阻塞状态**：需要 ≥10 段完整对局录屏 + ≥50 个事件的真人逐帧标注（标注者不能看到引擎输出）。

---

## 2. 三种高光锚点

| 锚点 | 状态 | 实测数据 |
| --- | --- | --- |
| `broadcast` 击杀播报文字 | ✅ | 合成样本 4/4；真实素材检出率受 ROI 校准限制 |
| `kills` 个人击杀计数（小剑旁数字） | ✅ | 真实 12 分钟素材：读取率 **99.9%**，检出 8 次（0→8），8 段锚点帧目视全为战斗画面 |
| `score` 团队比分 N vs M | 🟡 | 真实素材 31 次变化、读取率 97.3%；但**目视发现 3 次误报**（比分没变却记了击杀，168s 处） |

### 交叉验证工具（已实现）

- `kingclip score-eval --pred ... --truth ...`：用独立路径（6fps + 完整检测层）生成参考真值，
  算一对一匹配率与时间戳误差。实测：匹配 28/31（90.3%），时间戳最大误差 0.170s。
- **这不是真人标注**，不能当 P/R/F1。

---

## 3. V0.2 自动剪辑

| 功能 | 状态 | 说明 |
| --- | --- | --- |
| 按事件类型配置前后摇 | ✅ | 可被 `per_event_pre/post` 覆盖 |
| 重叠片段自动合并 | ✅ | |
| 精确切点裁剪（输入端 seek + 重编码） | ✅ | 实测误差 ≤0.02s |
| 片段拼接（concat demuxer + stream copy） | ✅ | |
| 成片校验（切点误差/音画时长/编码/像素格式/总时长） | ✅ | 集成测试 15 项 |
| 码率上限（8M）控制分享体积 | ✅ | 1080p60 从 20Mbps 压到 8Mbps |
| 切点内容校验（重识别确认事件落在预期位置） | ✅ | |
| 多规格归一（混合分辨率/画幅混剪，补边不裁内容） | ✅ | 集成测试验证 |
| 竖版 9:16 裁切与战斗区域跟随 | ❌ | 无代码 |
| 大批量渲染的并发与资源限制 | ❌ | 无代码 |

---

## 4. V0.3 模板与成片体验

| 功能 | 状态 | 说明 |
| --- | --- | --- |
| 事件标题字幕（ASS + libass 烧录） | ✅ | 但**默认关闭**（用户反馈不要往画面上盖字） |
| 字幕开关与字体可配 | ✅ | 默认微软雅黑（**不可商用分发**，见 LICENSES.md） |
| 字形渲染校验（回读 OCR 防方框） | ✅ | |
| 换用可商用字体（思源黑体 OFL）并设为默认 | ❌ | 配置文件里仍是微软雅黑 |
| 2~3 套版式模板（片头卡/进度条/结尾引导） | ❌ | 无任何模板体系 |
| BGM / 音效 | 🟡 | BGM 已实现（用户上传 / 从参考视频抽轨）；**音效无**；内置音乐素材**刻意没有**（版权） |
| 转场（黑场/白闪/叠化） | ❌ | 无代码 |
| 变速 / 慢动作 | 🟡 | 检测+复制已实现，**只在合成样本验证过**，真实参考视频无可验证的慢动作真值 |
| 片头/片尾模板化包装 | ❌ | 无代码 |

---

## 5. P3.5 参考风格重组（差异化能力，已完成度较高）

| 功能 | 状态 | 实测 |
| --- | --- | --- |
| 切点检测（自适应阈值） | ✅ | 真实自建集锦 5/5 命中、误差 ≤25ms |
| BPM 与节拍网格 | ✅ | 真实参考 158.3 BPM |
| StyleProfile 序列化 | ✅ | |
| 节奏形状迁移 + 跳切 + 交错排列 | ✅ | |
| 卡点吸附 | ✅ | **踩拍 95%**（参考自身 59%） |
| 素材优先选段（质量评分 + 预算内择优） | ✅ | 评分权重：击杀数 0.55 + 密度 0.20 + 动作 0.20 + 档次 0.05 |
| 时长预算 = min(素材可用量, 参考音乐, 手动上限) | ✅ | |
| 窗口内部收边（裁平静尾巴、护锚点） | ✅ | 前段入选 0→2 段 |
| 复活/观战界面过滤 | 🟡 | 按"窗口内占比 >25%"过滤，**1 秒左右的短暂灰屏仍会漏**（实测成片 35s 处） |
| 渐变变速（加速/减速曲线） | ❌ | 只支持恒定倍率 |

---

## 6. V0.4 网页 SaaS（**只有 Demo 层，产品层全空白**）

### 6.1 已实现（本地 Demo）

| 功能 | 状态 |
| --- | --- |
| 上传（1~8 段，落盘分片，类型/大小/空文件校验） | ✅ |
| 任务队列（单 worker 串行 + 状态机 + 进度上报） | ✅ |
| 编排：找锚点 → 裁剪 → 拼接 → 混音 | ✅ |
| BGM：用户上传音频 / 从参考视频抽轨 | ✅ |
| 预览（Range 请求，可拖动） | ✅ |
| 结果页可分享链接（`?job=`） | ✅ |
| **三种锚点可选 + 每段击杀左右定长截取（UI 可调）** | ✅ 2026-11-29 新增 |
| 无头浏览器截图核对界面 | ✅ 桌面/移动/结果/错误态 |

### 6.2 未实现（**商业化前必须全部补齐**）

| 功能 | 状态 | 说明 |
| --- | --- | --- |
| **数据库** | ❌ | **代码中不存在任何 ORM / 表结构 / 迁移**。`.env.example` 里的 `DATABASE_URL` 是占位，从未被读取 |
| **注册 / 登录** | ❌ | 无用户表、无鉴权、无 token |
| **多用户隔离** | ❌ | 任何拿到 `job_id`（12 位 hex）的人都能查看/下载别人的成片 |
| **对象存储** | ❌ | 无 S3/OSS 代码，视频落本地磁盘 |
| **视频 TTL 自动删除 + 用户主动删除** | ❌ | `web_runs/` 只增不减 |
| **会员额度** | ❌ | 无任何额度概念 |
| **支付回调（验签 + 金额 + 幂等）** | ❌ | 无支付代码 |
| **后台管理** | ❌ | |
| **预签名直传** | ❌ | 视频经 API 进程中转 |
| **数据库任务表 + Worker** | ❌ | 内存字典 + 线程池，重启即丢 |
| 进度轮询 / 结果分页 | 🟡 | 有轮询，无分页 |
| 授权条款 / 隐私政策页面 | ❌ | `docs/SECURITY.md` 写的是策略，不是用户可读页面 |

---

## 7. 工程基建

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 包管理 / 依赖声明 | ✅ | `pyproject.toml`，`src` 布局，可编辑安装 |
| 配置文件体系（YAML + Pydantic 校验） | ✅ | `configs/default.yaml`、`keywords.yaml`、`roi/profiles.yaml` |
| 单元测试 + 集成测试 | ✅ | **405 项全绿** |
| Lint | ✅ | `ruff` 零告警 |
| CI（GitHub Actions） | 🟡 | Ubuntu + Python 3.11/3.12；**slow 集成测试是 `continue-on-error: true`，失败不阻塞**；未覆盖 Windows |
| 合成样本生成器（时间轴已知） | ✅ | `kingclip.testing.synth` |
| 评估工具（P/R/F1）+ 数据集审计 | ✅ | 但数据量不足，可信度低 |
| 文档（PRD/架构/路线图/测试报告/评估/许可证/安全） | ✅ | 7 份，质量较高 |
| **LICENSE 文件** | ❌ | **仓库无 LICENSE，`pyproject.toml` 也未声明 license/authors** |
| README 快速上手 | ✅ | |
| `启动.bat` 一键启动 | ✅ | |
| 打包为桌面客户端 / 容器化 | ❌ | 无 Dockerfile、无 PyInstaller 配置 |

---

## 8. 已知未解决的技术问题

| # | 问题 | 影响 |
| --- | --- | --- |
| 1 | 播报锚点真实准确率未验证（样本量 3 段/6 事件，循环验证） | **产品是否成立的分水岭未过** |
| 2 | `score` 锚点存在误报（168s 处比分未变却记 3 次击杀） | 会把非战斗画面剪成高光 |
| 3 | `kills` 锚点 ROI 硬编码为 1920×1080 坐标 | 换画幅/版本即失效 |
| 4 | 复活界面过滤按占比阈值，短暂灰屏漏过 | 成片出现 1 秒灰屏 |
| 5 | 慢动作只在合成样本验证 | 真实效果未知 |
| 6 | 移动端页面横向溢出，内容被裁切 | **手机体验直接不可用** |
| 7 | 无数据库、任务重启即丢 | 无法商业化 |
| 8 | 无 LICENSE | 法务风险 |

完整缺陷清单见《半成品缺陷审查.md》。


---

## 第 3 章　技术架构：分层、数据流与扩展点

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`

---

## 1. 分层架构

```
┌─────────────────────────────────────────────────────────────┐
│  接入层  (两种，共用引擎)                                      │
│  ├─ CLI    src/kingclip/cli.py      argparse，11 个子命令        │
│  └─ Web    web/                     FastAPI + 原生 JS/CSS       │
└──────────────────────────┬──────────────────────────────────┘
                           │  只调引擎函数，不含业务逻辑
┌──────────────────────────▼──────────────────────────────────┐
│  编排层                                                        │
│  ├─ pipeline.py     播报锚点主流程 analyze()                    │
│  ├─ restyle.py      参考节奏重组：切分/卡点/慢动作/渲染           │
│  └─ web/jobs.py     Web 任务状态机：找锚点→裁剪→拼接→混音        │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│  引擎层  src/kingclip/（纯函数库，可独立单测）                    │
│  锚点检测    kill_counter / scoreboard / detect.keywords         │
│  选段        select / motion / screen_filter                   │
│  剪辑        clip / conform / subtitle / audio                 │
│  风格        style / score_eval / dataset / evaluate           │
│  基础设施    config / metrics / report / video.probe/sampler     │
│              ocr.engine / imaging.roi / detect.dedupe          │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│  外部依赖                                                      │
│  FFmpeg/ffprobe（裁剪拼接混音）· RapidOCR+onnxruntime（文字）    │
│  OpenCV（运动强度/ROI）· Pillow（合成样本）· PyYAML/Pydantic     │
└─────────────────────────────────────────────────────────────┘
```

**关键设计约束**：`src/kingclip/` 内**不 import 任何 web 模块**。Web 只是调用方，可被 CLI 完全替代。

---

## 2. 数据流

### 2.1 播报锚点（POV 录屏）

```
MP4 → probe() → VideoMeta
    → iter_frames(fps=2) → ffmpeg rawvideo 管道 → numpy 帧流
    → crop_roi(归一化坐标) → ROI 小图
    → RapidOCR.recognize() → 文本 + 置信度
    → KeywordMatcher.match() → 事件类型 + 档次
    → dedupe() → 同类型合并 + 级联抑制 + 起点回溯
    → Event[] → events.json / metrics.json / 截图
```

### 2.2 击杀计数锚点（观战/回放）

```
MP4 → probe()
    → iter_frames(fps=2) → 帧流
    → 裁右上角 ROI (0.754, 0.119, 0.020, 0.039) → 放大 10× (CUBIC)
    → RapidOCR(use_det=False, limit_side_len=320) → 单行识别
    → parse_kill_count() → int
    → diff_counts() → 单调性 + 峰值去抖 → KillMoment[]
    → KillMoment[] → 转 Event / 直接转定长 SourceSpan
```

### 2.3 参考风格重组

```
参考视频 → style.py
         → detect_cuts() → 切点序列
         → estimate_bpm_from_audio() → BPM + 节拍网格
         → StyleProfile（JSON，可离线缓存复用）

自己的素材 → select.build_candidates()
          → motion.motion_curve()（帧差 z-score 加权）→ 运动曲线
          → motion.expand_around_anchors() → 候选窗口（锚点定位置、动作定宽度）
          → motion.trim_quiet_edges() → 裁两端平静段
          → select.score_candidates() → 质量分（击杀数为主）
          → select.select_best() → 预算内择优
          → restyle.slice_by_rhythm() → 按节奏形状切 + 卡点吸附
          → restyle.render_restyle() → 裁剪拼接 + 参考原声混音
```

---

## 3. API 接口全量清单

服务端：`web/app.py`，`create_app()` 工厂函数。

| 方法 | 路径 | 入参 | 出参 | 状态 |
| --- | --- | --- | --- | --- |
| GET | `/api/health` | — | `{ok, service}` | ✅ |
| POST | `/api/jobs` | multipart：`videos`(必填,多文件)、`bgm_audio`、`bgm_video`、`anchor`、`kill_pre`、`kill_post` | 202 + Job snapshot | ✅ |
| GET | `/api/jobs/{id}` | — | Job snapshot | ✅ |
| GET | `/api/jobs/{id}/video` | — | MP4（支持 Range） | ✅ |
| GET | `/api/jobs/{id}/download` | — | MP4（attachment） | ✅ |
| GET | `/` + 静态资源 | — | `index.html` / `app.js` / `style.css` | ✅ |

### Job snapshot 结构

```jsonc
{
  "id": "0465a5a8c559",
  "status": "queued|running|done|failed",
  "stage": "queued|analyzing|clipping|concatenating|mixing|done|failed",
  "stage_label": "中文阶段名",
  "progress": 0.0~100.0,
  "message": "人类可读的当前进度说明",
  "error": "失败原因（成功时为空）",
  "videos": ["原始文件名"],
  "clip_count": 8,
  "anchor": "kills",
  "anchor_label": "个人击杀计数（观战/回放）",
  "kill_pre": 3.0, "kill_post": 2.0,
  "clips": [{video, event_type, label, timestamp, confidence}],
  "duration_sec": 40.09,
  "has_output": true,
  "bgm_source": ""
}
```

### CLI 子命令

| 命令 | 作用 |
| --- | --- |
| `probe` | 读元数据 |
| `analyze` | 播报锚点识别，输出 events.json |
| `roi-preview` | 导出 ROI 裁剪图，用于人工校准坐标 |
| `bench-ocr` | 单图 OCR 耗时基准 |
| `evaluate` | 对比人工标注，算 P/R/F1/漏检率/重复率 |
| `dataset` | 审计样本与标注：一致性、覆盖度、规模门槛 |
| `clip` | 按事件裁剪拼接成片（V0.2 基础链路） |
| `score` | 扫团队比分 `N vs M`，导出击杀时刻 |
| `kills` | 扫个人击杀计数，导出每次 +1 的时刻 |
| `score-eval` | 对比两份击杀表，算时间戳误差 |
| `style` | 分析参考视频的切点/镜头时长/BPM/疑似慢动作 |
| `restyle` | 按参考节奏重组自己的素材（核心差异化能力） |
| `web` | 启动图形界面 |

---

## 4. 数据库

**当前状态：完全未实现。**

| 项 | 状态 |
| --- | --- |
| ORM / 数据库驱动 | ❌ 无（`pyproject.toml` 里没有任何 DB 依赖） |
| 表结构 / 模型 | ❌ 无 |
| 迁移工具（Alembic 等） | ❌ 无 |
| 实际读写 | ❌ 无 |

`.env.example` 中的 `DATABASE_URL=postgresql+asyncpg://...` 是**占位符，从未被任何代码读取**。
当前所有状态存在 `JobManager._jobs` 这个**进程内字典**里，进程重启即全部丢失。

### 商业化需要的数据模型（建议，尚未实现）

```
users          (id, email, password_hash, role, created_at)
subscriptions  (id, user_id, plan, quota_minutes, expires_at)
jobs           (id, user_id, status, anchor, params_json, input_keys[], output_key,
                duration_sec, error, created_at, expires_at)
job_clips      (id, job_id, ordinal, source_key, start_sec, duration_sec, label)
quota_ledger   (id, user_id, delta, reason, created_at)   -- 额度流水，幂等靠唯一约束
payments       (id, user_id, order_no UNIQUE, amount_cents, status, paid_at)
audit_logs     (id, user_id, action, target, created_at)
```

`job_clips` 单独存表的原因：用户需要"重剪"能力——保留锚点列表，改模板/时长重出片，不必重新识别（识别是分钟级的）。

---

## 5. 技术选型与理由

| 选型 | 理由 | 风险 / 备注 |
| --- | --- | --- |
| Python + FFmpeg | 视频生态最成熟；FFmpeg 滤镜链能表达变速/转场/补边 | FFmpeg 本机是 **GPL-3.0 构建**，做桌面客户端分发会触发 GPL 义务 |
| RapidOCR + onnxruntime | CPU 可跑，Apache-2.0，随包分发模型 | 检测层对极小 ROI 不稳，故比分类改用 `use_det=False` |
| OpenCV headless | 运动强度计算、ROI 裁剪 | 无 GPU 依赖，二值化帧差已够用 |
| FastAPI + 原生 JS | **无前端构建链**，改完刷新即生效，部署只需一个 Python 进程 | 页面交互复杂度上升后需要重构（见《下一阶段开发建议》） |
| Pydantic + YAML | 配置有校验、有文档 | — |
| pytest + ruff | 405 项测试 | slow 集成测试在 CI 里不阻塞 |

---

## 6. 扩展点（供后续开发参考）

| 想加的功能 | 建议落点 |
| --- | --- |
| 新锚点来源（如小地图事件、装备购买） | 新建 `src/kingclip/<anchor>.py`，实现"扫描 → 产出 Event[]"，在 `select.build_candidates` 接入 |
| 新剪辑模板（片头卡/进度条/结尾引导） | 目前字幕能力在 `clip.py` + `subtitle.py`，模板需要抽象出独立的 template 层 |
| 转场 | `clip.py` 的拼接处改用 FFmpeg `xfade` 滤镜链 |
| 渐变变速 | `clip.cut_segment` 已有 `speed` 参数雏形，需扩展为时间曲线 |
| 数据库持久化 | `web/jobs.py` 的 `JobManager` 换成 DB 实现，`Job` 数据类映射为 ORM 模型 |
| 任务队列 | 现状是 `ThreadPoolExecutor(max_workers=1)`，换 Celery/RQ/Arq 或简单 DB 轮询 |
| 多用户隔离 | 所有 `/api/jobs/*` 查询加 `user_id` 条件；引入鉴权中间件 |
| 预处理加速 | 目前 OCR 逐帧串行；可考虑抽帧与 OCR 解耦并行、或用 GPU |

---

## 7. 环境与依赖

| 项 | 版本/说明 |
| --- | --- |
| Python | ≥3.11（开发用 3.13.14；CI 测 3.11/3.12） |
| FFmpeg | ≥6.0，需含 ffprobe（开发用 6.1.1-essentials，**GPL 构建**） |
| GPU | **不需要**，纯 CPU |
| 内存 | 峰值 <200MB（10 分钟素材） |
| 主要依赖 | numpy、opencv-python-headless、rapidocr、onnxruntime、pillow、pyyaml、pydantic、pydantic-settings |
| Web 可选依赖 | fastapi、uvicorn、python-multipart |
| 开发依赖 | pytest、ruff、httpx |

完整许可证清单见 `docs/LICENSES.md`。


---

## 第 4 章　项目目录结构与逐文件职责

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> 标注：`[git]` = 已入库；`[忽略]` = 被 .gitignore 排除（本地存在但不在仓库）

---

## 1. 顶层

```
D:/2026-11-28-22-39-11/
│
├─ src/kingclip/          [git]  核心引擎（纯函数库）
├─ web/                   [git]  Web Demo（FastAPI + 静态页）
├─ tests/                 [git]  405 项测试
├─ configs/               [git]  YAML 配置
├─ docs/                  [git]  7 份设计文档
├─ scripts/               [git]  环境脚本
├─ data/                  [忽略]  样本视频与标注（不入库）
├─ out/                   [忽略]  CLI 输出产物
├─ web_runs/              [忽略]  Web 任务产物（上传/成片）
├─ _scratch/              [忽略]  临时实验
├─ handoff/               [忽略]  ★ 本交接资料包
├─ 00_资料包/              [忽略]  原始交接资料包（含架构图 PNG）
├─ .venv/                 [忽略]  Python 虚拟环境
├─ .workbuddy/            [忽略]  AI 工作记忆
│
├─ pyproject.toml         [git]  包定义 / 依赖 / ruff / pytest 配置
├─ README.md              [git]  快速上手
├─ 启动.bat                [git]  一键启动（仅 ASCII，Windows 兼容）
├─ .env.example           [git]  环境变量示例（占位值，无真实密钥）
├─ .gitignore             [git]
├─ .github/workflows/ci.yml [git]  CI
│
└─ LICENSE                ❌ 不存在（见缺陷审查 D-01）
```

---

## 2. 引擎层 `src/kingclip/`（[git]）

| 文件 | 行数量级 | 作用 |
| --- | --- | --- |
| `__init__.py` / `__main__.py` | 极小 | 包入口 / `python -m kingclip` |
| `cli.py` | **~1050** | argparse，13 个子命令；`score`/`kills` 两套扫描逻辑 + `restyle` 编排 |
| `config.py` | 中 | Pydantic 配置模型；`load_pipeline_config` / `load_keywords_config` / `load_roi_profiles` |
| `pipeline.py` | 中 | `analyze()` 播报锚点主流程；逐帧容错；产出 `AnalyzeResult` |
| `detect/keywords.py` | 中 | 六类关键词精确/模糊匹配器 |
| `detect/dedupe.py` | 中 | 同类型合并 + 连杀级联抑制 + 起点回溯 |
| `ocr/engine.py` | 小 | RapidOCR 封装；`limit_side_len` / `use_det` 等性能开关 |
| `ocr/gate.py` | 小 | 局部对比度门控（**默认关闭**，真实素材下无效） |
| `imaging/roi.py` | 中 | 归一化 ROI ↔ 像素换算、profile 选择、`imwrite_unicode`（中文路径兼容） |
| `video/probe.py` | 小 | `probe()` → `VideoMeta`（含 `audio_duration_sec`） |
| `video/sampler.py` | 小 | FFmpeg rawvideo 流式抽帧 |
| `motion.py` | 中 | 运动曲线、锚点扩窗、**窗口内部收边** |
| `select.py` | 中 | 候选构建、**击杀密度为主的评分**、时间桶/纯质量择优 |
| `screen_filter.py` | 小 | 复活/观战界面检测（灰度 + 量化颜色数双阈值） |
| `clip.py` | 中 | `ClipPlan` / `plan_clips` / `cut_segment`（**支持 speed 慢动作**）/ 拼接 / 校验 |
| `conform.py` | 中 | 多规格归一：目标规格选择 + 缩放补边滤镜 |
| `subtitle.py` | 中 | ASS 字幕生成（默认关闭） |
| `audio.py` | 小 | 音轨提取与混音 |
| `style.py` | 中 | 参考视频分析：切点 / BPM / 节拍 / **疑似慢动作段** |
| `restyle.py` | **~600** | 节奏重组：切分、卡点吸附、慢动作复制、渲染 |
| `scoreboard.py` | 中 | **团队比分 `N vs M` 锚点** |
| `kill_counter.py` | 中 | **个人击杀计数锚点**（小剑旁数字，ROI 硬编码 1920×1080） |
| `score_eval.py` | 小 | 击杀表时间戳误差评估（纯函数） |
| `evaluate.py` | 中 | 人工标注 → P/R/F1/漏检率/重复率 |
| `dataset.py` | 中 | 样本与标注审计：一致性/覆盖度/规模门槛 |
| `metrics.py` | 小 | 运行指标 + 峰值内存（Windows 兼容处理） |
| `report.py` | 小 | 控制台摘要 / Markdown 片段 |
| `testing/synth.py` | 中 | 合成视频生成器（时间轴已知），含 `build_speed_reference` |

---

## 3. Web 层 `web/`（[git]）

| 文件 | 作用 |
| --- | --- |
| `app.py` | FastAPI 工厂 + 5 个路由；上传校验（类型/大小/空文件/路径穿越防护） |
| `jobs.py` | 任务编排：找锚点→裁剪→拼接→混音；单 worker 线程池 + 状态机 |
| `bgm.py` | BGM 抽轨（转发到 `kingclip.audio`） |
| `static/index.html` | 单页骨架：4 步卡片（选择录屏 / 怎么找击杀 / 背景音乐 / 进度 / 结果） |
| `static/app.js` | 原生 JS，无框架无构建；FormData 提交 + 0.7s 轮询 |
| `static/style.css` | 样式（CSS 变量主题） |

---

## 4. 测试 `tests/`（[git]）

```
tests/
├─ conftest.py                       fixtures：合成视频、中文字体检测
├─ unit/
│  ├─ test_keywords.py      13      六类关键词匹配
│  ├─ test_dedupe.py        10      合并/级联/回溯
│  ├─ test_roi.py           10      ROI 换算
│  ├─ test_probe.py          5      元数据与异常路径
│  ├─ test_gate.py           4      门控
│  ├─ test_evaluate.py      19      P/R/F1 口径
│  ├─ test_dataset.py       20      数据集审计
│  ├─ test_clip.py          14      片段规划
│  ├─ test_subtitle.py      23      ASS 字幕
│  ├─ test_conform.py       19      规格归一
│  ├─ test_bgm.py            7      BGM 前置校验
│  ├─ test_motion.py        23      运动曲线/扩窗/收边
│  ├─ test_style.py         18      切点/BPM/慢动作检测
│  ├─ test_restyle.py       50      重组/卡点/慢动作标记
│  ├─ test_select.py        38      评分/择优/均衡
│  ├─ test_scoreboard.py    47      团队比分锚点
│  ├─ test_score_eval.py     7      误差评估
│  ├─ test_screen_filter.py  9      复活界面过滤
│  └─ test_kill_counter.py  13      个人击杀计数锚点
└─ integration/
   ├─ test_pipeline_synthetic.py  11  端到端识别
   ├─ test_clip_render.py        15  真实 FFmpeg 裁剪拼接
   ├─ test_restyle_render.py     17  参考重组真值验证
   ├─ test_speed_copy.py          2  慢动作端到端
   └─ test_web_api.py            11  Web 完整任务
```

---

## 5. 配置 `configs/`（[git]）

| 文件 | 作用 |
| --- | --- |
| `default.yaml` | 流水线默认参数（抽帧率、OCR、门控、去重、裁剪、字幕） |
| `keywords.yaml` | 六类关键词表 + 模糊匹配配置 |
| `roi/profiles.yaml` | 三套 ROI profile（16:9 / 20:9 / letterboxed） |

---

## 6. 文档 `docs/`（[git]）

| 文件 | 作用 | 质量评价 |
| --- | --- | --- |
| `TEST_REPORT.md` | 真实测试结果与 23 个缺陷记录 | **优秀**，可直接复用 |
| `ARCHITECTURE.md` | 模块接口与数据流 | 良好，需随新模块更新 |
| `ROADMAP.md` | 阶段进度与边界说明 | 良好 |
| `SECURITY.md` | 安全与隐私策略 | **优秀**，V0.4 上线清单明确 |
| `LICENSES.md` | 依赖许可证审计（含 FFmpeg GPL 风险） | **优秀** |
| `EVALUATION.md` | 评估口径定义 | 良好 |
| `PRD.md` | 产品需求 | 良好 |
| `00_审查与实施计划.md` | 首轮环境审查 | 历史存档 |
| `templates/annotations.example.csv` | 标注格式模板 | 实用 |

---

## 7. 配置与脚本

| 文件 | 作用 |
| --- | --- |
| `.github/workflows/ci.yml` | Ubuntu + py3.11/3.12；lint + 单测 + slow 测试（不阻塞） |
| `scripts/setup.ps1` | Windows 环境安装脚本 |
| `scripts/make_sample.py` | 生成合成样本 |
| `启动.bat` | 双击启动 Web（纯 ASCII，规避 Windows 编码问题） |
| `.env.example` | 环境变量示例，全部为占位值 |

---

## 8. 本地存在但不入库的内容（[忽略]）

| 目录 | 内容 | 交接时是否需要 |
| --- | --- | --- |
| `data/samples/` | 4 段真实王者录屏 + `SOURCES.txt`（来源记录） | **建议带上来源说明**，素材本身有版权顾虑 |
| `data/annotations/real_clips.csv` | 人工标注 | 需要（评估基线） |
| `data/generated/` | 合成样本 + `.truth.json` | 需要（可重新生成） |
| `out/` | CLI 历史产物（含各版本成片） | 不需要 |
| `web_runs/` | Web 任务产物 | 不需要 |
| `_scratch/` | 临时抽帧与诊断图 | 不需要（部分可作证据） |
| `00_资料包/` | 原始交接资料包 + 3 张架构图 PNG | **建议保留** |
| `.workbuddy/memory/` | AI 工作记忆（开发过程记录） | 建议保留（有交接价值） |


---

## 第 5 章　源码模块详解

> 本章逐个说明 `src/kingclip/` 各模块的**公开接口、内部算法、以及踩过的坑**。
> 目的是让接手方不必逐行读代码就能理解设计意图。

---

### 5.1 分层与依赖方向

```
cli.py ──→ 编排层(pipeline/restyle) ──→ 引擎层 ──→ 外部(FFmpeg/OCR/OpenCV)
web/  ──→ 编排层(pipeline/restyle/clip) ──→ 引擎层
```

**硬约束**：`src/kingclip/` 内**不得 import `web`**。这条约束保证引擎可被 CLI、
Web、未来 Worker/定时任务复用，且测试不需要起服务。

---

### 5.2 锚点类模块（三个，语义完全不同，最容易混淆）

#### `kill_counter.py` —— 个人击杀计数（**当前主锚点**）

| 接口 | 说明 |
| --- | --- |
| `DEFAULT_KILL_RECT` | 归一化 ROI `(0.7542, 0.1185, 0.0198, 0.0389)`，按 1920×1080 标定 |
| `parse_kill_count(text) -> int \| None` | 从 OCR 文本取 1~2 位数字，纯函数 |
| `read_kill_count(engine, image, rect) -> int \| None` | 裁 ROI → **放大 10 倍 CUBIC** → 单行 OCR |
| `diff_counts(readings, *, max_jump=3) -> list[KillMoment]` | 状态机，纯函数 |
| `scan_kill_counter(meta, *, fps=2.0, ...) -> KillCounterScan` | 视频入口 |
| `moments_to_events(moments) -> list[Event]` | 转统一事件，让下游无需改动 |
| `load_moments(path) -> list[KillMoment]` | 读缓存 JSON |

**算法（`diff_counts`）**：
```
baseline = 上一次读到的 (数值, 时间)     # 用于时间插值
peak     = 历史最大数值                  # 只增不减
每帧：
  读不到(None)            → 跳过，不动 baseline
  首次读到                 → 设 baseline 与 peak
  值 < peak               → 回退（回放拖动/误读）：重置 baseline，**peak 不动**
  值 == peak              → 无变化
  值 - peak > max_jump    → 误读：重置 baseline，**peak 不动**
  否则                    → 记 delta 次击杀，按时间在两帧之间均匀铺开
```

**两个关键设计决策及其原因**：

1. **为什么用 `use_det=False`（整块当一行）而不是检测层？**
   ROI 里有一个剑形图标。检测层会把图标和数字分开检测，而剑的轮廓极易被误判为
   字符，干扰数字识别。实测同一帧：检测层读出 `X`/`XOOO0三`，无检测层稳定读出 `0`~`8`。
   最终 **9/9 读对、置信度 0.98~1.0**。

2. **为什么必须放大 10 倍？**
   数字在 1920×1080 上只有约 38×42 像素。RapidOCR 的识别模型输入太小会失真。
   放大同时把压缩噪声一起放大了，所以必须配合**自适应阈值**（见下）。

3. **为什么阈值要自适应？**
   最初用固定阈值 `repeat_threshold=0.5`（灰度绝对值），结果合成视频的**正常段**
   帧差中位数只有 0.18，全部被判成"重复帧"，整段视频被识别成慢动作。
   改为 `max(0.02, 全局中位帧差 × 0.1)` 后：合成正常段 0.18 > 阈值 0.018（不重复），
   慢动作段 0.002 < 阈值（重复），真实素材同样成立。

> ⚠️ **已知硬编码**：`DEFAULT_KILL_RECT` 的分子分母写死 1920/1080，**未进配置文件**。
> 换画幅/分辨率必然失效（见缺陷 D-08）。

#### `scoreboard.py` —— 团队比分 `N vs M`

| 接口 | 说明 |
| --- | --- |
| `DEFAULT_SCORE_RECT` | `(0.648, 0.112, 0.084, 0.058)`，同样是 1920×1080 标定 |
| `parse_score(text) -> tuple[int,int] \| None` | 支持 `3vs0` / `3 vs 0` / `3VS 0` / `5 vs O` |
| `diff_scores(readings, *, max_jump=4) -> list[KillMark]` | 状态机，纯函数 |
| `scan_scoreboard(meta, *, fps=2.0, use_det=False) -> ScoreScan` | 视频入口 |
| `marks_to_events(marks) -> list[Event]` | `tier` 恒为 1 |
| `load_marks(path) -> list[KillMark]` | 读缓存 JSON |

**与 `kill_counter` 的语义区别（历史上混淆过）**：

| | kill_counter | scoreboard |
| --- | --- | --- |
| 读什么 | 小剑旁的**个人/我方**击杀计数 | 顶部**团队**比分 |
| 谁会涨 | 只有我方击杀时 | 双方击杀都涨 |
| 真实素材实测 | 8 次（0→8） | 31 次（1vs0→23vs8） |
| 交叉验证 | 31 次比分变化中 7 次与其同步 | — |

**字符归一**：`_CHAR_FIX` 映射形近字母（`O→0`、`l/I→1`、`S→5`、`B→8`…），
只在两个捕获组内生效，**不碰 `vs` 本身**（否则 `VS` 里的 `S` 会被换成 `5`）。

#### `detect/keywords.py` + `detect/dedupe.py` —— 播报文字

- `KeywordMatcher.match(texts) -> Match | None`：六类关键词精确 + 模糊匹配。
  2~3 字的短词强制精确匹配（避免误报），长词允许模糊（容忍 OCR 错字）。
- `dedupe([Detection], config) -> [Event]`：
  1. 同类型在 `merge_window_sec`（2.5s）内合并（播报常驻约 2 秒）；
  2. `cascade_window_sec`（8s）内出现更高阶连杀时丢弃低阶；
  3. **起点回溯** —— 保留最高阶事件，但把它的开始时间回退到第一次低阶播报，
     保证切片覆盖整场战斗。

---

### 5.3 选段类模块

#### `motion.py` —— 运动强度

| 接口 | 说明 |
| --- | --- |
| `motion_curve(meta, *, sample_fps=6.0) -> list[MotionPoint]` | 抽帧 → 64×36 灰度 → 帧差 z-score 加权（0.6 帧差 + 0.4 显著变化占比）→ 滑动平均 → 归一化 0~1 |
| `expand_around_anchors(points, anchors, *, pre_max, post_max, rise_ratio=0.35, min_duration=2.5, trim_ratio=0.5)` | **核心**：以锚点为中心向两侧扩展，运动强度跌破 `peak × rise_ratio` 即停 |
| `trim_quiet_edges(points, window, anchors, *, trim_ratio=0.5, min_duration=2.5, guard=0.5)` | 窗口内二次收边，裁掉两端低动作帧 |
| `merge_windows(windows, *, gap=0.4)` | 合并重叠或相距 <0.4s 的窗口 |
| `pick_windows(points, *, percentile=70, min_duration=1.5, max_gap=1.0, max_total=0)` | 纯阈值法挑高光（`analyze_motion` 用，CLI 路径） |

**为什么不能纯用运动强度选段**：
游戏里角色一直在跑，帧差量级接近。实测「运动曲线 + 阈值选段」在已知击杀点上的
覆盖率只有 **3/6**。所以必须**混合策略**：播报/比分定**位置**，运动强度定**宽度**。

**`rise_ratio=0.35` 是扫出来的，不能随便改**：

| rise_ratio | 窗口中位宽 | 占素材比 |
| --- | --- | --- |
| 0.25 | 5.3s | 45%（等于没筛） |
| **0.35** | **3.2s** | **38%** |
| 0.45 | 2.2s | 22% |
| 0.55 | 1.0s | 14%（剪不出动作） |

改这个值会破坏已验证的行为，所以二次收边**另起函数**而不是改阈值。

#### `select.py` —— 候选与评分

| 接口 | 说明 |
| --- | --- |
| `Candidate` | `span` / `event_types` / `tier` / `peak` / `mean` / `kill_count` / `quality` |
| `score_candidates(candidates) -> list[Candidate]` | 纯函数，权重见下表 |
| `build_candidates(meta, events, *, trim_ratio=0.5, drop_death_screens=True, max_death_ratio=0.25)` | 构建候选 + 过滤复活界面 |
| `select_best(candidates, *, max_total=60.0)` | 预算内择优 |
| `plan_budget(capacity, *, music, user_max) -> Budget` | **时长 = min(素材可用量, 参考音乐, 手动上限)** |
| `plan_slices(candidates, *, pattern, beats, target)` | 选段 + 切片 + 按实际产出补轮 + 收尾延长 |
| `dropped_seconds(candidates, chosen)` | 如实汇报丢了多少素材 |

**当前评分权重**（2026-11-29 二次调整，用户明确"按击杀数为主"）：

| 项 | 权重 | 说明 |
| --- | --- | --- |
| 击杀数 | **0.55** | 主项。归一化方式：除以最大击杀数（比例缩放，不是 min-max） |
| 击杀密度 | 0.20 | 击杀数/时长，同样按最大值缩放。作用：同样 2 杀时优先短的 |
| 动作峰值 | 0.10 | 辅助 |
| 平均动作量 | 0.10 | 辅助 |
| 事件档次 | 0.05 | 播报素材有区分度；比分锚点下恒为 1 |

> **两个坑**（都是测试真实失败后改的）：
> 1. 密度用 min-max 归一化时，两个候选会把低密度压到 0，密度项反客为主 → 改为按最大值缩放；
> 2. 权重 0.45/0.30 时「2杀/2s」压过「3杀/9s」，违背"击杀数为主" → 调成 0.55/0.20。

#### `screen_filter.py` —— 复活/观战界面过滤

| 接口 | 说明 |
| --- | --- |
| `screen_features(image) -> (gray, colors)` | 灰度均值 + **量化颜色数**（每 8 级取一档后数唯一色） |
| `looks_like_death(gray, colors, *, max_gray=52, max_colors=2100, min_colors=300)` | 纯判据 |
| `is_death_screen(image, ...) -> bool` | 单帧判定 |
| `scan_death_frames(meta, *, fps=2.0) -> list[ScreenMark]` | 视频扫描 |

**实测特征对照**：

| 画面 | 灰度均值 | 量化颜色数 |
| --- | --- | --- |
| 复活界面 | **41** | **1528~1702** |
| 正常游戏 | 67 | 3300+ |
| 暗色地图 | 45 | 3000+ |
| 合成素材纯色块 | 38 | **5~12** |

`min_colors=300` 这个下限是**集成测试踩出来的**：没有它，合成素材（颜色数仅 5~12）
会被整段判成灰屏，导致 4 个集成测试失败。

---

### 5.4 剪辑与渲染类模块

#### `clip.py`

| 接口 | 说明 |
| --- | --- |
| `ClipPlan` | `event_type` / `event_time` / `start` / `end` / `label` |
| `plan_clips(events, config, video_duration) -> list[ClipPlan]` | 事件 → 片段区间（按类型套前后摇）+ 重叠合并 |
| `cut_segment(video, plan, out_path, config, *, size, target, speed=1.0)` | **单点裁剪**：输入端 `-ss` seek + 重编码 |
| `concat_segments(paths, out_path)` | concat demuxer + **stream copy**（不重编码） |
| `verify(result) -> list[str]` | 校验切点误差、音画时长差、编码、像素格式、总时长 |
| `render(video, events, config, out_dir, *, concat, target)` | 规划→裁剪→拼接→校验 |

**`speed>1` 的慢动作实现**（慢动作复制的底层）：
```
输入端 -ss start -t (duration/speed)   # 只取前 1/speed 的画面
滤镜   setpts={speed}*PTS              # 时间戳拉长 speed 倍
音频   -af atempo={1/speed}             # 音频同步放慢
输出   不加 -t                          # 由 setpts 决定，= 原 duration
```
**成片时长不变**，只是动作变慢。倍率上限 2.0（`atempo` 合法范围 0.5~2.0）。

**为什么用重编码而不是 stream copy 裁剪**：
输出端 seek 会从关键帧开始，误差可达数秒。输入端 seek + 重编码才能做到
**切点误差 ≤0.02s**（实测）。

#### `conform.py` —— 多规格归一

| 接口 | 说明 |
| --- | --- |
| `VideoSpec` | 宽/高/fps |
| `pick_target(specs) -> VideoSpec` | 取**众数**；并列时取面积大的（宁放大不缩小）、fps 取低的（体积小一半） |
| `needs_conform(specs) -> bool` | 是否需要归一 |
| `fit_filter(target, *, pad_color="black") -> str` | `scale` + `pad` + `setsar=1` |

**关键决策：补黑边而不是裁画面。** 游戏的关键信息（小地图、技能栏、播报）分布在四角，
居中裁切会把它们切掉 —— 用户看到的就不是他打的那一局。
`setsar=1` 也是必需的：有些录屏带非方形像素比，SAR 不一致会导致拼接失败或画面拉伸。

#### `audio.py` / `subtitle.py` / `metrics.py`

- `audio.extract_audio(source, out_path)`：抽音轨为 m4a。
  `audio.mix_bgm(video, bgm, out, *, game_volume, bgm_volume, has_game_audio)`：混音，
  游戏原声默认压到 0.35（保留打击感又不盖音乐）。
- `subtitle.build_ass(...)`：生成 ASS 字幕。**默认关闭**（用户反馈：观众看的是操作不是标签）。
  字体默认微软雅黑 —— **仅本机预览可用，不可随产品分发**（微软商业授权）。
- `metrics.peak_rss_mb()`：Windows 下用 `psapi.GetProcessMemoryInfo`，
  **必须显式声明 `argtypes`/`restile`**，否则 64 位句柄被截断成 32 位，恒返回 -1。

---

### 5.5 风格重组类模块（差异化能力）

#### `style.py` —— 拆解参考视频

| 接口 | 说明 |
| --- | --- |
| `analyze_style(video, *, sample_fps=8.0, detect_slow=True) -> StyleProfile` | 视频入口 |
| `detect_cuts(meta, *, sample_fps=8.0) -> list[float]` | 自适应阈值切点检测 |
| `estimate_bpm_from_audio(samples, rate) -> (bpm, beats)` | 能量包络 + 自相关 + 相位搜索 |
| `detect_slow_motion(diffs, ...) -> list[SlowSegment]` | 帧重复率检测（详见 5.2 阈值说明） |
| `analyze_slow_motion(meta, *, fps=12.0) -> list[SlowSegment]` | 视频入口 |
| `StyleProfile` | 可序列化：`source/duration/music_sec/fps/cut_points/shot_durations/bpm/beat_times/beat_aligned_ratio/slow_segments` |

#### `restyle.py` —— 按节奏重组

| 接口 | 说明 |
| --- | --- |
| `reference_durations(profile, *, skip_tail=True) -> list[float]` | 参考镜头时长序列（默认丢掉最后一个：成片末镜头常被截断） |
| `build_spans(video, duration, events, *, pre, post) -> list[SourceSpan]` | 播报 → 片段（固定前后摇模式） |
| `build_spans_motion(meta, events, *, pre_max, post_max) -> list[SourceSpan]` | 运动强度定宽 |
| `slice_by_durations(spans, pattern, *, max_slices) -> list[Slice]` | copy 模式：照抄参考镜头数 |
| `slice_by_rhythm(spans, pattern, *, beats, max_total, min_shot, min_gap, snap_tolerance, tail_slack) -> list[Slice]` | **shape 模式（默认）**：按节奏形状切 + 卡点吸附 |
| `extend_tail(slices, target, *, max_extra=2.5)` | 延长收尾镜头（**不新增切点**，保住踩拍） |
| `apply_slow_copy(slices, profile) -> list[Slice]` | 复制慢动作倍率到对应镜头 |
| `render_restyle(slices, config, out_dir, *, bgm, game_volume, bgm_volume) -> RestyleResult` | 渲染 |
| `verify(result, reference_total) -> list[str]` | 校验 |

**shape vs copy**：

| 模式 | 行为 | 适用 |
| --- | --- | --- |
| `shape`（默认） | 素材决定总长与刀数，参考只提供"一刀多长"的形状，长短交替保留 | 素材优先（当前默认） |
| `copy` | 参考几个镜头就切几刀，总长 = 参考总长 | 兼容旧结果 |

**卡点吸附为什么必须放在切片时**：
早期版本先把模板吸到节拍上、再切片 —— 切片的槽位会夹一次，把吸附结果全打乱，
**实测踩拍率 0%**。改为在切片时按**输出时间轴上的累计边界**去够最近的节拍。

**吸附过头怎么办**（缺陷 #14，历史上修过又丢了）：

| 情况 | 处理 |
| --- | --- |
| 窗口内还有余量 | 起点前移，但不得压到上一刀 |
| 第一刀/余量不够 | 允许尾部少量超出窗口（`tail_slack=0.25s`） |
| 超出太多 | 放弃吸附（宁可不踩，也别把平静尾巴剪回来） |

修复前踩拍 79%，修复后 **95%**。

---

### 5.6 评估与数据类模块

| 模块 | 关键接口 | 说明 |
| --- | --- | --- |
| `evaluate.py` | `evaluate(annotations, predictions, *, tolerance) -> EvalReport` | 贪心一对一匹配 + 级联折叠（与引擎共用 dedupe 口径） |
| `dataset.py` | `audit(samples, annotations) -> DatasetReport` | 四类会静默失真的问题：标注指向不存在的视频、样本未标注、时间越界/倒序、同类型窗口重叠 |
| `score_eval.py` | `compare_marks(pred, truth, *, tolerance=0.75) -> ScoreEvalReport` | 独立方法交叉验证的误差统计 |

---

### 5.7 Web 层

| 模块 | 关键点 |
| --- | --- |
| `web/app.py` | 5 个路由；`_safe_name()` 只取 basename + 剔除路径分隔符，防 `../` 穿越；单文件 ≤2048MB |
| `web/jobs.py` | `JobManager` 单 worker 串行（OCR 是 CPU 密集，并发只会互相拖慢）；`_execute` = 找锚点→裁剪→拼接→混音；三种锚点统一产出 `ClipPlan` |
| `web/static/` | 原生 HTML/JS/CSS，**无构建链**，改完刷新即生效 |

---

### 5.8 外部依赖的使用方式

| 依赖 | 调用方式 | 关键参数 |
| --- | --- | --- |
| FFmpeg | `subprocess` 调 `ffmpeg`/`ffprobe` | 裁剪：`-ss`(输入端) + `-t` + 重编码；拼接：concat demuxer + `-c copy` |
| RapidOCR | `RapidOCR(params={...})` | `limit_side_len=320`（**性能关键**，默认 736 慢 13 倍）、`Global.use_det=False`（比分/计数用）、`Global.use_cls=False` |
| OpenCV | `cv2.resize/cvtColor` | 缩略图 64×36（运动）、48×27（切点）、ROI 原图（识别） |
| NumPy | 帧差与统计 | z-score 归一 |
| Pillow | 合成样本绘制 | 字体走 `msyh.ttc` 等中文字体候选列表 |

## 第 6 章　界面与交互：页面构成、流程与问题清单

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> 所有问题均**实测取证**，截图见 `handoff/screenshots/`

---

## 总体评价

桌面版（1280px）视觉水准**高于一般工程 Demo**：深色主题统一、卡片层次清晰、编号步骤明确、无构建链却保持了整洁。
问题集中在**移动端适配缺失**、**状态反馈不足**、**信息密度与专业度不足**（离"专业 SaaS 质感"还有距离）。

---

## 一、致命级：移动端完全不可用 🔴

### UI-01　390px 视口下内容横向溢出被裁切（**阻断级**）

**证据**：`screenshots/02-mobile-home.png`（390px 宽）

被裁掉的内容：
- 顶栏右侧「Demo · 本地运行」徽章 → 只剩「D」
- 卡片 hint「支持多段，最多 8 段；需为横屏」→ 截成「支持多段，最多 8」
- 「不同视角要选不同的方式，选错会读不到」→ 截成「不同视角要选不同的方式，选错会读不」
- 选项说明「…观战/回放用这个」→ 截成「…观战/回放用这」
- 「…比分被遮挡时读不到」→ 截成「…比分被遮挡时读不」

**成因**：`web/static/style.css` 中 `.option span`、`.card-head .hint` 等元素没有 `min-width:0` / `flex-wrap` / `overflow-wrap` 处理，
容器宽度被内容撑开并溢出视口。

**影响**：**这是最严重的问题**。产品的核心用户是手机玩家（竖屏刷视频），
"手机连上去发现看不全"会直接劝退。修复成本低、收益高。

**建议修复**：
```css
main { padding: 0 12px; }
.card-head { flex-wrap: wrap; gap: 4px; }
.card-head .hint { flex: 1 1 100%; order: 2; }
.options { min-width: 0; }
.option { min-width: 0; }
.option div { min-width: 0; }
.option strong, .option span { overflow-wrap: anywhere; }
body { overflow-x: hidden; }  /* 兜底 */
```
并在 CSS 中加 `@media (max-width: 640px)` 断点，把 `.span-row` 改为竖排。

**验收**：390px / 414px / 360px 三档宽度截图，**无任何文字被裁切**。

---

### UI-02　移动端「结果页」未能渲染出结果

**证据**：`screenshots/04-mobile-result.png` 与 `screenshots/02-mobile-home.png` **字节完全相同**（70129 bytes）
——窄视口下 `?job=` 的异步加载没有生效，页面停留在初始状态。

**说明**：这是**截图工具在窄视口下的行为**（Edge headless 在窄视口下 JS 未执行完），
不完全等于真实浏览器的问题。但它暴露了一个**真实风险**：结果页内容依赖 JS 异步拉取，
一旦 `fetch` 慢或失败，**页面没有骨架屏、没有超时提示、没有重试按钮**，用户会看到空白页。

**建议**：结果区加静态骨架（"正在加载任务…"），`fetch` 加超时与失败重试提示。

---

## 二、严重级：状态反馈与可操作性 🟠

### UI-03　「开始剪辑」按钮的禁用态与可用态几乎无法区分

**证据**：`screenshots/01-desktop-home.png`

按钮是暗金色，文字对比度低，**看起来像"永远点不动"**。用户第一次打开页面必然先点它，
点不动且没有解释，会直接怀疑产品坏了。

**建议**：
- 禁用态明确化：降透明度 + 灰色 + 显示引导文字「请先选择录屏」
- 或改为：未选文件时按钮显示「请先选择录屏」并保持禁用

### UI-04　错误状态没有「重试」入口

**证据**：`screenshots/06-error-state.png`；代码 `web/static/app.js` 的 `showError()`

出错后：进度卡片被隐藏、错误卡片显示，**页面上没有任何按钮**。
用户只能手动刷新页面，然后**重新选择文件、重新填一遍参数**。真实素材扫描要 1~2 分钟，这个代价很大。

**建议**：错误卡片加「重试」按钮（保留已选文件与参数），并把错误信息按类型给出可执行建议
（当前文案已不错，可再补"改用 XX 锚点试试"的具体指引）。

### UI-05　处理中没有骨架屏，片段列表逐条跳出

片段列表在扫描完成后一次性渲染（`job.clips` 一次性返回），扫描期间用户只能看一根进度条。
12 分钟素材要等 1~2 分钟，**没有任何中间反馈**，用户不知道是在工作还是卡住了。

**建议**：
- 扫描阶段也逐条推送片段（`/api/jobs/{id}` 已返回 `clips`，只需在扫描过程中更新它）
- 进度条旁显示「已找到 N 个击杀」

### UI-06　上传阶段无进度反馈

`app.js` 上传时只显示「上传中…」。951MB 素材在慢速 WiFi 下可能传几分钟，
**没有任何百分比进度**（`fetch` 默认不提供上传进度，需要用 `XMLHttpRequest`）。

**建议**：改用 `XMLHttpRequest` 拿 `upload.onprogress`。

### UI-07　文件列表的移除操作没有确认与撤销

点击文件名即移除（`li.onclick`），**没有确认、没有撤销**。误触就白选了。
且列表项没有明确的「×」按钮，靠"点标题"这个隐性交互。

**建议**：加显式删除按钮 + 移除后 5 秒内可撤销的提示条。

### UI-08　没有进度/结果的可分享与任务列表

`?job=` 链接可分享，但**没有"我的任务列表"**。用户传了 5 段视频、跑了 3 次，
关掉页面后找不回来之前的成片（文件在 `web_runs/jobs/` 里，但界面无入口）。

**建议**：首页加"最近任务"列表（读本地任务目录即可，成本很低）。

---

## 三、中等：信息密度与专业度 🟡

### UI-09　三个锚点选项的说明不足以让用户做决定

现在的文案：

| 选项 | 说明 |
| --- | --- |
| 个人击杀计数 | 右上角小剑旁的数字，每次 +1 是一次击杀 · 观战/回放用这个 |
| 团队比分 N vs M | 读顶部比分变化，双方击杀都算 · 比分被遮挡时读不到 |
| 击杀播报文字 | 找「二连击破」「团灭」等字样 · 自己打的录屏用这个 |

**问题**：用户并不知道自己的素材是"观战"还是"自己打的"。文案是给懂行的人看的。

**建议**：加**引导式判断**，例如以问题形式呈现：
- 「这段录屏里，**你自己在操作角色**吗？」→ 是 → 击杀播报文字
- 「是**看别人打**（观战/回放）？」→ 是 → 个人击杀计数
- 不确定 → 提供「自动判断」按钮（后端可先试 kills 再试 broadcast）

### UI-10　「个人击杀计数」缺少重要限制说明

该锚点只统计**我方**击杀。用户在多人视角下会预期剪出全场击杀，**实际会少一半**。
界面上没有任何提示。

**建议**：选项说明补一行「只统计你这一边的击杀；对方击杀需选「团队比分」」。

### UI-11　缺少「这类素材我该选哪个」的失败引导

实测：给一段非对局视频选 `kills`，任务失败并提示「击杀计数读取率只有 0%…」。
错误是清楚的，但**没有告诉用户下一步该干什么**（换锚点试试）。

### UI-12　步骤编号不连续

页面有 5 张卡片，编号是 1（选择录屏）、2（怎么找击杀）、3（背景音乐）、4（处理进度）、5（成片预览）。
但**进度页和结果页初始是隐藏的**，用户打开时只看到 1、2、3 —— 编号断层。

**建议**：把「处理进度」「成片预览」改为不参与编号，或用 1-3 + 无编号。

### UI-13　页面下半部大片空白

1280×1400 视口下，内容只占上 2/3，底部约 400px 空白。内容少的时候显得"没做完"。

**建议**：`main` 用 `min-height: calc(100vh - 160px)` + 内容垂直居中/分布，
或补充一个"使用说明/示例"区块。

### UI-14　缺少产品说服力元素

面向"普通玩家 + 专业创作者"的 SaaS，目前页面上**没有任何**：
- 效果示例（前后对比）
- 支持的游戏 / 素材类型说明
- 输出规格说明（分辨率、码率、时长上限）
- 免费额度说明（商业化后必备）

**这是"Demo 感"的根源**，也是产品原则第 3、4 条未达成的直接原因。

### UI-15　无 favicon、无 PWA、无深浅色跟随系统

浏览器标签页是默认图标；无 `manifest`；配色固定深色，不跟随系统。

---

## 四、轻微 🟢

| # | 问题 | 位置 |
| --- | --- | --- |
| UI-16 | 选项 radio 圆点与文字基线对齐略偏 | `style.css` `.option input { margin-top: 4px }` |
| UI-17 | 「每个击杀截取」行信息挤在一行，单位与输入框间距不均 | `index.html` `.span-row` |
| UI-18 | 选项说明文字 12px + muted 色，对比度偏低（可访问性） | `style.css` `.option span` |
| UI-19 | 拖拽区只有 `drag` 类名反馈，缺少拖入时的强调态 | `app.js` |
| UI-20 | 页脚文案重复了顶栏的"本地运行"信息 | `index.html` |
| UI-21 | 结果页片段列表不显示片段时长（只有时间点） | `app.js` `renderJob()` |

---

## 五、改进优先级建议

| 优先级 | 事项 | 工作量 |
| --- | --- | --- |
| **P0** | UI-01 移动端溢出（**必须先修，否则手机端等于没有产品**） | 0.5 天 |
| **P0** | UI-04 错误页加重试 | 0.5 天 |
| **P1** | UI-03 按钮禁用态 + UI-09/10 锚点引导与限制说明 | 1 天 |
| **P1** | UI-06 上传进度 + UI-05 骨架屏与击杀计数实时反馈 | 1.5 天 |
| **P1** | UI-14 产品说服力区块（示例/规格/额度） | 2 天（需素材） |
| **P2** | UI-02 加载骨架与超时 + UI-08 最近任务列表 | 1.5 天 |
| **P2** | UI-07 撤销 + UI-12 编号 + UI-13 留白 | 1 天 |
| **P3** | UI-15 favicon/PWA + 其余轻微项 | 0.5 天 |

**合计约 8.5 天**可让 Web 层从"工程 Demo"达到"可对外演示的 SaaS 首页"水准，
且**全部是前端改动，不触碰引擎**，风险低。


---

## 第 7 章　半成品缺陷审查（产品 / UI / 全栈三视角）

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> 视角：产品经理 + UI/UX 设计师 + 全栈工程师
> **本清单不为了显得完成度高而隐瞒问题**，实测发现的全部列出。

---

## 一、致命缺陷（🔴 阻断商业化或直接不可用）

### D-01　仓库无 LICENSE，`pyproject.toml` 也没声明 license

**证据**：`ls LICENSE*` → 不存在；`grep license pyproject.toml` → 无。
**现状**：仓库是 **Public**。按 GitHub 默认规则，**无许可证 = 保留所有权利**，
他人既不能合法使用、也不能商用，而项目本身也无法被安全分发。
`docs/LICENSES.md` 审的是**依赖**许可证，不是项目自身许可证。
**影响**：法律风险；若要做开源获客/生态，当前状态不可用。
**建议**：加 `LICENSE`（若打算商业化，建议选 **BUSL-1.1** 或自定义 "仅供非商业使用"；
若要开源获客则 Apache-2.0 / MIT），并在 `pyproject.toml` 补 `license` / `authors` / `classifiers`。
**工作量**：10 分钟。

### D-02　完全没有任何鉴权与用户体系

**证据**：`grep -rn "Depends\|Authorization\|auth" web/` → **零结果**；
`web/app.py:130` 的 `get_video(job_id)` 只凭 id 就返回成片文件。
**现状**：
- 无用户表、无登录、无 token
- `job_id = uuid4().hex[:12]`（48 位熵，暴力穷举不现实，但**不是访问控制**）
- 任何拿到 URL 的人即可下载他人成片 —— 而 URL 会通过**截图、日志、Referer 头、聊天转发**泄露
- `JobManager._jobs` 字典**只增不减**，进程内永久保留所有任务

**影响**：**上公网 = 任意用户可访问他人视频**。这是不可上线级别的缺陷。
**建议**：引入用户体系后，所有 `/api/jobs/*` 查询必须带 `user_id` 条件，
越权返回 403 且不泄露资源是否存在（`docs/SECURITY.md` 2.5 已写明此要求）。

### D-03　没有数据库，任务状态在内存里

**证据**：`grep -rln "sqlalchemy\|alembic\|asyncpg\|sqlite3"` → **零结果**；
`web/jobs.py:153` `self._jobs[job_id] = job`，进程内字典。
**现状**：
- **进程重启 → 所有任务与成片索引丢失**（文件还在磁盘上，但接口查不到）
- 无法实现用户额度、订单、审计、TTL 删除
- `.env.example` 里的 `DATABASE_URL` 是**占位符，从未被任何代码读取**（见 D-04）
**影响**：**这是从"本地工具"到"SaaS"最核心的缺失项**，阻断额度/支付/多用户/审计全部能力。
**建议**：SQLAlchemy 2.x + Alembic；先建 `users` / `jobs` / `job_clips` 三张表即可解锁主流程
（模型建议见《项目技术架构.md》第 4 节）。

### D-04　`.env.example` 与实际代码脱节（配置是纯装饰）

**证据**：`grep -rn "dotenv\|env_file\|os.environ\|getenv" src web` → **零结果**；
`grep -rn "pydantic_settings" src web` → **零结果**。
**现状**：
- `pydantic-settings` **已安装但从未 import**（无用依赖）
- `.env.example` 里 20+ 个环境变量（数据库、S3、JWT、微信支付）**全部从未被读取**
- 唯一读环境变量的地方是 `app.py` 的 `from fastapi import ... Form`，与 `.env` 无关
**影响**：接手方若按 `.env.example` 配好环境变量启动，**不会有任何效果**，且会误以为已接入。
**建议**：二选一 —— 要么接上 `pydantic-settings` 让配置真正生效，
要么在 `.env.example` 顶部明确标注「**以下为 V0.4 规划占位，当前版本不读取**」。

### D-05　移动端页面横向溢出被裁切（产品可用性阻断）

详见《UI与交互问题清单》UI-01。**实测**：390px 视口下顶栏徽章与多处说明文字被裁。
产品核心用户是手机玩家，**这一项不修，手机端等于没有产品**。

### D-06　上传的视频永不删除（磁盘与隐私双风险）

**证据**：`grep -rn "rmtree\|unlink" web/` 只有**上传失败时**的清理；
成功的 `web_runs/uploads/<batch>/` 与 `web_runs/jobs/<id>/` **没有任何 TTL 或删除逻辑**。
**现状**：
- `VIDEO_TTL_HOURS=24` 写在 `.env.example` 里但**从未被读取**
- 用户上传的**完整游戏录屏**（可能含语音/聊天/他人画面）永久留在磁盘
- 无"用户主动删除"入口
**影响**：磁盘会持续膨胀；**隐私承诺落空**（`docs/SECURITY.md` 2.1 明确要求 TTL）。
**建议**：Web 层加后台清理任务（按 `created_at` 扫过期目录）+ 每个任务加"删除"按钮。

### D-07　无任何限流 / 防滥用 / 资源上限

**现状**：
- 上传只限制单文件 2GB 与总时长 30 分钟（`MAX_TOTAL_DURATION`），**没有并发任务数限制**
- 单 worker 串行 → 一个人传 8 个大文件，**其他人全部排队**
- 无 IP 限流、无用户配额、无速率限制
**影响**：公网上一个恶意用户即可占满机器。
**建议**：按用户限并发 + 限流 + 配额（依赖 D-03 的数据库）。

---

## 二、严重缺陷（🟠 影响功能正确性或核心体验）

### D-08　`kills` 锚点的 ROI 硬编码为 1920×1080 像素坐标

**证据**：`src/kingclip/kill_counter.py` 的 `DEFAULT_KILL_RECT = (1448/1920, 128/1080, 38/1920, 42/1080)`
—— 分子分母都是 1920/1080 的**绝对像素**，而其他所有 ROI 都在 `configs/roi/profiles.yaml` 里。
**影响**：换 720p / 2K / 20:9 机型 → 裁到错误区域 → **完全读不到**（读取率 0%）。
**建议**：移入 `configs/roi/profiles.yaml`，按 profile 组织；或改成基于**画面比例**的自适应定位
（现有 `locate_score_rect` 思路，但只对比分做过）。

### D-09　`score` 锚点存在确认的误报

**证据**：真实素材 168.17/168.33/168.5s 处报了 3 次击杀，
**抽帧目视确认这三个时刻比分始终是 3vs0，从未变化**。
**影响**：把非战斗画面剪进成片。成因推测：`use_det=False` 整块识别时 HUD 叠字造成误读，
单帧误读被单调性约束当成真击杀。
**建议**：加「连续两帧确认」机制 —— 比分变化必须在相邻两帧都被读到才采信。

### D-10　复活/观战界面过滤按占比阈值，短暂灰屏漏过

**证据**：成片 35s 处仍有约 1 秒复活界面（灰度 36.9、颜色 1642，判定特征明确）。
**原因**：`build_candidates` 只在「窗口内死亡帧占比 >25%」时整段丢弃，
1 秒灰屏只占 4%，不触发。
**影响**：成片出现明显穿帮的灰屏片段。
**建议**：改为**逐帧剔除** —— 在切片阶段跳过灰屏帧，或把灰屏检测下沉到渲染前的片段规划。

### D-11　慢动作功能只在合成样本验证过，真实效果未知

**证据**：`docs/TEST_REPORT.md` 4.17 记录：用户提供的参考视频里**没有可靠的可验证慢动作**
（高帧重复率无法区分慢动作与定格）；功能靠合成样本（时间轴已知）验收。
**影响**：真实使用可能检出误报（把定格当慢动作）导致画面异常拉伸。
**建议**：`--slow-copy` 保持默认关闭；接入前先在多段真实参考视频上验证误报率。

### D-12　CI 的真实渲染测试失败不阻塞合并

**证据**：`.github/workflows/ci.yml` 最后一步 `pytest -m "slow" -q` 带 `continue-on-error: true`。
**影响**：真实 FFmpeg/OCR 链路坏掉，CI 依然是绿的。
**建议**：去掉该标记；同时 CI 只测 Ubuntu + py3.11/3.12，
**而开发机是 Windows + py3.13**，两条都未覆盖。

### D-13　任务队列无超时、无取消、无背压

**现状**：`ThreadPoolExecutor(max_workers=1)`，无任务超时、无取消接口、
无队列长度上限。用户点"开始剪辑"后只能等，无法中止。
**影响**：一个 30 分钟素材能占住唯一 worker 很久，后续请求全部堆着。

### D-14　错误信息可能泄露服务器绝对路径

**证据**：`web/jobs.py:176` `self._fail(job, str(exc))`、
`web/app.py:117` `raise HTTPException(400, str(exc))` —— 异常原文直接外抛。
异常里常含绝对路径（如 `C:\Users\Admin（无密码）\...`）。
**影响**：泄露本机用户名与目录结构。

---

## 三、中等缺陷（🟡 健壮性 / 可维护性）

### D-15　CLI 与 Web 存在两套几乎相同的锚点扫描逻辑

`cli.py` 的 `_score_marks` / `_kill_moments` 与 `web/jobs.py` 的 `_plans_for` 各自实现了一遍
"读缓存 → 否则扫描 → 写缓存"，参数名也不同（`--score-fps` vs `--kills-fps`）。
**建议**：抽到 `src/kingclip/` 的统一服务层，CLI 与 Web 都调用它。

### D-16　硬编码参数散落在代码里，未进配置

| 值 | 位置 | 应移到 |
| --- | --- | --- |
| 击杀计数 ROI | `kill_counter.py` | `configs/roi/profiles.yaml` |
| 参考音乐时长 / 手动上限 | `cli.py` 默认值 | `configs/default.yaml` |
| 单任务最大总时长 30 分钟 | `web/jobs.py` | 配置 + 环境变量 |
| 单文件 2GB | `web/app.py` | 环境变量（`.env.example` 里已有 `MAX_UPLOAD_MB` 但没接） |
| 候选评分权重 | `select.py` 常量 | 配置（不同用户口味不同） |
| 平衡桶数 4 | `select.py` | 配置 |
| 慢动作倍率上限 2.0 | `clip.py` | 配置 |

### D-17　`except Exception` 吞异常的地方有 6 处

`audio.py:44`、`dataset.py:269`、`metrics.py:51`、`pipeline.py:114`、`restyle.py:400`、`web/jobs.py:177`。
其中 `restyle.py:400`（`extend_tail` 里的 `probe`）是**静默**的 —— 探测失败就放弃延长收尾镜头，
用户看不到任何提示。
**建议**：静默处至少加日志；能区分异常类型的地方不要用宽泛捕获。

### D-18　`JobManager._jobs` 无淘汰策略

任务字典只增不减，长时间运行会累积全部任务对象（含 clips 列表）。
配合 D-06 的磁盘不清理，长跑服务内存与磁盘双涨。

### D-19　无 LICENSE 之外的法务资产缺失

无 `NOTICE`、无 `CONTRIBUTING.md`、无 `CODE_OF_CONDUCT`、无 `SECURITY.md` 面向用户的版本
（仓库里 `docs/SECURITY.md` 是内部策略文档，不是 GitHub 社区用的安全策略文件）。

---

## 四、测试质量缺陷（🟡）

### D-20　测试存在"自证式"倾向

`kingclip.testing.synth` 生成的合成样本，其播报文字的**绘制位置与 ROI 配置是同步演进的**
（历史上两者一起错，测试却全绿）。这意味着**合成样本无法发现 ROI 定位错误**，
只能验证"逻辑自洽"。TEST_REPORT 4.5 已诚实记录了这一点，但接手方极易误判。

### D-21　关键路径无测试覆盖

| 未覆盖 | 风险 |
| --- | --- |
| `kills` / `score` 在**真实素材**上的端到端（只有 monkeypatch 的单元测试） | ROI 写错时无人发现 |
| 移动端/窄视口渲染 | D-05 就是这么漏的 |
| 任务取消、超时、大文件边界（接近 2GB） | 生产事故 |
| 多用户越权 | D-02 |
| 长时间运行的内存/磁盘增长 | D-06 / D-18 |

### D-22　CI 与本机环境不一致

CI：Ubuntu + Python 3.11/3.12；本机：Windows + Python 3.13.14。
**Windows 特有的中文路径、内存读取、PowerShell 限制都没有 CI 覆盖。**

---

## 五、SaaS 化阻断项清单（按优先级）

| # | 阻断项 | 依赖 | 工作量估计 |
| --- | --- | --- | --- |
| 1 | **用户体系 + 鉴权** | 数据库 | 3~5 天 |
| 2 | **数据库 + 迁移** | — | 3~5 天 |
| 3 | **任务持久化**（替代内存字典） | 数据库 | 1~2 天 |
| 4 | **多用户数据隔离** | 1 + 2 | 1 天 |
| 5 | **对象存储 + 预签名直传** | — | 2~3 天 |
| 6 | **视频 TTL + 用户主动删除** | 数据库 + 对象存储 | 1~2 天 |
| 7 | **会员额度 + 配额扣减** | 数据库 | 2~3 天 |
| 8 | **支付回调（验签/金额/幂等）** | 数据库 | 3~5 天（需商户资质） |
| 9 | **限流 / 防滥用** | 1 + 2 | 1~2 天 |
| 10 | **后台管理** | 2 | 3~5 天 |
| 11 | **可观测性（结构化日志 + 监控）** | — | 2 天 |
| 12 | **容器化 + CI/CD + HTTPS** | — | 2~3 天 |

**合计约 25~35 人日**（不含支付资质申请与法务审核周期）。

---

## 六、被明确排除的问题（不是缺陷，但接手方需知道）

| 项 | 说明 |
| --- | --- |
| 字幕默认关闭 | 是**产品决定**（用户反馈"观众看的是操作，不是标签"），不是未完成 |
| 不内置 BGM 素材 | 是**版权决定**，BGM 走用户上传或从参考视频抽轨 |
| 无 GPU | 设计如此，CPU 可跑是硬约束（二手笔记本场景） |
| 合成样本不能代表准确率 | 已在 `docs/TEST_REPORT.md` 第 2 节诚实声明 |
| 8 次个人击杀 ≠ 漏读 | 已交叉验证：剑计数只统计我方，双方共 31 次 |


---

## 第 8 章　数据库与接口

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`

---

## 一、数据库现状（**必须先读这一节**）

### 1.1 结论：**当前版本没有任何数据库**

| 项 | 状态 | 证据 |
| --- | --- | --- |
| ORM / 数据库驱动 | ❌ 无 | `grep -rln "sqlalchemy\|alembic\|asyncpg\|sqlite3"` → 零结果 |
| 依赖声明 | ❌ 无 | `pyproject.toml` 的 `dependencies` 里没有任何 DB 包 |
| 表结构 / 模型 | ❌ 无 | 无 `models.py`、无 `schema.py` |
| 迁移工具 | ❌ 无 | 无 `alembic.ini`、无 `migrations/` 目录 |
| 实际读写 | ❌ 无 | 无任何 SQL 语句 |
| 数据库文件 | ❌ 无 | 仓库里没有 `.db` / `.sqlite` |

**`.env.example` 里的 `DATABASE_URL=postgresql+asyncpg://...` 是占位符，从未被任何代码读取。**
同理，`S3_*`、`JWT_*`、`WECHAT_PAY_*`、`VIDEO_TTL_HOURS`、`MAX_UPLOAD_MB`、`MAX_DURATION_MIN`
这 20+ 个环境变量**全部未接入**（`grep -rn "os.environ\|getenv\|env_file" src web` → 零结果）。

### 1.2 当前数据存放在哪

| 数据 | 位置 | 生命周期 |
| --- | --- | --- |
| 任务状态（含片段列表） | `JobManager._jobs` 进程内字典 | **进程重启即全丢** |
| 上传的原视频 | `web_runs/uploads/<batch>/` | **永不删除** |
| 裁剪片段与成片 | `web_runs/jobs/<id>/` | **永不删除** |
| CLI 产物 | `out/` | 手工清理 |

### 1.3 商业化需要的数据模型（**建议，尚未实现**）

```sql
-- 用户
users(
  id            UUID PK,
  email         TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,          -- bcrypt/argon2，绝不存明文
  role          TEXT NOT NULL DEFAULT 'user',   -- user | creator | admin
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
)

-- 订阅与额度
subscriptions(
  id             UUID PK,
  user_id        UUID FK -> users(id),
  plan           TEXT NOT NULL,          -- free | standard | pro
  quota_minutes  INT  NOT NULL,         -- 周期内可用分钟数
  expires_at     TIMESTAMPTZ NOT NULL
)

-- 任务
jobs(
  id            UUID PK,
  user_id       UUID FK -> users(id),    -- 所有查询必须带此条件
  status        TEXT NOT NULL,          -- queued|running|done|failed
  anchor        TEXT NOT NULL,          -- broadcast|kills|score
  params_json   JSONB NOT NULL,         -- kill_pre/kill_post/anchor 等
  bgm_source    TEXT NOT NULL DEFAULT '',
  input_keys    TEXT[] NOT NULL,        -- 对象存储 key 列表
  output_key    TEXT,                   -- 成片 key
  duration_sec  FLOAT NOT NULL DEFAULT 0,
  error         TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at    TIMESTAMPTZ NOT NULL   -- TTL，到期由清理任务删除
)

-- 片段（单独存表，支持"改模板重剪"而不重新识别）
job_clips(
  id          UUID PK,
  job_id      UUID FK -> jobs(id) ON DELETE CASCADE,
  ordinal     INT NOT NULL,
  source_key  TEXT NOT NULL,
  start_sec   FLOAT NOT NULL,
  duration_sec FLOAT NOT NULL,
  label       TEXT NOT NULL,
  UNIQUE(job_id, ordinal)
)

-- 额度流水（幂等靠 UNIQUE 约束，不靠应用层判断）
quota_ledger(
  id         UUID PK,
  user_id    UUID FK -> users(id),
  delta_sec  INT NOT NULL,
  reason     TEXT NOT NULL,
  ref_id     TEXT,                      -- 幂等键，如支付回调单号
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(user_id, ref_id, reason)
)

-- 支付
payments(
  id           UUID PK,
  user_id      UUID FK -> users(id),
  order_no     TEXT UNIQUE NOT NULL,    -- 幂等键
  amount_cents INT NOT NULL,            -- 以分为单位，禁止浮点
  plan         TEXT NOT NULL,
  status       TEXT NOT NULL,           -- pending|paid|refunded|closed
  paid_at      TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)

-- 审计
audit_logs(
  id         BIGSERIAL PK,
  user_id    UUID,
  action     TEXT NOT NULL,             -- login|create_job|delete|payment|quota
  target     TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
```

**设计要点**
1. `jobs.user_id` 是**所有查询的强制条件**（`docs/SECURITY.md` 2.5 明确要求）。
2. `job_clips` 单独存表：识别是分钟级的，重剪是秒级的，产品化后「换个模板重出片」是高频需求。
3. 额度用 `quota_ledger` 流水表 + 唯一约束做幂等，**不能靠应用层先查后写**。
4. 金额用整数分，**禁止浮点**。
5. `expires_at` 落在 jobs 上，清理任务按它扫。

---

## 二、接口全量文档

服务端实现：`web/app.py`，工厂函数 `create_app(web_root)`。

### 2.1 `GET /api/health`

健康检查。

**响应 200**
```json
{ "ok": true, "service": "kingclip-demo" }
```

### 2.2 `POST /api/jobs`

创建剪辑任务。

**Content-Type**：`multipart/form-data`

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `videos` | file[] | ✅ | — | 1~8 段视频。支持 `.mp4/.mov/.mkv/.avi/.flv/.m4v`，单文件 ≤2048MB |
| `bgm_audio` | file | ❌ | — | 背景音乐。`.mp3/.m4a/.aac/.wav/.flac/.ogg/.opus` |
| `bgm_video` | file | ❌ | — | 参考视频，抽其音轨作 BGM |
| `anchor` | string | ❌ | `broadcast` | `broadcast` \| `kills` \| `score` |
| `kill_pre` | float | ❌ | `3.0` | 锚点向左取多少秒 |
| `kill_post` | float | ❌ | `2.0` | 锚点向右取多少秒 |

**行为**：`bgm_audio` 与 `bgm_video` 同时给时，**`bgm_audio` 优先**。

**响应 202**
```json
{
  "id": "0465a5a8c559",
  "status": "queued",
  "stage": "queued",
  "stage_label": "排队中",
  "progress": 0.0,
  "message": "",
  "error": "",
  "videos": ["362ac1_知意 意识仓 2026-11-29 16-29-50.mp4"],
  "clip_count": 0,
  "anchor": "kills",
  "anchor_label": "个人击杀计数（观战/回放）",
  "kill_pre": 3.0,
  "kill_post": 2.0,
  "clips": [],
  "duration_sec": 0.0,
  "has_output": false,
  "bgm_source": ""
}
```

**错误响应 400**（`detail` 为中文说明）
- `不支持的文件类型: .txt`
- `单个文件超过 2048MB`
- `上传的文件是空的`
- `一次最多 8 段视频`
- `未知的识别方式: xxx`
- `左右时长不能为负` / `左右时长之和必须大于 0`

### 2.3 `GET /api/jobs/{job_id}`

查询任务状态。前端每 0.7 秒轮询一次。

**响应 200**：结构同上（完整 Job snapshot）。

**关键字段语义**

| 字段 | 说明 |
| --- | --- |
| `status` | `queued` / `running` / `done` / `failed` |
| `stage` | `queued`/`analyzing`/`clipping`/`concatenating`/`mixing`/`done`/`failed` |
| `progress` | 0~100，非严格单调（按阶段跳变） |
| `message` | 人类可读的当前进度（如"读到 8 次击杀（计数 1→8，读取率 100%）"） |
| `error` | 失败原因；实测样例：`击杀计数读取率只有 0%（0/80），可能不是该 HUD 布局，或计数被面板遮挡。用 --rect 手动指定。` |
| `clips[]` | 每个片段：`{video, event_type, label, timestamp, confidence}` |
| `duration_sec` | 成片时长 |

**错误 404**：`任务不存在`

### 2.4 `GET /api/jobs/{job_id}/video`

在线预览。返回 MP4，**支持 Range 请求**（可拖动进度条）。

- 响应头 `content-type: video/mp4`，`content-disposition: inline`
- 错误 404：`成片还没准备好`
- 错误 410：`成片文件已被清理`

> ⚠️ **无鉴权**：任何知道 `job_id` 的人都能拿到文件。见《半成品缺陷审查》D-02。

### 2.5 `GET /api/jobs/{job_id}/download`

下载导出。与 `/video` 相同，但 `content-disposition: attachment`，
文件名 `kingclip_<job_id>.mp4`。

### 2.6 静态资源

`GET /` → `web/static/index.html`；`/app.js`、`/style.css` 同理。

---

## 三、CLI 接口（等价能力）

Web 的每个能力都有对应 CLI 命令，便于脚本化与排障：

| CLI 命令 | 对应 Web 行为 |
| --- | --- |
| `kingclip analyze <v>` | 播报锚点识别（产出 events.json） |
| `kingclip kills <v> --save <f>` | 个人击杀计数扫描 |
| `kingclip score <v> --save <f>` | 团队比分扫描 |
| `kingclip score-eval --pred --truth` | 时间戳误差评估 |
| `kingclip style <ref>` | 参考视频风格分析 |
| `kingclip restyle <素材> --style <f>` | 参考风格重组 |
| `kingclip restyle ... --anchors kills --kill-pre 3 --kill-post 2` | 与 Web 的 kills 模式等价 |
| `kingclip evaluate --annotations --pred` | P/R/F1 评估 |
| `kingclip dataset --samples --annotations` | 数据集审计 |

---

## 四、接口层的已知问题

| # | 问题 | 影响 |
| --- | --- | --- |
| 1 | 无鉴权、无用户隔离 | 越权访问（**阻断商业化**） |
| 2 | `job_id` 是唯一凭证 | URL 泄露即文件泄露 |
| 3 | 无分页（`clips[]` 全量返回） | 素材多时响应体大 |
| 4 | 无幂等（重复 POST 会创建多个任务） | 弱网重试造成重复计费 |
| 5 | 无请求取消 | 12 分钟素材跑完前无法中止 |
| 6 | 错误信息含绝对路径 | 泄露本机用户名与目录 |
| 7 | 无速率限制 | 单用户可占满 worker |
| 8 | 无 CORS 配置 | 前后端分离部署会受阻（当前同源，无需） |
| 9 | 无 OpenAPI 鉴权方案 | 接入网关时需重做 |


---

## 第 9 章　API 完整参考（含可直接复制的 curl 示例）

> 所有示例均针对 `python -m kingclip web --port 8021` 验证过。

---

### 9.1 服务形态

```
FastAPI 应用工厂：web.app.create_app(web_root: Path | None = None)
默认 web_root = <项目根>/web_runs
  ├─ web_runs/uploads/<batch12hex>/     上传的原视频
  └─ web_runs/jobs/<job12hex>/          片段与成片
```

静态资源挂载在 `/`，首页为 `web/static/index.html`。
**应用本身无鉴权、无 CORS 配置**（前后端同源）。

---

### 9.2 `GET /api/health`

```bash
curl http://127.0.0.1:8021/api/health
```
```json
{ "ok": true, "service": "kingclip-demo" }
```

---

### 9.3 `POST /api/jobs`

```bash
# 最小调用（只用播报锚点）
curl -X POST http://127.0.0.1:8021/api/jobs \
  -F "videos=@data/sample.mp4"

# 个人击杀计数锚点 + 左右定长
curl -X POST http://127.0.0.1:8021/api/jobs \
  -F "videos=@录屏.mp4" \
  -F "anchor=kills" -F "kill_pre=3" -F "kill_post=2"

# 多段 + 从参考视频抽 BGM
curl -X POST http://127.0.0.1:8021/api/jobs \
  -F "videos=@a.mp4" -F "videos=@b.mp4" \
  -F "bgm_video=@参考视频.mp4" \
  -F "anchor=score"
```

**参数表**

| 字段 | 类型 | 必填 | 默认 | 校验 |
| --- | --- | --- | --- | --- |
| `videos` | file[] | ✅ | — | 1~8 个；后缀 ∈ `.mp4/.mov/.mkv/.avi/.flv/.m4v`；单文件 ≤2048MB；非空 |
| `bgm_audio` | file | ❌ | — | 后缀 ∈ `.mp3/.m4a/.aac/.wav/.flac/.ogg/.opus` |
| `bgm_video` | file | ❌ | — | 同 videos 后缀；抽其音轨作 BGM |
| `anchor` | string | ❌ | `broadcast` | ∈ `broadcast` / `kills` / `score` |
| `kill_pre` | float | ❌ | `3.0` | ≥0；与 post 之和 >0 |
| `kill_post` | float | ❌ | `2.0` | ≥0 |

**优先级**：`bgm_audio` > `bgm_video`；`bgm_audio` 与 `bgm_video` 同时提供时用前者。

**响应 202**（完整 Job snapshot 字段见第 8.4 节）

**错误 400**

```json
{ "detail": "不支持的文件类型: .txt" }
{ "detail": "单个文件超过 2048MB" }
{ "detail": "上传的文件是空的" }
{ "detail": "一次最多 8 段视频" }
{ "detail": "未知的识别方式: xxx" }
{ "detail": "左右时长不能为负" }
{ "detail": "左右时长之和必须大于 0" }
```

---

### 9.4 `GET /api/jobs/{job_id}`

```bash
curl http://127.0.0.1:8021/api/jobs/0465a5a8c559
```

**完整响应（实测）**

```json
{
  "id": "0465a5a8c559",
  "status": "done",
  "stage": "done",
  "stage_label": "完成",
  "progress": 100.0,
  "message": "",
  "error": "",
  "videos": ["362ac1_知意 意识仓 2026-11-29 16-29-50.mp4"],
  "clip_count": 8,
  "anchor": "kills",
  "anchor_label": "个人击杀计数（观战/回放）",
  "kill_pre": 3.0,
  "kill_post": 2.0,
  "clips": [
    { "video": "362ac1_....mp4", "event_type": "kill", "label": "击杀 K1",
      "timestamp": 121.5, "confidence": 1.0 },
    { "video": "...", "event_type": "kill", "label": "击杀 K2",
      "timestamp": 220.5, "confidence": 1.0 }
  ],
  "duration_sec": 40.09,
  "has_output": true,
  "bgm_source": ""
}
```

**状态机**

```
queued ──→ running ──→ analyzing ──→ clipping ──→ concatenating ──→ mixing ──→ done
                        └──────────── 任意阶段异常 ─────────────→ failed
```

`stage` 只在 `analyzing` 之后推进；`progress` 按阶段跳变（3→50→78→88→100），非严格线性。

**失败响应**（`status="failed"`）

```json
{
  "status": "failed", "stage": "failed", "stage_label": "失败",
  "error": "击杀计数读取率只有 0%（0/80），可能不是该 HUD 布局，或计数被面板遮挡。用 --rect 手动指定。",
  "progress": 100.0
}
```

---

### 9.5 `GET /api/jobs/{job_id}/video`

```bash
curl -i http://127.0.0.1:8021/api/jobs/0465a5a8c559/video
```
- `content-type: video/mp4`、`content-disposition: inline`
- **支持 Range 请求**（前端可拖动进度条）：
  ```bash
  curl -i -H "Range: bytes=0-1023" http://127.0.0.1:8021/api/jobs/<id>/video
  # HTTP/1.1 206 Partial Content
  ```
- 错误 404 `成片还没准备好` / 410 `成片文件已被清理`

---

### 9.6 `GET /api/jobs/{job_id}/download`

```bash
curl -OJ http://127.0.0.1:8021/api/jobs/0465a5a8c559/download
# 保存为 kingclip_0465a5a8c559.mp4
```

---

### 9.7 静态资源

```
GET /            → index.html
GET /app.js      → web/static/app.js
GET /style.css   → web/static/style.css
```

前端 `app.js` 里的 URL 用法：
```js
form.append("anchor", state.anchor);
form.append("kill_pre",  $("kill-pre").value  || "3");
form.append("kill_post", $("kill-post").value || "2");
```

---

## 附录 A　配置项逐条说明

### A.1 `configs/default.yaml`

| 键 | 默认 | 含义与调参提示 |
| --- | --- | --- |
| `fps` | 2.0 | 抽帧率。1 FPS 可能漏掉约 2 秒的播报。**调高会线性增加耗时**（OCR 逐帧串行） |
| `max_frames` | 0 | 0 = 不限；调试时限制处理帧数 |
| `save_screenshot` | true | 是否保存事件截图 |
| `screenshot_mode` | roi | `roi` 裁剪区域 / `frame` 整帧 |
| `video.scale_width` | 0 | 0 = 原始分辨率；>0 先等比缩放再裁 ROI（可加速，但会损失小字精度） |
| `video.max_duration_sec` | 0 | 0 = 不限 |
| `ocr.limit_side_len` | **320** | **性能关键**。默认 736 会把小 ROI 放大 2.6 倍再检测，单帧 657ms → 50ms。调大伤性能，调小伤精度 |
| `ocr.limit_type` | max | 缩放策略 |
| `ocr.use_cls` | false | 方向分类器。播报条是水平文字，关掉省 ~10ms |
| `ocr.use_det` | true | **检测层开关**。比分/计数锚点用 `False`（整块当一行，快且不受剑形图标干扰） |
| `ocr.intra_op_num_threads` | 0 | 0 = 由 onnxruntime 决定 |
| `ocr.min_confidence` | 0.45 | 低于此值丢弃 |
| `gate.enabled` | **false** | ⚠️ 真实游戏 ROI 背景是"活的画面"，门控几乎放行全部帧。**盲目开启只会造成漏检** |
| `gate.min_text_ratio` | 0.002 | 仅 enabled=true 时生效 |
| `gate.blur_kernel` | 5 | 局部对比度计算的模糊核 |
| `dedupe.merge_window_sec` | 2.5 | 同类型合并窗（播报常驻约 2 秒） |
| `dedupe.cascade_window_sec` | 8.0 | 连杀级联抑制窗 |
| `dedupe.suppress_lower_tiers` | true | 窗内出现更高阶连杀时丢弃低阶 |
| `clip.default_pre` | 12.0 | 默认前摇（播报在击杀**之后**，所以前摇更长） |
| `clip.default_post` | 8.0 | 默认后摇 |
| `clip.per_event_pre.first_blood` | 8.0 | 一血的前摇覆盖（更短） |
| `clip.per_event_pre.team_wipe` | 10.0 | 团灭前摇覆盖 |
| `clip.per_event_post.team_wipe` | 6.0 | 团灭后摇覆盖 |
| `clip.merge_overlap` | true | 相邻片段重叠时合并 |
| `clip.max_total_sec` | 0 | 0 = 不限 |
| `clip.min_segment_sec` | 1.0 | 短于此的片段丢弃 |
| `clip.crf` | 23 | 23 已明显小于 20 的体积；再低会糊 |
| `clip.preset` | veryfast | 编码预设 |
| `clip.audio_bitrate` | 128k | 音频码率 |
| `clip.max_bitrate` | 8M | **码率上限**：1080p60 游戏画面只靠 CRF 会到 15~20Mbps（5 分钟集锦 700MB+，没法分享） |
| `clip.subtitle.enabled` | **false** | 默认关闭，不要往画面上盖字 |
| `clip.subtitle.font_name` | Microsoft YaHei | ⚠️ **仅本机预览可用，不可随产品分发**（微软商业授权）。正式出片换思源黑体/Noto Sans SC（SIL OFL 1.1） |
| `clip.subtitle.font_size_ratio` | 0.05 | 字号 = 画面高 × 该比例 |
| `clip.subtitle.outline` | 2.5 | 描边宽度（亮背景也看得清） |
| `clip.subtitle.margin_v_ratio` | 0.18 | 距底 = 画面高 × 该比例（避开底部技能按钮） |
| `clip.subtitle.start` / `duration` | 0.25 / 2.0 | 出现时机与持续时长 |
| `keywords_file` | configs/keywords.yaml | 关键词表路径 |
| `roi_profile` | default_16x9 | ROI profile 名 |
| `roi_file` | configs/roi/profiles.yaml | ROI 文件路径 |

### A.2 `configs/roi/profiles.yaml`

| profile | 适用 | ROI (x,y,w,h) | 校准状态 |
| --- | --- | --- | --- |
| `default_16x9` | 16:9 横屏 1080p/720p | 0.28, 0.16, 0.44, 0.17 | ✅ 真实 1080p 校准过 |
| `phone_20x9` | 20:9 全面屏 | 0.26, 0.10, 0.48, 0.17 | ❌ 未用真实样本校准 |
| `letterboxed_16x9` | 16:9 画面被上下加黑边放进更高画幅 | 0.28, 0.14, 0.44, 0.18 | ❌ 未校准 |

> 校准方法：`kingclip roi-preview <video> --at <播报秒数>` → 打开 `*_full.jpg` 看黄框是否完整包住播报文字。

### A.3 `configs/keywords.yaml`

六类事件（`first_blood` 一血 / `double_kill` 二连击破 / `triple_kill` 三连决胜 /
`quadra_kill` 四连超凡 / `penta_kill` 五连绝世 / `team_wipe` 团灭）
各自的精确词、模糊容错词与阈值。

---

## 附录 B　术语表

| 术语 | 含义 |
| --- | --- |
| **锚点（anchor）** | 判定"这里发生了高光"的时间点。三种：播报文字 / 个人击杀计数 / 团队比分 |
| **击杀计数** | 右上角小剑旁的数字，统计**我方**击杀，每次 +1 |
| **团队比分** | 顶部 `N vs M`，两侧都涨 |
| **前摇 / 后摇（pre / post）** | 击杀时刻**之前 / 之后**各保留多少秒 |
| **运动强度** | 相邻帧灰度差的 z-score 加权值，0~1，代表画面动作量 |
| **窗口（window）** | 一个候选高光的时间区间 |
| **收边（trim）** | 裁掉窗口两端动作量低的帧 |
| **节奏形状（pattern）** | 参考视频的镜头时长序列，当作模板循环使用 |
| **卡点 / 踩拍** | 切点是否落在节拍网格上 |
| **节拍网格** | 由 BPM 推出的等间隔时间点序列 |
| **预算（budget）** | 成片时长上限 = min(素材可用量, 参考音乐时长, 手动上限) |
| **段（slice）** | 成片里的一个镜头 |
| **跳切（stagger）** | 相邻镜头来自素材中相距很远的位置，避免拼成连续画面 |
| **复活界面** | 击杀后玩家死亡时弹出的灰色英雄列表 + 倒计时面板 |
| **合成样本** | 由代码生成、时间轴已知的测试视频（`testing/synth.py`） |
| **真值 / ground truth** | 人工标注的正确答案（不是引擎自己的输出） |
| **循环验证** | 用引擎输出反过来当标注 —— 会高估准确率，本项目已明确避免 |

---

## 附录 C　测试文件覆盖明细

### C.1 单元测试（21 个文件，秒级）

| 文件 | 数量 | 覆盖重点 |
| --- | --- | --- |
| `test_keywords.py` | 13 | 六类精确匹配、错字模糊命中、无关文本不误报、短词强制精确、全框拼接、全半角归一 |
| `test_dedupe.py` | 10 | 同类型合并、置信度取最优、超窗分离、级联抑制、起点回溯、tier 0 不被抑制、窗口边界、开关关闭 |
| `test_roi.py` | 10 | 归一化换算（720p/1440p）、越界裁剪、非法 ROI 拒绝、按名称/画幅选配置、无匹配回退 |
| `test_probe.py` | 5 | 元数据读取、文件不存在/空文件/非视频的异常路径 |
| `test_gate.py` | 4 | 空白 ROI 判无字、文字 ROI 判有字、量级差异、空数组安全 |
| `test_evaluate.py` | 19 | 标注读取（BOM/缺列/非数字/时序错误）、类型必须一致、容差边界、重复与误报分离、级联折叠、多视频分组、未知事件拦截、报告序列化 |
| `test_dataset.py` | 20 | 标注指向不存在的视频、未标注样本、时间越界/倒序/零长、同类型窗口重叠、覆盖度与规模门槛、骨架生成、多文件合并、坏文件隔离 |
| `test_clip.py` | 14 | 区间展开、首尾裁剪、按类型覆盖前后摇、重叠合并、合并来源记录、关闭合并、过短丢弃、总时长上限、空输入、非法时长 |
| `test_subtitle.py` | 23 | ASS 段落结构、时间格式（含超过 1 小时）、花括号/换行转义、字号与边距按比例换算、底衬与描边两种样式、非法区间与空文本 |
| `test_conform.py` | 19 | 规格校验、目标选择（众数/面积/帧率并列规则）、是否需要归一、滤镜串（含 setsar 与偶数尺寸） |
| `test_bgm.py` | 7 | 缺失文件、不支持格式、音量越界等前置校验 |
| `test_motion.py` | 23 | 运动曲线归一、窗口提取、锚点扩展、最短时长补足、总时长截断、重叠合并、**收边（裁平静两端/锚点保护/最短时长/开关/默认生效）** |
| `test_style.py` | 18 | 切点检测、镜头时长、BPM 与节拍网格、序列化往返（含节拍点）、**慢动作检测（纯函数/自适应阈值/短段过滤）** |
| `test_restyle.py` | 50 | 窗口展开、跳切与交错、节奏形状迁移（不重叠/留间隙/短窗整段保留/预算/最短镜头）、节拍外推与踩拍、卡点吸附、**吸附过头前移起点 / 尾部少量溢出 / 不重叠 / 慢动作倍率标记** |
| `test_select.py` | 38 | 质量分归一与排序规则、预算内择优、装不下就跳过、时间序输出、丢弃统计、**时长预算三约束取最小**、按预算补足到目标、**收边参数透传、击杀密度优先、前后段均衡取样** |
| `test_scoreboard.py` | 47 | 比分解析（含形近字母归一）、ROI 裁剪越界、差分状态机（单调/回退/跳变/团战铺开/流式生成器）、扫描统计与两条失败分支、事件转换与锚点合并去重、auto 判据、JSON 往返 |
| `test_score_eval.py` | 7 | 一对一贪心匹配、双防重复、误差均值/中位/P90/最大、未匹配计数、容差边界、空输入、JSON 序列化 |
| `test_screen_filter.py` | 9 | 复活界面判据（灰度+颜色数双阈值）、暗色游戏不误伤、合成纯色不误伤、阈值可配、空图安全 |
| `test_kill_counter.py` | 13 | 个人击杀计数解析、差分状态机（递增/回退/多杀铺开/误读过滤）、ROI 裁剪、读取率异常、Event 转换、JSON 往返 |

### C.2 集成测试（5 个文件，约 55 秒）

| 文件 | 数量 | 覆盖重点 |
| --- | --- | --- |
| `test_pipeline_synthetic.py` | 11 | 端到端事件数/类型/时间戳、级联合并、JSON schema、metrics、截图落盘、孤儿截图清理、1 FPS 降采样 |
| `test_clip_render.py` | 15 | 真实 FFmpeg 裁剪拼接、切点误差、音轨存在、编码/像素格式、总时长、切点内容校验、**字幕字形渲染校验**、字幕开关 |
| `test_restyle_render.py` | 17 | 参考视频切点/BPM 真值验证、copy 模式一一对应、素材优先、**收尾补齐不加切点**、**预算目标 5s 实测 5s**、真实渲染音轨与字幕开关 |
| `test_speed_copy.py` | 2 | **合成慢动作参考视频端到端**：检测起止/倍率对照真值、渲染后时长不变且画面确实放慢、speed=1 与源逐点对齐 |
| `test_web_api.py` | 11 | 健康检查、首页、未知任务 404、非法类型拒绝、**无 BGM 完整任务**、**参考视频抽轨+混音完整任务**、**未知锚点拒绝 / 负时长拒绝 / 默认锚点 / kills 模式左右定长端到端** |

### C.3 覆盖缺口（已知）

| 未覆盖 | 风险 |
| --- | --- |
| `kills` / `score` 在**真实素材**上的端到端 | ROI 写错时无人发现（当前只有 monkeypatch 的单元测试） |
| 移动端 / 窄视口渲染 | **D-05 移动端溢出就是这么漏的** |
| 越权访问 | D-02 |
| 任务取消、超时、大文件边界（接近 2GB） | 生产事故 |
| 长时间运行的内存/磁盘增长 | D-06 / D-18 |
| CI 未覆盖 Windows 与 Python 3.13 | D-22 |

## 第 10 章　运行与部署指南

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> **本指南的每条命令都在交接前实测通过**（见文末「验证记录」）

---

## 1. 环境要求

| 项 | 要求 | 开发机实测 |
| --- | --- | --- |
| 操作系统 | Windows 10/11 / Linux / macOS | Windows 11（用户目录含中文 `Admin（无密码）`） |
| Python | **≥ 3.11** | 3.13.14（CI 测 3.11 / 3.12） |
| FFmpeg | **≥ 6.0，必须含 ffprobe** | 6.1.1-essentials（gyan.dev，**GPL-3.0 构建**） |
| GPU | **不需要**，纯 CPU | 无独显 |
| 内存 | ≥ 2GB 可用 | 峰值 183MB（10 分钟素材） |
| 磁盘 | 视频体积的 2~3 倍（上传 + 片段 + 成片） | — |
| 中文字体 | 合成样本与字幕需要（Windows 用微软雅黑；Linux 需 `fonts-noto-cjk`） | 已装 |

> ⚠️ **FFmpeg 是 GPL 构建**。服务端自用不触发分发义务；**若将来做桌面客户端分发，必须换 LGPL 构建**
> （H.264 编码本身也会受 libx264 的 GPL 约束）。详见 `docs/LICENSES.md`。

---

## 2. 安装

### 2.1 Windows（推荐脚本）

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

脚本会依次：检查 FFmpeg → 建 venv → 配阿里云镜像 → 逐个装依赖（**不整体重装**，失败会提示重试单个）→ 跑单测。

> 国内网络建议保留脚本里的阿里云镜像配置；大包下载慢是正常的。

### 2.2 手动安装

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows

pip install -e ".[dev,web]"     # 国内建议加 -i https://mirrors.aliyun.com/pypi/simple/

python -m kingclip --version    # 应输出 kingclip 0.1.0
python -m pytest -m "not slow" -q
```

> **必须先装 FFmpeg 并加入 PATH**，否则所有视频相关命令都会报 `ensure_ffmpeg` 失败。

---

## 3. 启动

### 3.1 图形界面（普通用户入口）

```bash
python -m kingclip web                  # 默认 8000 端口，自动开浏览器
python -m kingclip web --port 8010      # 端口被占用时
```

Windows 下也可**双击 `启动.bat`**（纯 ASCII 编写，规避中文 .bat 编码问题）。

**手机访问**（同一 WiFi）：

```bash
python -m kingclip web --host 0.0.0.0
```

启动后终端会打印形如 `手机访问：http://192.168.x.x:8000（需同一 WiFi）`。

> ⚠️ **常见坑（2026-11-30 实测）**：Windows 防火墙默认拦截**公用网络**的入站连接。
> 若手机打不开：把 WLAN 的「网络配置文件类型」从**公用网络**改为**专用网络**，
> 或用管理员 PowerShell 执行：
> ```powershell
> netsh advfirewall firewall add rule name="KingClip Web (8000)" dir=in action=allow protocol=TCP localport=8000 profile=any
> ```
> 当前 `kingclip web` **只监听 127.0.0.1 时手机必然连不上**，必须加 `--host 0.0.0.0`。

### 3.2 命令行

```bash
python -m kingclip analyze data/sample.mp4

python -m kingclip kills data/spectator.mp4 --save out/kills/s.kills.json

python -m kingclip score data/match.mp4 --save out/score/s.score.json

python -m kingclip style data/ref.mp4
python -m kingclip restyle data/my_match.mp4 --style out/style/ref.style.json

python -m kingclip restyle data/my_match.mp4 --style out/style/ref.style.json \
  --anchors kills --kill-pre 3 --kill-post 2
```

完整子命令列表：`python -m kingclip --help`

---

## 4. 测试

```bash
python -m pytest -q                     # 全部 405 项（约 70s）
python -m pytest -m "not slow" -q       # 跳过需要真实 OCR/FFmpeg 的（约 15s）
ruff check src tests                    # Lint
```

| 套件 | 数量 | 耗时 | 说明 |
| --- | --- | --- | --- |
| `tests/unit/` | 21 个文件 | 秒级 | 纯逻辑，不读视频 |
| `tests/integration/` | 5 个文件 | ~55s | 真实 FFmpeg/OCR，标记 `slow` |

**CI**：`.github/workflows/ci.yml` —— Ubuntu + Python 3.11/3.12，装 `ffmpeg` 与 `fonts-noto-cjk`，
跑 lint → `pytest -m "not slow"` → `pytest -m "slow"`。

> ⚠️ **CI 的 slow 集成测试带 `continue-on-error: true`**，失败不会阻塞合并。
> 这意味着真实渲染链路在 CI 里是"尽力而为"。**建议接手后去掉这个标记**，否则 CI 形同虚设。

---

## 5. 配置

全部通过 `configs/` 的 YAML 管理，**不要改代码适配机型**。

| 文件 | 关键项 |
| --- | --- |
| `configs/default.yaml` | `fps`(抽帧率 2.0)、`ocr.limit_side_len`(320，**性能关键**)、`gate.enabled`(默认关)、`dedupe.*`、`clip.*`、`subtitle.*` |
| `configs/keywords.yaml` | 六类关键词表与模糊匹配阈值 |
| `configs/roi/profiles.yaml` | 三套 ROI profile（16:9 / 20:9 / letterboxed） |

**换机型必做**：用 `kingclip roi-preview <video> --at <播报秒数>` 导出预览图，
目视确认黄框完整包住播报文字，然后改 `configs/roi/profiles.yaml`。

> **`kills` 锚点的 ROI 是个例外**：它硬编码在 `src/kingclip/kill_counter.py` 的
> `DEFAULT_KILL_RECT`（按 1920×1080 标定），**没有进配置文件**。换画幅必须改代码或用 `--rect`。

---

## 6. 数据与产物目录

| 路径 | 内容 | 清理 |
| --- | --- | --- |
| `out/` | CLI 产物（events.json、成片、样式 JSON） | 可随时删 |
| `web_runs/uploads/` | Web 上传的原始视频 | **不会自动清理**（生产环境需加 TTL） |
| `web_runs/jobs/<id>/` | Web 任务的片段与成片 | 同上 |
| `data/` | 样本与标注 | 手工管理 |
| `_scratch/` | 临时实验 | 可随时删 |

全部被 `.gitignore` 排除。

---

## 7. 部署现状

| 项 | 状态 |
| --- | --- |
| Docker / docker-compose | ❌ 无 |
| Nginx / 反向代理配置 | ❌ 无 |
| systemd / Windows 服务 | ❌ 无 |
| CI/CD 部署流水线 | ❌ 只有测试 CI，无部署 |
| 云厂商 SDK（OSS/S3） | ❌ 无 |
| 域名 / HTTPS 证书 | ❌ 无 |

**当前只能当作"本机/内网工具"运行。** 要做公网 SaaS，最少需要：
容器化 + 反向代理 + HTTPS + 鉴权 + 数据库 + 对象存储（详见《下一阶段开发建议》）。

---

## 8. 验证记录（交接前实测，2026-11-30）

| # | 验证项 | 结果 |
| --- | --- | --- |
| 1 | `python -m kingclip --version` | `kingclip 0.1.0` |
| 2 | 13 个子命令全部可解析 | ✅ |
| 3 | `pytest -m "not slow" -q` | 通过 |
| 4 | `pytest -q`（全量） | **405 passed**，ruff 零告警 |
| 5 | `scripts/make_sample.py` 生成合成样本 | ✅ 带 `.truth.json` 真值 |
| 6 | `kingclip analyze` 端到端 | 4/4 事件命中（含错字「二连击玻」容错），单帧 OCR 25.8ms，峰值 162.4MB |
| 7 | `kingclip web` 启动 + 首页 | ✅ HTTP 200 |
| 8 | Web 上传 951MB 真实素材 → kills 锚点 → 出片 | ✅ 8 段 / 25.6MB / 约 1 分钟 |
| 9 | Web 错误路径（无 HUD 的视频 + kills 锚点） | ✅ 任务 failed，错误信息具体可读 |
| 10 | 局域网访问 `http://192.168.10.2:8021` | ✅ HTTP 200（需 WLAN 改为专用网络） |

---

## 9. 已知的环境相关限制

1. **Windows 中文路径**：`cv2.imwrite` 在非 ASCII 路径下静默失败，项目已封装 `imwrite_unicode` 规避；
   但**第三方工具仍可能出问题**，建议把项目放在纯 ASCII 路径下。
2. **大文件下载**：国内网络下 >10MB 的下载容易断流。依赖安装建议用镜像 + 逐包安装。
3. **PowerShell 安全策略**：会拦截 `Add-Type`、`New-Object -ComObject`；需要调系统能力时走 Python 库。
4. **内存**：无 GPU，OCR 串行；12 分钟素材全片扫描约 1 分 40 秒（2fps）。


---

## 第 11 章　GitHub 交接说明

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`

---

## 1. 仓库信息

| 项 | 值 |
| --- | --- |
| 仓库地址 | `https://github.com/CodeWithGuitar/kingclip-` |
| 远端名 | `origin` |
| 当前分支 | `main`（**唯一分支，无开发分支**） |
| 可见性 | **Public（公开）** |
| 提交总数 | 26 |
| 工作区状态 | **clean**（`git status` 无任何未提交修改） |
| 与远端同步 | ✅ `main...origin/main` 无差异 |
| 默认分支保护 | ❌ 未设置 |

> ⚠️ **仓库名带尾部连字符 `kingclip-`**（GitHub 曾因重名不允许 `kingclip`，故加后缀）。
> 若后续要改名，注意 remote URL 需同步更新。

---

## 2. 提交历史（全部 26 个，按时间倒序）

```
16c6d1d 2026-11-29  feat(web): 三种锚点可选 + 每段击杀左右定长截取，真实素材网页端跑通
d98c9d9 2026-11-29  docs(kills): 交叉验证剑计数语义=我方击杀，封顶 8 非漏读
45a5649 2026-11-29  feat(kills): 个人击杀计数锚点（小剑旁数字+1），左右定长出片
b8f4e8b 2026-11-29  feat(select): 击杀数绝对优先（0.55+密度0.20），取消时间桶保底
3603f99 2026-11-29  feat(select): 击杀密度优先+时间桶均衡，过滤复活界面（前段入选 0→2）
fef9d12 2026-11-29  feat(score-eval): 独立路径交叉验证比分锚点，匹配 90.3% 且目视发现 3 次误报
8544400 2026-11-29  feat(speed): 慢动作检测与复制，合成样本验证通过（成片时长不变）
05dd0c9 2026-11-29  fix(restyle): 吸附过头时前移起点或少量溢出尾部，踩拍 79%→95%
e199dbe 2026-11-29  feat(motion): 窗口内部收边，裁掉平静尾巴但保住击杀锚点
15ce171 2026-11-29  feat(scoreboard): 观战回放比分锚点接入 restyle + 真实 12 分钟素材跑通
70b819d 2026-11-29  feat(budget): 成片时长 = min(素材可用量, 参考音乐, 手动上限)
67446ee 2026-11-29  feat(select): 素材优先重组，成片长度由素材决定、参考只定节奏
daa3320 2026-11-29  feat(motion): 用运动强度重做选段 + 去掉画面上烧字幕
2d741f8 2026-11-29  feat(restyle): 参考原声作为 BGM + 切点吸附到节拍
4fe3c1b 2026-11-29  fix(restyle): 交错排列素材段，让跳切真的可见
aadcf0e 2026-11-29  feat(style): 参考视频拆节奏 + 按参考节奏重组素材（最小闭环）
a1bdf73 2026-11-29  feat(web): 支持 --host 0.0.0.0，手机可通过局域网访问
5b65859 2026-11-29  feat: 一条命令启动产品 + 启动.bat + README 快速上手
0716cba 2026-11-29  feat(conform): 多规格归一，支持混合分辨率与画幅混剪
3bfb0e3 2026-11-29  feat(web): 本地 Web Demo，打通上传→剪辑→BGM→预览→导出
（更早 7 个提交为 P0 骨架 / V0.1 引擎 / 评估工具 / 数据集审计）
```

**提交信息风格**：`type(scope): 中文描述`，type ∈ {feat, fix, docs, chore}。
所有提交都是**单主题、可独立回滚**的粒度。**没有** `Merge branch` 类噪音提交。

---

## 3. 当前未提交修改

**无。** 工作区完全干净。

本次交接新增了**两个未提交的辅助项**（不影响任何功能，不打算入库）：

| 路径 | 说明 |
| --- | --- |
| `handoff/` | 本交接资料包（文档 + 截图 + ZIP），已加入 `.gitignore` |
| `.gitignore` | 新增一行 `handoff/`（**唯一的非文档改动**） |

---

## 4. 仓库内容策略

`.gitignore` 明确排除：

| 类别 | 排除内容 |
| --- | --- |
| 素材与产物 | `00_资料包/`、`data/`、`out/`、`web_runs/`、`_scratch/`、所有 `*.mp4/*.mov/*.mkv/*.ts` |
| 密钥 | `.env`、`.env.*`（但保留 `.env.example`） |
| Python | `.venv/`、`__pycache__/`、`*.egg-info/`、各类缓存 |
| 模型权重 | `*.onnx`、`*.pdmodel`、`*.pdiparams` |
| 前端 | `node_modules/`、`frontend/dist/`（目前无前端工程） |
| 编辑器 | `.vscode/`、`.idea/`、`Thumbs.db` |
| AI 工作区 | `.workbuddy/` |

**没有真实密钥、用户隐私数据进入过仓库。** 历史提交中未发现密钥泄露。

---

## 5. 协作建议（给接手方）

### 5.1 分支策略（当前是单分支，建议改进）

```
main            ← 只接受可运行的提交，受保护
├─ develop      ← 集成分支
└─ feature/xxx  ← 每个功能一个分支，PR 合入 develop
```

GitHub 仓库设置里开启：
- `main` 禁止直接推送，要求 PR
- PR 必须通过 CI（**并去掉 slow 测试的 `continue-on-error`**）
- 开启线性历史

### 5.2 提交规范

沿用现有格式：`type(scope): 中文描述`。每个提交只做一件事。
**提交正文应写「改了什么 / 为什么 / 怎么验证」**，本项目历史提交已经做到了这一点，值得保持。

### 5.3 PR 检查清单

- [ ] `ruff check src tests` 零告警
- [ ] `pytest -q` 全绿（含 slow）
- [ ] 改了引擎 → 补对应单测
- [ ] 改了 UI → 无头浏览器截图核对（桌面 + 移动）
- [ ] 新增依赖 → 先在 `docs/LICENSES.md` 登记许可证再合并
- [ ] 改了锚点/ROI → 在真实素材上复测并更新 `docs/TEST_REPORT.md`
- [ ] 涉及用户数据 → 检查 `docs/SECURITY.md` 的对应条目

### 5.4 Copilot 的分工建议

Copilot 适合做**边界清晰、可验证、不需要产品判断**的工作：

| 适合 Copilot | 不适合 Copilot |
| --- | --- |
| 补单元测试（尤其是边界与异常分支） | 判断"这段剪得好不好" |
| 写数据库 CRUD + 迁移脚本（给定 schema） | 设计数据模型与业务规则 |
| 实现 API 的参数校验与错误响应 | 决定 API 的业务语义 |
| 补类型标注、写 docstring | 重构核心算法 |
| 把硬编码参数挪进配置 | 判断阈值取值 |
| 写前端表单校验、loading/错误态 | 设计交互流程与信息架构 |
| 修 lint / 依赖升级 | 引入新依赖（需许可证审查） |
| 补集成测试 | 判定准确率是否达标 |

### 5.5 提交前的密钥扫描

本项目每次提交前都应执行（本次交接已验证无泄露）：

```bash
grep -rniE "ghp_|github_pat_|api[_-]?key|secret|password|passwd|token|bearer" \
  src web configs scripts docs .env.example
```

---

## 6. 已知需要立刻补的仓库级事项

| # | 事项 | 优先级 |
| --- | --- | --- |
| 1 | **添加 LICENSE 文件**（仓库公开但无许可证 = 默认保留所有权利，别人不能用也不能商用） | 🔴 高 |
| 2 | `pyproject.toml` 补 `license` / `authors` / `classifiers` | 🔴 高 |
| 3 | 去掉 CI slow 测试的 `continue-on-error: true` | 🟠 中 |
| 4 | 开启 main 分支保护 | 🟠 中 |
| 5 | 增加 `develop` 分支与 PR 模板 | 🟢 低 |
| 6 | CI 增加 Windows 矩阵（当前只测 Ubuntu，本机是 Windows） | 🟠 中 |
| 7 | CI 增加 Python 3.13（开发机版本，当前只测 3.11/3.12） | 🟢 低 |


---

## 第 12 章　问题复现指南

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> 目的：让接手方**不用问人也能重现每一个已发现问题**。

---

## 0. 复现前提

```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

python -m pytest -q          # 期望 405 passed
ruff check src tests         # 期望 All checks passed
```

**需要额外素材的复现项**标注了 `[需真实素材]`。
真实素材**不随包分发**（版权原因），获取方式见第 3 节。

---

## 1. 用合成素材复现（无需下载任何东西）

```bash
python scripts/make_sample.py --out data/generated/synthetic_40s.mp4 --duration 40
```

合成素材的播报时间轴（真值）：`6-9s 二连击破 / 9.5-12s 三连决胜 / 20-23s 团灭 / 30-32.5s 一血 / 34-36.5s 二连击玻`（最后一个故意错一字）。

---

## 2. 逐条复现

### R-01（UI-01 / D-05）移动端横向溢出 🔴

```bash
python -m kingclip web --port 8021
"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --headless --disable-gpu \
  --no-sandbox --hide-scrollbars --window-size=390,1400 \
  --screenshot=_scratch/repro_mobile.png "http://127.0.0.1:8021/"
```

**预期看到**：顶栏「Demo · 本地运行」徽章被裁成「D」；
「不同视角要选不同的方式，选错会读不到」被裁成「…选错会读不」；
三个选项的说明文字末尾被裁。
**对照**：`handoff/screenshots/02-mobile-home.png`

### R-02（D-09）`score` 锚点误报（168s 处比分未变却记 3 次击杀）🟠

```bash
python -m kingclip score <长素材.mp4> --fps 2.0 \
  --rect 0.648,0.112,0.084,0.058 --save out/score/repro.json
```

**预期**：输出里出现 `168.17s, 168.33s, 168.5s` 三个相邻击杀时刻。
**验证是误报**：
```bash
python -c "
from kingclip.video.probe import probe
from kingclip.video.sampler import iter_frames
from kingclip.scoreboard import ScoreRect, DEFAULT_SCORE_RECT
from kingclip.imaging.roi import imwrite_unicode
import cv2, numpy as np
p='<长素材.mp4>'; m=probe(p); r=ScoreRect(*DEFAULT_SCORE_RECT); imgs=[]
for t in (168.0,168.5,169.0):
    f=next(iter_frames(m,fps=1.0,start=t,max_frames=1))
    big=cv2.resize(r.crop(f.image),None,fx=5,fy=5,interpolation=cv2.INTER_CUBIC)
    cv2.putText(big,f'{t}s',(6,28),cv2.FONT_HERSHEY_SIMPLEX,0.9,(0,255,0),2); imgs.append(big)
imwrite_unicode('_scratch/repro_168.png', np.hstack(imgs))
"
```
**预期看到**：三帧比分**都是 3vs0**，从未变化 → 证明是误报。

### R-03（D-10）复活界面短暂灰屏漏过 🟠

用 R-02 同样的成片（`restyle --anchors score`），抽 35s 附近的帧：
```bash
python -c "
from kingclip.video.probe import probe
from kingclip.video.sampler import iter_frames
from kingclip.screen_filter import screen_features
m=probe('out/restyle/restyled_bgm.mp4')
for t in (34,35,36):
    f=next(iter_frames(m,fps=1.0,start=float(t),max_frames=1))
    print(t, screen_features(f.image))   # gray<52 且 colors 在 300~2100 → 判定为灰屏
"
```
**预期看到**：35s 的 `gray≈37, colors≈1642`（典型复活界面特征）。

### R-04（D-02）无鉴权：任何人可下载他人成片 🔴

```bash
python -m kingclip web --port 8021
curl -X POST http://127.0.0.1:8021/api/jobs -F "videos=@some.mp4"   # → {"id":"xxxx"}
curl -o stolen.mp4 http://127.0.0.1:8021/api/jobs/<上面拿到的id>/download
```
**预期**：`stolen.mp4` 成功下载。代码依据：`web/app.py:130` 的 `get_video()` 只凭 `job_id` 判断。

### R-05（D-03 / D-04）任务状态在内存、重启即丢；`.env` 是死配置 🔴

```bash
python -m kingclip web --port 8021
curl -i http://127.0.0.1:8021/api/jobs/<id>
```
**预期**：`404 任务不存在`，但文件还在 `web_runs/jobs/<id>/` 里。

`.env` 死配置验证：
```bash
grep -rn "os.environ\|getenv\|env_file\|pydantic_settings" src web
```
**预期**：零结果 —— `.env.example` 里的 20+ 变量从未被读取。

### R-06（D-06）上传视频永不删除 🟠

```bash
python -m kingclip web --port 8021
ls -la web_runs/uploads/
ls -la web_runs/uploads/     # 仍在
```
**预期**：文件一直存在，无任何清理机制（`VIDEO_TTL_HOURS` 是死配置）。

### R-07（D-07）无并发限制，单 worker 串行 🟠

```bash
python -m kingclip web --port 8021
```
**预期**：`ThreadPoolExecutor(max_workers=1)`，第二个任务排队等待第一个完成。

### R-08（D-08）`kills` ROI 硬编码，换分辨率即失效 🟠

```bash
python -m kingclip kills <720p视频.mp4> --fps 2.0
```
**预期**：读取率 0%，报错「击杀计数读取率只有 0%…」。
**原因**：`src/kingclip/kill_counter.py` 的 `DEFAULT_KILL_RECT` 分子分母写死 1920/1080。

### R-09（D-13 / D-14）任务不可取消；错误信息含绝对路径 🟡

```bash
python -m kingclip web --port 8021
```
**预期**：错误信息形如
`击杀计数读取率只有 0%（0/80），可能不是该 HUD 布局，或计数被面板遮挡。用 --rect 手动指定。`
若异常来自底层，会包含 `C:\Users\...` 绝对路径（`web/jobs.py:176` 直接 `str(exc)` 外抛）。

### R-10（D-12）CI 的真实渲染测试失败不阻塞 🟡

打开 `.github/workflows/ci.yml`，最后一步：
```yaml
- name: Integration tests (real OCR)
  run: pytest -m "slow" -q
  continue-on-error: true      # ← 失败不阻塞合并
```

### R-11（D-01）无 LICENSE 🟠

```bash
ls LICENSE* ; grep -n "license\|authors" pyproject.toml
```
**预期**：均无。而仓库是 Public —— 无许可证 = 保留所有权利。

### R-12（D-16）硬编码参数散落 🟡

```bash
grep -n "MAX_TOTAL_DURATION\|MAX_FILE_MB" web/*.py           # 应进配置/环境变量
grep -n "DEFAULT_KILL_RECT" src/kingclip/kill_counter.py     # 应进 configs/roi/
grep -n "KILL_WEIGHT\|BALANCE_BUCKETS" src/kingclip/select.py # 应进配置
```

---

## 3. 真实素材获取方式（`[需真实素材]` 的项）

**注意：真实素材不随交接包分发**（版权归腾讯游戏及原主播所有）。
来源记录见项目内 `data/samples/SOURCES.txt`（含页面与直链）。

| 文件 | 规格 | 关键帧 |
| --- | --- | --- |
| `hy_lvbu_double.mp4` | 1920×1080 60fps 18.9s | 12.0-13.6s 二连击破 |
| `hy_jinchan_triple.mp4` | 1920×1080 60fps 27.1s | 13.0-14.5s 二连击破；20.5-22.0s 三连决胜 |
| `hy_yuange_double.mp4` | 1920×1080 60fps 18.9s | 7.75-9.25s / 12.5-14.25s 二连击破；15.0-16.5s 团灭 |
| `hy_1111863220_yixue.mp4` | 1920×1080 60fps 16.3s | 未检出稳定播报，未纳入标注 |

**另有一段 12 分钟观战录像**（用户私有，`Videos/Captures/` 下），是本项目验证
`kills` / `score` 锚点与参考风格重组的主要素材。**它不在仓库中**，
接手方需向用户索取，或用公开观战录像替代（届时需重新标定 ROI）。

标注文件：`data/annotations/real_clips.csv`（6 个事件），
格式见 `docs/templates/annotations.example.csv`。

---

## 4. 建议的回归验证脚本

接手后每完成一次改动，按此顺序验证：

```bash
ruff check src tests

python -m pytest -m "not slow" -q

python -m pytest -m "slow" -q

python scripts/make_sample.py --out data/generated/synthetic_40s.mp4 --duration 40
python -m kingclip analyze data/generated/synthetic_40s.mp4

python -m kingclip kills <观战录像> --save out/kills/x.json
python -m kingclip restyle <观战录像> --style out/style/ref.style.json \
  --anchors kills --kill-pre 3 --kill-post 2

python -m kingclip web --port 8021
```


---

## 第 13 章　开发决策史与教训

> 这一章记录**为什么代码现在是这样的**。接手方如果不知道这些背景，很容易"优化"掉
> 那些看起来奇怪但都是踩坑换来的设计。

---

### 13.1 锚点相关的三次认知修正

| # | 曾经以为 | 实际是 | 代价 |
| --- | --- | --- | --- |
| 1 | 「击杀数」= 顶部 `N vs M` 团队比分 | 用户指的是右上角**小剑旁的个人击杀计数** | 在错误锚点上做了多轮评分权重优化，全部作废 |
| 2 | 团队比分变化 = 每次击杀 | 团队比分两侧都涨；剑计数只涨我方 | 真实素材：我方 8 次 / 全场 31 次 |
| 3 | 剑计数封顶 8 = 漏读 | **正确行为**（我方只杀了 8 个） | 通过交叉验证（31 次比分变化中 7 次与剑计数同步）才确认 |

**教训**：术语有歧义时，**必须先抽帧核对**，不要靠推理补全。

---

### 13.2 曾经做错、后来改掉的设计

| # | 错误设计 | 症状 | 修正 |
| --- | --- | --- | --- |
| 1 | OCR 用默认 `limit_side_len=736` | 单帧 657ms，10 分钟视频要 13 分钟 | 改 320 → 50ms（快 13 倍） |
| 2 | `getattr(out,"boxes",None) or []` | numpy 数组触发真值歧义，27 帧全崩 | 改显式 `is None` 判断 |
| 3 | `analyze()` 的 `matcher` 默认 `None` 时不加载关键词表 | **跑完 0 个事件且无任何报错**（最危险的静默失败） | 默认 `load_keywords(cfg)` |
| 4 | 开启 ROI 文字门控 | 真实游戏 ROI 背景是"活的画面"，对比度门控放行全部帧；阈值又必须按样本校准 | **默认关闭**，全帧 OCR |
| 5 | `cv2.imwrite` 直接写文件 | 中文路径下**静默失败**（只返回 False 不抛异常），截图 0 张 | 封装 `imwrite_unicode`（imencode + write_bytes） |
| 6 | 内存读数用 `ctypes` 不声明 argtypes | 64 位句柄被截成 32 位，恒返回 -1 | 显式声明 `argtypes`/`restype` |
| 7 | 先吸节拍模板再切片 | 槽位一夹，吸附结果全打乱，**踩拍 0%** | 改为切片时按输出时间轴累计边界吸附 |
| 8 | 照搬 pattern 的绝对时长 | 素材只用上 64%，成片明显偏短 | 按窗口缩放 pattern（形状不变、填满窗口） |
| 9 | 为凑时长硬塞一段 | 多出的切点不在拍上，踩拍 88% → **62%** | `extend_tail` 延长收尾镜头，不新增切点 |
| 10 | 时间桶保底（每桶选 1 个） | 与"击杀数绝对优先"冲突，7 个 1 杀窗口占满预算 | 用户明确优先级后**取消保底** |
| 11 | 密度用 min-max 归一化 | 两个候选时把低密度压到 0，密度项反客为主 | 改按最大值缩放 |
| 12 | 比分/计数的绝对阈值 0.5 | 合成素材正常段帧差仅 0.18，整段被判成慢动作 | 改自适应阈值（中位数 × 10%） |
| 13 | `score` 锚点单帧误读即记击杀 | 168s 处比分恒 3vs0 却记了 3 次击杀 | **未修**（已记为缺陷 D-09，建议"连续两帧确认"） |

---

### 13.3 三个"失败但有价值"的尝试

#### ROI 自动校准 —— 失败，模块已删除

目标：让程序自己从视频里找出播报区，不靠人工估坐标。
**五次判据全部不成立**：

| 判据 | 为什么失败 |
| --- | --- |
| 固定像素位置 | 换分辨率就失效 |
| 边缘密度 | 水印/击杀信息条/飘字三层干扰 |
| 颜色分布 | 游戏画面色彩极杂 |
| 频次统计 | 定格与飘字同样高频 |
| 模板匹配 | 需要先积累真实样本建立模板 |

**根因**：这些素材叠加了三层非游戏 UI —— 主播水印（后期叠加、位置固定、面积最大）、
击杀信息条（与播报同区域）、伤害飘字（小而多、随机位置）。任何单一或组合的几何/频次特征
都会被其中一层破坏。

**结论**：不做自动校准，改为人工 `roi-preview --at <秒数>` + 写入配置。
**正确方向**（留给未来）：① 前端让用户画一次框；② 用真实样本建立固定装饰边框模板。

#### 纯运动强度选段 —— 失败，改成混合策略

实测「运动曲线 + 阈值选段」在 6 个已知击杀点上只覆盖 **3 个**。
原因：游戏里角色一直在跑、镜头一直在动，"走路"和"打斗"的帧差量级接近。

**修正**：**锚点定位置（播报/比分），运动强度定宽度**。

#### 快切（copy 模式）—— 失败并被"废弃保留"

第一版从素材**连续取片段**，拼出来的成片切点处帧差只有 5.07/3.15/2.20，
**比正常画面运动（中位 6.57）还低** —— 因为相邻片段在原素材里本来就相邻，
接起来是一条无缝画面，观众根本感受不到"切"。

**修正一**：改为跳切。**修正二**：只把长段对半拆开还不够 ——
拆出的两半首尾相连，按顺序取依然是连续画面，**必须交错排列**（stride = 段数/2）。

---

### 13.4 有意保留的"看起来像缺陷"的设计

| 设计 | 为什么看起来像缺陷 | 实际原因 |
| --- | --- | --- |
| 字幕默认关闭 | 像"功能没做完" | 用户明确反馈：观众看的是操作，不是标签 |
| 不内置 BGM | 像"缺功能" | 版权风险，改为用户上传或从参考视频抽轨 |
| 纯 CPU 无 GPU | 性能受限 | 目标用户是二手笔记本玩家 |
| `gate.enabled=false` | 门控没启用 | 真实素材上门控无效，启用只会漏检 |
| `clip.default_pre=12` 但 restyle 走别的路径 | 配置不生效 | restyle 用运动强度定宽，不走 `plan_clips` |
| `kill_count` 恒为 8 | 像漏读 | 剑计数只统计我方，交叉验证已确认 |

---

### 13.5 项目方法论沉淀

1. **实测优先于推理**：每个"看起来对"的实现都要用真实素材抽帧核对。
2. **区分"已验证"与"待验证"**：文档里所有数字都标明来源与样本量。
3. **失败要记录并删干净**：ROI 自动校准模块被完全删除，不留半成品代码。
4. **测试要能自证**：合成样本与 ROI 配置同步演进是已知局限，写进了文档。
5. **静默失败最危险**：曾出现"跑完 0 事件且无报错"，此后所有"可能返回空"的地方
   都要么有默认值，要么明确报错。

## 第 14 章　下一阶段开发建议

> 生成日期 2026-11-30 · 对应提交 `16c6d1d`
> 分类口径：**保留** = 已是资产，重做会倒退；**重做** = 架构假设与商业化目标冲突；**优化** = 方向对但不够。

---

## 一、一句话结论

> **引擎层（识别 → 选段 → 剪辑 → 卡点）已经是可以直接商业化的资产，不要推倒重来；
> 需要重做的是整个「产品层」（Web 任务编排、鉴权、持久化、计费），它目前假设的是"本机单用户"。**

这不是客套话 —— 引擎层有 **405 项测试**、有**真实素材**验证、有**可复现的实测数据**，
产品层则**一行数据库代码都没有**。两者的成熟度差距巨大。

---

## 二、必须保留（不要重做）

### 2.1 `src/kingclip/` 引擎层 —— **核心资产**

| 保留原因 | 证据 |
| --- | --- |
| 纯函数、无 Web 依赖、零外部 IO | 可独立单测，405 项测试覆盖 |
| 已在真实素材上验证 | 12 分钟观战素材：读取率 99.9%、8/8 锚点帧为战斗画面、踩拍 95% |
| 差异化能力已成型 | 参考风格重组（切点/BPM/节奏形状/卡点/收边/慢动作）是竞品没有的 |
| 性能达标 | 1080p 4~12× 实时，峰值 183MB，纯 CPU |

**具体保留清单**：
`kill_counter.py`、`scoreboard.py`、`detect/`、`ocr/`、`video/`、`imaging/`、`motion.py`、
`select.py`、`screen_filter.py`、`clip.py`、`conform.py`、`subtitle.py`、`audio.py`、
`style.py`、`restyle.py`、`score_eval.py`、`evaluate.py`、`dataset.py`、`config.py`、
`metrics.py`、`report.py`、`testing/synth.py`

**唯一例外**：`restyle.py` 与 `select.py` 职责有重叠（都在做"选哪些片段"），
建议**合并为一个模块**而不是重写。

### 2.2 文档体系 —— **质量高于一般开源项目**

| 文档 | 价值 |
| --- | --- |
| `docs/TEST_REPORT.md` | 记录了 **23 个真实缺陷**及其修复，含实测数据。**这是最珍贵的资产**，改代码前先读它 |
| `docs/SECURITY.md` | V0.4 上线清单已经写清楚，接手方照着做即可 |
| `docs/LICENSES.md` | 含 FFmpeg GPL 风险这类容易踩的坑 |
| `docs/EVALUATION.md` | 评估口径定义严谨，避免自欺 |
| `configs/` 体系 | "改配置不改代码"的约定要保持 |

### 2.3 合成样本生成器

`kingclip.testing.synth` + `build_speed_reference`。
**注意其局限**：合成样本与 ROI 配置是同步演进的，**无法发现 ROI 定位错误**，只能验证逻辑自洽。

### 2.4 评估与审计工具

`evaluate.py`（P/R/F1）+ `dataset.py`（数据质量审计）。
**P1.5b 可信基线一旦建成，这是验收核心**，工具已经就位，缺的只是数据。

---

## 三、必须重做

### 3.1 `web/jobs.py` 的任务编排层 —— **重做**

**为什么必须重做**：当前实现的每一条设计都基于"本机单用户"：

| 现状 | 商业化要求 | 改造性质 |
| --- | --- | --- |
| `JobManager._jobs` 进程内字典 | DB 持久化 + 多进程共享 | **重写** |
| `ThreadPoolExecutor(max_workers=1)` | 独立 Worker + DB 队列 | **重写** |
| `Job` 数据类直接序列化给前端 | ORM 模型 + DTO 分离 | **重写** |
| 无幂等 | 重复提交返回同一任务 | **新增** |
| 无取消/超时 | 支持中止与超时回收 | **新增** |
| 无归属校验 | 所有查询带 `user_id` | **新增** |

**建议做法**：不要在现有 `jobs.py` 上打补丁。新建 `web/services/` 分层：

```
web/
├─ api/          路由（薄，只做参数校验与序列化）
├─ services/     业务逻辑（事务边界在这）
├─ repositories/ 数据访问（唯一写 SQL 的地方）
├─ models/       ORM 模型
└─ workers/      任务执行（消费 DB 队列）
```

### 3.2 鉴权与用户体系 —— **全新建设**

当前**零代码**。需要：注册/登录（邮箱 + 密码或验证码）、密码哈希、token 签发与校验、
会话管理、越权防护。`docs/SECURITY.md` 2.5 已经把规则写清楚，照做即可。

### 3.3 配置与 `.env` 的接入 —— **重做**

`.env.example` 有 20+ 个变量从未被读取，`pydantic-settings` 装了不用。
**要么接上、要么删掉**，不能让接手方误以为已接入。

### 3.4 LICENSE —— **补齐**

见《半成品缺陷审查》D-01。

---

## 四、应该优化（在现有基础上改）

### 4.1 前端（工作量约 8.5 天，见 UI 清单）

优先级：**移动端响应式 → 错误重试 → 按钮禁用态与锚点引导 → 上传进度与骨架屏 → 产品说服力区块**。

**判断**：当前前端是"能演示"的水准，离产品原则第 3、4 条（专业 SaaS 质感、真正可用）有距离。
但**不要重写框架** —— 无构建链是优势（部署只需一个 Python 进程）。
若确实需要组件化，引入轻量方案（如 Alpine.js / htmx），**不要引入完整 React 工程**。

### 4.2 锚点准确率（产品的命脉）

| 问题 | 建议 |
| --- | --- |
| `kills` ROI 硬编码 | 移入 `configs/roi/profiles.yaml`；或做比例自适应定位 |
| `score` 在 168s 误报 | 加「连续两帧确认」机制 |
| 复活界面短暂灰屏漏过 | 从"占比过滤"改为"逐帧剔除" |
| 慢动作真实效果未知 | 保持默认关闭，收集多段真实参考视频后再开 |
| **播报锚点准确率未验证** | **最高优先级**：真人标注 ≥50 个事件，建立可信基线 |

> **这一节的最后一条是整个产品的分水岭。** ROADMAP 自己的里程碑表写着
> 「M2 = 真实准确率报告（**这是产品是否成立的分水岭**）」，而 M2 **至今未完成**。
> 在 M2 之前投入越多商业化基建，风险越大。

### 4.3 硬编码参数下沉到配置

见《半成品缺陷审查》D-16 的表格，17 处。

### 4.4 测试补强

| 补什么 | 为什么 |
| --- | --- |
| 移动端渲染测试 | D-05 就是这么漏的 |
| 越权访问测试 | D-02 |
| `kills`/`score` 的真实素材端到端 | ROI 写错时无人发现 |
| 内存/磁盘增长的长时间测试 | D-06 / D-18 |
| CI 去掉 `continue-on-error` | D-12 |
| CI 增加 Windows + py3.13 | D-22 |

### 4.5 工程基建

- 分支策略：`main`（受保护）+ `develop` + `feature/*`
- PR 模板与检查清单（见《GitHub交接说明》5.3）
- 结构化日志 + 基础监控（任务成功率、平均耗时、队列长度、磁盘占用）
- 依赖许可证检查自动化（现在 `LICENSES.md` 靠手工维护）

---

## 五、建议的路线（分三阶段）

### 阶段 A：合规与可用（约 2 周）—— **先让产品"敢给人看"**

1. 加 LICENSE + `pyproject.toml` license 声明
2. 前端移动端响应式修复（P0，用户能用的底线）
3. 错误页加重试、按钮禁用态优化、锚点选择引导
4. CI 去掉 `continue-on-error`，加 Windows 矩阵
5. `.env` 接入或明确标注为占位
6. 修 `score` 误报 + 灰屏逐帧剔除 + `kills` ROI 配置化

**产出**：可以给外人演示、可以收内测反馈的版本。

### 阶段 B：可信基线（约 3 周，含等待标注时间）—— **决定产品是否成立**

1. 采集 ≥10 段完整对局录屏（覆盖不同机型/画质/帧率）
2. 真人逐帧标注 ≥50 个事件（**标注者看不到引擎输出**）
3. 跑 `kingclip evaluate` 得到可信 P/R/F1
4. 1/2/3 FPS 对比，确定默认抽帧率
5. ≥5 个失败样本的根因分析
6. 结果写回 `docs/TEST_REPORT.md`

**产出**：M2 里程碑达成。**这一步的结论会决定后续所有投入的性价比。**

### 阶段 C：商业化基础设施（约 4~6 周）—— **只在 B 通过后启动**

1. 数据库 + 迁移 + 用户体系 + 鉴权
2. 任务持久化 + 独立 Worker
3. 对象存储 + 预签名直传
4. 视频 TTL + 用户主动删除
5. 会员额度 + 配额扣减
6. 支付回调（**需商户资质，建议提前申请，周期 1~2 个月**）
7. 限流防滥用 + 后台管理
8. 容器化 + CI/CD + HTTPS

---

## 六、如果只能做一件事

> **修移动端响应式 + 收集 10 段真实录屏做真人标注。**

前者决定"用户能不能用"，后者决定"产品成不成立"。
其余的（数据库、支付、模板）都是在这两件事确定之后的工程量，**提前做可能白做**。

---

## 七、明确不要做的事

| ❌ 不要做 | 原因 |
| --- | --- |
| 引入 React/Vue + 构建链 | 当前无构建链是优势，部署只需一个 Python 进程；换框架的成本高于收益 |
| 引入 Celery/Redis | 50 个内测用户量级，单 Worker + DB 队列足够。提前上微服务是本项目明令禁止的 |
| 现在就做支付 | M2 可信基线未过；且商户资质申请周期长，可并行启动但别先写代码 |
| 内置 BGM / 音效素材 | 版权风险，已刻意不做 |
| 默认开启慢动作 | 真实效果未验证，会引入穿帮 |
| 为了凑功能数而做模板 | 模板需要真实创作者反馈迭代，不是拍脑袋能定的 |
| 把 `tier` 从比分锚点里推断出来 | 比分只能证明"有人死了"，编造连杀档次会污染质量分 |


---

## 第 15 章　ChatGPT 接手说明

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
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

python -m pytest -q                    # 期望 405 passed
ruff check src tests                   # 期望 All checks passed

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
python -m kingclip analyze <video>

python -m kingclip kills <video> --save out/kills/x.kills.json

python -m kingclip style <ref.mp4>
python -m kingclip restyle <素材.mp4> --style out/style/ref.style.json \
  --anchors kills --kill-pre 3 --kill-post 2

python -m kingclip web --host 0.0.0.0 --port 8000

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


---

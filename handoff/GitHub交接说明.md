# GitHub 交接说明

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

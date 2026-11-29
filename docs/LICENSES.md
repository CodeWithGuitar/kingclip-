# 依赖许可证清单

> 最后核对：2026-11-28（以 venv 内实际安装版本为准）
> 维护规则：**新增依赖必须在此登记后才可合并**。许可证有疑问的（AGPL/SSPL/RSALv2）先停，不做"先用着再说"。

## 1. 直接依赖（V0.1）

| 包 | 实际版本 | 许可证 | 商用 | 分发义务 | 风险 |
| --- | --- | --- | --- | --- | --- |
| `rapidocr` | 3.10.0 | Apache-2.0 | ✅ | 保留 NOTICE + 专利授权条款 | 低 |
| `onnxruntime` | 1.32.0 | MIT | ✅ | 保留版权声明 | 低 |
| `opencv-python-headless` | 5.1.0.95 | Apache-2.0（OpenCV）+ MIT（打包脚本） | ✅ | 保留 NOTICE | 低 |
| `numpy` | 2.5.5 | BSD-3-Clause | ✅ | 保留版权声明 | 低 |
| `pillow` | 13.0.0 | MIT-CMU (HPND) | ✅ | 保留版权声明 | 低 |
| `PyYAML` | 6.0.4 | MIT | ✅ | 保留版权声明 | 低 |
| `pydantic` | 2.14.4 | MIT | ✅ | 保留版权声明 | 低 |
| `pydantic-settings` | 2.16.3 | MIT | ✅ | 保留版权声明 | 低 |
| `pytest`（dev） | 9.2.0 | MIT | ✅ | — | 低 |
| `ruff`（dev） | 0.17.6 | MIT | ✅ | — | 低 |

## 2. 间接依赖

| 包 | 版本 | 许可证 | 风险 |
| --- | --- | --- | --- |
| `shapely` | 2.2.0 | BSD-3-Clause | 低 |
| `pyclipper` | 1.4.0 | MIT | 低 |
| `omegaconf` | 2.4.0 | BSD-3-Clause | 低 |
| `protobuf` | 7.36.2 | BSD-3-Clause | 低 |
| `flatbuffers` | 25.12.19 | Apache-2.0 | 低 |
| `requests` / `urllib3` / `certifi` / `idna` / `charset-normalizer` | 见 pip list | Apache-2.0 / MIT / MPL-2.0 / BSD / MIT | 低 |
| `colorlog` / `tqdm` / `six` / `typing_extensions` / `packaging` | 见 pip list | MIT / MPL-2.0+MIT / MIT / PSF-2.0 / Apache-2.0 或 BSD | 低 |
| `Pygments`（pytest 依赖） | 2.21.0 | BSD-2-Clause | 低 |

## 3. 外部二进制

| 组件 | 版本 | 许可证 | 风险 | 结论 |
| --- | --- | --- | --- | --- |
| **FFmpeg** | 6.1.1-essentials (gyan.dev) | **GPL-3.0**（`--enable-gpl --enable-version3`，含 libx264/libx265） | 中 | 服务端自用**不触发**分发义务；**将来做桌面客户端必须换 LGPL 构建**，且 H.264 编码会受 libx264 的 GPL 约束 |

## 4. 模型权重

| 权重 | 来源 | 许可证 | 备注 |
| --- | --- | --- | --- |
| `PP-OCRv6_det_small.onnx` | rapidocr 3.10 wheel 内置 | Apache-2.0（PaddleOCR 系） | 随包分发，无需单独下载 |
| `ch_ppocr_mobile_v2.0_cls_mobile.onnx` | 同上 | Apache-2.0 | |
| `PP-OCRv6_rec_small.onnx` | 同上 | Apache-2.0 | |

> ⚠️ 待复核：模型卡上的许可证条款以官方发布页为准。上线前（V0.4）需再确认一次，特别是"是否允许作为商业服务的一部分提供"。

## 5. 明确排除（已评估，不引入）

| 组件 | 许可证 | 原因 |
| --- | --- | --- |
| Redis 7.4+ / 8.x | RSALv2 / SSPLv1 / AGPLv3 | 强约束许可证；初期用 DB 任务表即可，无需引入 |
| MinIO Server | AGPL-3.0 | 自建对外服务触发源码提供义务；改用云对象存储 |
| PaddlePaddle / PaddleOCR | Apache-2.0（许可证 OK） | **非许可证原因**：包体 500MB+、Python 3.13 支持差、下载会断 |
| Celery | BSD-3（许可证 OK） | 初期无必要 |
| Docker Desktop | 商业条款受限 | 现阶段无收益 |

## 6. 素材类（V0.3 前置，法务重点）

| 素材 | 条款 | 结论 |
| --- | --- | --- |
| 思源黑体 / Noto Sans SC | SIL OFL 1.1 | ✅ 可商用，保留声明 |
| **字幕字体（当前默认 Microsoft YaHei）** | 微软商业授权，**不可随产品分发** | ⚠️ 仅本机预览；正式出片必须换 OFL 字体，且不要把字体文件放进仓库 |
| 微软雅黑 | 商业授权，不可再分发 | ❌ 禁止用于成片（本仓库测试仅本机渲染用，不含字体文件） |
| 抖音/快手热门 BGM | 平台内授权，不可跨平台商用 | ❌ 禁止 |
| 免费音效库 | 多为"仅个人使用" | ⚠️ 逐条核对 |
| 剪辑模板/转场素材 | 需商用授权 | ⚠️ V0.3 前必须解决，建议自制 |

## 7. 扫描流程（待接入）

```bash
# 计划接入，尚未配置
pip install pip-licenses
pip-licenses --format=markdown --with-urls --order=license
```

CI 中增加一步：新增依赖未在本文档登记则 PR 检查失败。

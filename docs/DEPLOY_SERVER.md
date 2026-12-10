# 服务器部署手册

面向第一次上线的完整步骤。照着做即可，每一步都有验收标准。

---

## 阶段 0：买之前先想清楚三件事

1. **备案必须在买服务器的那个平台提交**。在阿里云买服务器就得在阿里云备案，换平台要重来。
2. **个人备案的网站不能收费**。要开通会员/支付，得先有个体工商户或公司，并做企业备案。
3. **王者荣耀是腾讯的商标**。对外宣传别直接用游戏名、英雄名和 Logo，用「MOBA 录屏自动剪辑」这类中性表述更安全。

---

## 阶段 1：买机器与域名（约 30 分钟 + 150~350 元）

### 1.1 买服务器

- 平台：阿里云 或 腾讯云（二选一，后面备案跟着走）
- 机型：**轻量应用服务器 2核4G**
- 镜像：**Ubuntu 22.04 LTS**（本手册的脚本按这个验证）
- 系统盘：**至少 60G**（视频很占空间）
- 地域：离你用户近的（一般选华东/华北）

买完记下三样东西：**公网 IP、root 密码（或密钥）、实例所在地域**。

### 1.2 买域名

- 后缀建议 `.cn`（30 元/年）或 `.com`（70 元/年）
- 买完先做**域名实名认证**（个人身份证），不实名不能备案
- 在域名控制台加一条 **A 记录**：`@` → 你的服务器公网 IP

### 1.3 提交备案

在服务器所在平台找「ICP 备案」，按引导提交：

- 主体：个人
- 网站名称：**不要带「王者荣耀」等游戏名**
- 服务内容：选「其他」或「工具类」，别选电商/经营性
- 需要：身份证、手机号、人脸核验

**审核 7~20 天**，这期间不用等，接着做阶段 2。

### 1.4 开放端口（安全组）

云控制台 → 安全组 → 入方向放行：

| 端口 | 来源 | 用途 |
|---|---|---|
| 22 | **只填你自己的 IP** | SSH 登录（不要开成 0.0.0.0/0） |
| 80 | 0.0.0.0/0 | HTTP（Caddy 申请证书、跳转 HTTPS） |
| 443 | 0.0.0.0/0 | HTTPS |
| 8000 | **先开，备案通过后关掉** | 备案期间用 IP 直接测试 |

---

## 阶段 2：备案期间把服务跑起来

### 2.1 上传代码

在**你自己的电脑**上执行（项目根目录）：

```bash
# 方式一：打包上传（国内服务器访问 GitHub 可能很慢，推荐这个）
tar --exclude=.venv --exclude=.git --exclude=out --exclude=web_runs \
    --exclude=_scratch -czf kingclip.tar.gz .
scp kingclip.tar.gz root@<服务器IP>:/opt/kingclip-src/

# 服务器上解包
ssh root@<服务器IP>
mkdir -p /opt/kingclip
tar -xzf /opt/kingclip-src/kingclip.tar.gz -C /opt/kingclip
```

> 想要能一键更新就用 `git clone`，但要确认服务器能访问 GitHub。

### 2.2 一键装环境

```bash
cd /opt/kingclip
sudo bash scripts/server/install.sh
```

这一步会做：装 ffmpeg / Python / Caddy → 建 `kingclip` 用户 → 建 `/var/lib/kingclip` → 装依赖（阿里云镜像）→ **预热 OCR 模型** → 装 systemd 服务。

**验收**：最后看到「OCR 预热成功，初始化耗时 xxx ms」。如果这里失败，后面全跑不起来，先解决它。

### 2.3 临时用 IP 测试（备案还没下来时）

```bash
sudo systemctl start kingclip
curl http://127.0.0.1:8000/api/health
# 应返回 {"ok":true,"service":"kingclip-demo"}
```

然后在浏览器打开 `http://<服务器IP>:8000` —— 能打开、能注册、能上传，就说明服务没问题。

> 备案未通过时，**80 / 443 端口会被运营商拦截**，所以这阶段只能用 8000 测。

### 2.4 先测一遍剪辑

用一段 2~3 分钟的真实录屏跑一次「个人击杀计数」粗剪。确认：

- 上传能完成
- 能识别出击杀
- 能出片、能预览、能下载

**这一步通过之前，别急着绑域名。** 功能有问题的网站挂上域名只会更丢人。

---

## 阶段 3：备案通过后绑域名开 HTTPS（约 15 分钟）

### 3.1 填域名

```bash
sudo nano /etc/kingclip/kingclip.env      # 把 KINGCLIP_DOMAIN 改成你的域名
sudo cp /opt/kingclip/deploy/server/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile             # 把 example.com 改成你的域名
sudo systemctl reload caddy
```

### 3.2 验证 HTTPS

```bash
curl -I https://你的域名/api/health
```

- 返回 `HTTP/2 200` 且 `strict-transport-security` 存在 → 成功
- 如果报证书错误，通常是：域名解析还没生效（等 10 分钟）、80 端口没开、或域名未备案

### 3.3 关掉 8000 端口

Caddy 已经在内部转发，8000 不需要对外。回云控制台把 8000 的入方向规则删掉。

---

## 阶段 4：上线后必须做的三件事

### 4.1 每天自动备份

```bash
sudo crontab -e
# 加一行：每天 4 点备份账号数据库到 /root/backup
0 4 * * * tar -czf /root/backup/kingclip-$(date +\%F).tar.gz /var/lib/kingclip/*.db
```

### 4.2 磁盘告警

视频会迅速吃满磁盘。加一条监控：

```bash
# 磁盘超过 80% 时写日志
0 * * * * [ $(df / | awk 'NR==2{print int($5)}') -ge 80 ] && echo "磁盘告急" >> /var/log/kingclip-disk.log
```

或者更省事：让清理任务跑得更勤（原片保留 24 小时、成片保留 7 天）。

### 4.3 看日志

```bash
sudo journalctl -u kingclip -f              # 实时
sudo journalctl -u kingclip --since "1 hour ago"
sudo tail -f /var/log/caddy/kingclip.log    # 反代日志
```

---

## 日常更新代码

```bash
cd /opt/kingclip
sudo bash scripts/server/deploy.sh
```

它会：拉最新代码 → 装依赖 → 重启 → 健康检查 → **失败自动回滚到上一个 commit**。

---

## 常见故障对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| 浏览器打不开域名 | 解析未生效 / 备案未过 / 安全组没开 80,443 | `dig 你的域名`、查安全组 |
| 502 Bad Gateway | 应用没起来 | `systemctl status kingclip`、看 journalctl |
| 上传到一半失败 | 磁盘满 / 超时 | `df -h`、检查 Caddy 超时配置 |
| 登录成功但刷新就退出 | `KINGCLIP_COOKIE_SECURE` 没设 1 或 HTTPS 没生效 | 确认 env 文件、用 https 访问 |
| 剪辑非常慢 | 单核跑 OCR，正常现象 | 看是否多人同时用；考虑升到 4 核 |
| 所有任务都失败 | ffmpeg 缺失或 OCR 模型损坏 | `ffmpeg -version`、重跑 install.sh 的预热步骤 |
| 磁盘几小时就满 | 原片没清理 | 检查 `KINGCLIP_UPLOAD_TTL_HOURS`，缩短成片保留时间 |

---

## 还没做的（后续可选）

- **多人排队位置显示**：现在是单并发，第二个人提交时只显示「排队中」，看不到前面还有几个。用户多起来后建议补上。
- **对象存储**：目前视频存本机磁盘，用户超过 20~30 人必须迁到 OSS/COS，否则盘会满。
- **手机号/微信登录**：当前是用户名密码。手机号需要买短信服务；微信登录个人主体拿不到，只能用个人小程序做扫码跳板。

#!/usr/bin/env bash
# KingClip 服务器环境初始化（Ubuntu 22.04 / 24.04，可重复执行）
#
# 只负责「把机器准备好」，不动业务代码：
#   - 系统依赖（ffmpeg 是硬依赖，缺了完全跑不了）
#   - 独立系统用户 + 数据目录
#   - Caddy（自动 HTTPS）
#   - systemd 单元
#
# 用法：把整个项目传到服务器后
#   sudo bash scripts/server/install.sh
set -euo pipefail

APP_USER="kingclip"
APP_DIR="/opt/kingclip"
DATA_DIR="/var/lib/kingclip"
PORT="8000"
PIP_MIRROR="https://mirrors.aliyun.com/pypi/simple/"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[注意] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[失败] %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行：sudo bash scripts/server/install.sh"

step "1/7 检查系统"
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian) echo "  系统：${PRETTY_NAME:-$ID}" ;;
  *) die "仅支持 Ubuntu / Debian，当前是 ${ID:-未知}" ;;
esac

step "2/7 安装系统依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
# ffmpeg 无法用 pip 装，必须系统级安装；国内源通常已配置好
apt-get install -y -qq python3 python3-venv python3-pip ffmpeg git curl

step "3/7 安装 Caddy（自动 HTTPS）"
if command -v caddy >/dev/null 2>&1; then
  echo "  已安装：$(caddy version | head -1)"
else
  # 优先用发行版自带包，避免访问境外 Caddy 源
  if apt-get install -y -qq caddy >/dev/null 2>&1; then
    echo "  已通过 apt 安装 Caddy"
  else
    warn "apt 未能安装 Caddy（可能该源未启用 universe 仓库）"
    warn "可稍后手动安装，或改用 Nginx + certbot；本脚本会跳过反代配置"
  fi
fi

step "4/7 创建系统用户与数据目录"
if ! id "$APP_USER" >/dev/null 2>&1; then
  useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
  echo "  已创建用户 $APP_USER"
else
  echo "  用户 $APP_USER 已存在"
fi
mkdir -p "$APP_DIR" "$DATA_DIR"
chown -R "$APP_USER:$APP_USER" "$DATA_DIR"

step "5/7 校验代码目录"
if [ ! -f "$APP_DIR/pyproject.toml" ]; then
  die "代码未就位：$APP_DIR/pyproject.toml 不存在。
  请先把项目传上去（在你自己电脑上执行）：
    scp -r <本地项目目录>/* root@<服务器IP>:$APP_DIR/
  或用 git clone 到 $APP_DIR，然后重新运行本脚本。"
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
# 目录属于 kingclip 而 deploy.sh 用 root 执行 git，Git 会以
# 「dubious ownership」拒绝操作，这里先登记为安全目录。
git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true

step "6/7 创建虚拟环境并安装依赖（阿里云镜像）"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  sudo -u "$APP_USER" python3 -m venv "$APP_DIR/.venv"
  echo "  已创建 .venv"
fi
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q --upgrade pip -i "$PIP_MIRROR"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q -e "$APP_DIR[web]" -i "$PIP_MIRROR"
echo "  依赖安装完成"

step "7/7 预热 OCR 并安装服务"
# OCR 模型随 rapidocr 包一起安装（约 32MB），不需要联网下载。
# 但首次构造仍要加载 onnx 模型，这里跑一次把失败暴露在部署阶段。
sudo -u "$APP_USER" env KINGCLIP_DATA_DIR="$DATA_DIR" \
  "$APP_DIR/.venv/bin/python" -c "
import sys
sys.path.insert(0, '$APP_DIR/src')
from kingclip.ocr.engine import RapidOcrEngine
from kingclip.config import OcrConfig
eng = RapidOcrEngine(OcrConfig(limit_side_len=320, use_det=False))
eng.warmup()
print(f'  OCR 预热成功，初始化耗时 {eng.init_elapsed_ms} ms')
" || die "OCR 预热失败，检查依赖是否装全"

install -d /etc/kingclip
if [ -f "$APP_DIR/deploy/server/kingclip.env.example" ] && [ ! -f /etc/kingclip/kingclip.env ]; then
  cp "$APP_DIR/deploy/server/kingclip.env.example" /etc/kingclip/kingclip.env
  chmod 600 /etc/kingclip/kingclip.env
  echo "  已生成 /etc/kingclip/kingclip.env（请填域名后修改）"
fi

sed -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__DATA_DIR__#$DATA_DIR#g" -e "s#__PORT__#$PORT#g" \
  "$APP_DIR/deploy/server/kingclip.service.tpl" > /etc/systemd/system/kingclip.service
systemctl daemon-reload
systemctl enable kingclip >/dev/null 2>&1 || true

if command -v caddy >/dev/null 2>&1 && [ -f "$APP_DIR/deploy/server/Caddyfile" ]; then
  warn "反代配置没有自动安装——因为域名必须先填对，写错会让 Caddy 起不来。"
  echo "  手动执行三步："
  echo "    sudo cp $APP_DIR/deploy/server/Caddyfile /etc/caddy/Caddyfile"
  echo "    sudo nano /etc/caddy/Caddyfile     # 把 example.com 换成你的域名"
  echo "    sudo systemctl reload caddy"
fi

cat <<EOF

\033[1;32m环境准备完成。\033[0m接下来三件事：

1. 填域名与服务配置
     sudo nano /etc/kingclip/kingclip.env      # 填 KINGCLIP_DOMAIN 等
     sudo nano /etc/caddy/Caddyfile            # 域名已用 {\$KINGCLIP_DOMAIN} 占位

2. 启动服务
     sudo systemctl restart kingclip
     sudo journalctl -u kingclip -n 50 --no-pager     # 看日志

3. 开放端口（云厂商控制台的安全组里放行 80 和 443）
     本机防火墙：sudo ufw allow 80,443/tcp

日常更新代码用：sudo bash scripts/server/deploy.sh
EOF

#!/usr/bin/env bash
# KingClip 更新部署：拉取新代码 -> 装依赖 -> 重启 -> 健康检查
#
# 幂等，可反复执行。失败时自动回滚到上一个 commit。
# 用法（代码已在 /opt/kingclip 下）：
#   sudo bash scripts/server/deploy.sh
set -euo pipefail

APP_DIR="/opt/kingclip"
APP_USER="kingclip"
HEALTH_URL="http://127.0.0.1:8000/api/health"
PIP_MIRROR="https://mirrors.aliyun.com/pypi/simple/"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[失败] %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行：sudo bash scripts/server/deploy.sh"
[ -d "$APP_DIR/.git" ] || die "$APP_DIR 不是 git 仓库，无法自动更新。请手动上传代码后重启服务。"

cd "$APP_DIR"
PREV_COMMIT="$(git rev-parse HEAD)"

step "1/5 拉取最新代码"
if git fetch --quiet origin main 2>/dev/null && git merge --ff-only --quiet origin/main 2>/dev/null; then
  echo "  已更新到 $(git rev-parse --short HEAD) $(git log -1 --format=%s)"
else
  echo "  远程没有更新或无法访问 GitHub，沿用当前版本 $(git rev-parse --short HEAD)"
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

step "2/5 同步依赖"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q -e "$APP_DIR[web]" -i "$PIP_MIRROR"
echo "  依赖已就绪"

step "3/5 重启服务"
systemctl restart kingclip

step "4/5 健康检查"
ok=0
for i in $(seq 1 20); do
  sleep 2
  if curl -fsS --max-time 5 "$HEALTH_URL" | grep -q '"ok"'; then ok=1; break; fi
done

if [ "$ok" -eq 1 ]; then
  printf '\033[1;32m部署成功：%s\033[0m\n' "$(curl -s "$HEALTH_URL")"
  step "5/5 完成"
  printf '  当前版本：%s\n' "$(git rev-parse --short HEAD)"
  printf '  查看日志：sudo journalctl -u kingclip -f\n'
  exit 0
fi

printf '\033[1;31m健康检查未通过，开始回滚...\033[0m\n'
git reset --hard --quiet "$PREV_COMMIT"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q -e "$APP_DIR[web]" -i "$PIP_MIRROR" || true
systemctl restart kingclip
sleep 5
if curl -fsS --max-time 5 "$HEALTH_URL" | grep -q '"ok"'; then
  printf '\033[1;33m已回滚到 %s，服务恢复。请查看日志定位问题。\033[0m\n' "$(git rev-parse --short HEAD)"
else
  die "回滚后仍不健康，请立刻查看：sudo journalctl -u kingclip -n 100 --no-pager"
fi

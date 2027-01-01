set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
domain="${1:-}"
if ! [[ "$domain" =~ ^[a-z0-9][a-z0-9.-]+\.[a-z]{2,}$ ]] || [[ "$domain" = "studio.example.com" ]]; then
  echo '请将已配置 DNS 的英文域名作为第一个参数，省略 https://'
  exit 1
fi
if [ -e .env ]; then
  echo '检测到 .env，已保留现有设置。此命令只用于首次安装。'
  exit 1
fi
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p data
sed -e "s|^EULER_PUBLIC_ORIGIN=.*|EULER_PUBLIC_ORIGIN=https://$domain|" -e 's/^EULER_INVITE_ONLY=0/EULER_INVITE_ONLY=1/' .env.example > .env
sed "s/studio.example.com/$domain/" deploy/Caddyfile > data/Caddyfile
.venv/bin/python run.py --public --check
echo '请完成服务配置，首次启用 AI 运镜前设置 H3_API_KEY 和每日上限。'

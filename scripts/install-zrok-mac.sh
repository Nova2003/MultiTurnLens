#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Darwin ]] || { echo "这个启动器适用于 macOS。"; exit 1; }
[[ -f frontend/dist/index.html ]] || { echo "请先运行 ./scripts/setup.sh 构建网页。"; exit 1; }

# Terminal can run this installation without permission to read the Desktop project.
app="$HOME/Library/Application Support/MultiTurnLens/site-app"
shortcut="$HOME/Desktop/启动 MultiTurnLens 网站.command"
umask 077
mkdir -p "$app/frontend/dist" "$app/scripts"
for module in adapters backend multiturnlens_core; do
    mkdir -p "$app/$module"
    rsync -a --include='*/' --include='*.py' --exclude='*' "$module/" "$app/$module/"
done
mkdir -p "$app/datasets"
rsync -a --include='*.json' --exclude='*' datasets/ "$app/datasets/"
rsync -a frontend/dist/ "$app/frontend/dist/"
cp requirements.lock "$app/"
cp scripts/zrok_site.py scripts/zrok-enable.command scripts/访客版.command "$app/scripts/"
if [[ ! -x "$app/.venv/bin/python" ]]; then python3 -m venv "$app/.venv"; fi
"$app/.venv/bin/python" -m pip install -q -r "$app/requirements.lock"
"$app/.venv/bin/python" -m pip check
launcher="$app/启动 MultiTurnLens 网站.command"
cat > "$launcher" <<'LAUNCH'
#!/bin/bash
exec "$HOME/Library/Application Support/MultiTurnLens/site-app/scripts/访客版.command"
LAUNCH
chmod +x "$launcher"
if [[ ! -e "$shortcut" && ! -L "$shortcut" ]]; then ln -s "$launcher" "$shortcut"; fi
echo "访客版启动器已安装在 $launcher"

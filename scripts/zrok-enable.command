#!/bin/bash
set -eu
client="${ZROK_BIN:-$HOME/.local/bin/zrok2}"
if [[ ! -x "$client" ]]; then client=$(command -v zrok2); fi
/usr/bin/open 'https://myzrok.io/'
token=$(/usr/bin/osascript -e 'with timeout of 1800 seconds' -e 'text returned of (display dialog "登录 myzrok.io，在 Settings 的 Credentials 页复制 zrok2 enable 后面的字符，粘贴到这里。" with title "MultiTurnLens · 绑定 zrok" default answer "" with hidden answer buttons {"取消", "绑定本机"} default button "绑定本机")' -e 'end timeout') || exit 1
[[ -n "$token" ]] || exit 1
if "$client" enable "$token" --headless -d MultiTurnLens >/dev/null 2>&1; then
    unset token
    /usr/bin/osascript -e 'display notification "这台 Mac 已绑定 zrok。" with title "MultiTurnLens"'
else
    unset token
    /usr/bin/osascript -e 'display dialog "绑定未成功。请确认是 zrok 的 account token，检查网络后重试。" with title "MultiTurnLens" buttons {"好"}'
    exit 1
fi

# MultiTurnLens

MultiTurnLens 用一段会变化的对话来测试产品。比如第一轮约好周日开会，第二轮换地点，第三轮只把收件人换回最早那群人。最后看产品写出的通知，能不能同时保住周日、新地点和正确的收件人。

工作台内置 100 道通用业务对话模板。可以按话题选一组、再按压力方式筛选，也能导入自己的剧本。每次运行都有逐轮记录，可以对照用户原话、产品回答和判定依据，复核有争议的结果，或比较两次运行的共同题目。

## 下载使用

在 [GitHub Releases](https://github.com/Nova2003/MultiTurnLens/releases/latest) 下载 **MultiTurnLens-v0.2.1.zip**，解压到自己的文件夹。在 macOS 或 Linux 上安装 Python 3.13 或 3.14，然后在解压目录运行：

```bash
./启动本地工作台.command
```

下载包已包含构建好的网页，首次启动会联网安装 Python 依赖。工作台启动后打开 [本机工作台](http://127.0.0.1:8765/)。航空等可选集成另行安装。

## 从源码运行

macOS 或 Linux，准备 Python 3.13 或 3.14、Node.js 22.12 或更新版本和 npm。第一次安装需要联网下载依赖。在仓库根目录运行以下两条命令。

```bash
./scripts/setup.sh
./scripts/start.sh
```

打开 [本机工作台](http://127.0.0.1:8765/)。如果端口已被占用，运行 `MULTITURNLENS_PORT=8770 ./scripts/start.sh`，再打开 [8770 端口的工作台](http://127.0.0.1:8770/)。按 Ctrl+C 停止。

## 第一次试用

1. 首次打开会进入「通用助手示例」。点「试跑示例」，可以选择会议、快递或学习计划，无需模型密钥。
2. 点「开始测试」，在完成的记录上点「诊断」，逐轮比较用户原话、示例助手的回答和判定依据。
3. 测自己的产品时点「创建我的项目」。顶部的「新手指引」可以随时重新打开。

## 测自己的产品

用左上角的加号新建项目，进入「产品接入」。准备产品接收消息的 POST 地址，以及一份去掉密钥的请求与响应样例，照着产品实际的字段保存连接。在工作台选择产品和批量对话，从公共模板库勾选题目。模型服务、规则客服都可以通过支持的 HTTP 对话接口接入。

被测产品负责回答。工作台分别设置谁扮演用户、谁来判分。固定剧本与规则评判可本地运行，自由文本可以交给模型按业务要求判分。在「产品接入 → 评测方式」可单独设置模拟用户和评委共用的远程模型。支持 DeepSeek、阿里云百炼、火山方舟及提供兼容 Chat Completions 文本接口的其他服务。在服务商控制台查看接口地址、模型 ID 和单价。密钥留空时可用固定提问、规则判分和人工复核。通过产品接口调用的费用由产品服务方计量。

代码和合成题库随仓库提供。默认启动的工作台供本机使用，工作区、测试历史和接入凭据保存在运行应用的电脑上。

## 用 Mac 按需开放访客网站

1. 构建网页后运行 `./scripts/install-zrok-mac.sh`，它会安装访客版，并在桌面放一个「启动 MultiTurnLens 网站」快捷方式。
2. 安装官方 zrok2 客户端到 `~/.local/bin/zrok2` 或设定在 PATH 中，在 myzrok 注册账号。首次绑定时双击 `scripts/zrok-enable.command`，粘贴账户页面 `zrok2 enable` 后面的绑定码。[zrok 设备绑定指南](https://netfoundry.io/docs/zrok/get-started/enable-env/)
3. 首次启动会尝试预留 `multiturnlens`。其他部署者应选择自己的名称，例如在终端运行 `MULTITURNLENS_ZROK_NAME=your-site "$HOME/Library/Application Support/MultiTurnLens/site-app/scripts/访客版.command"`。成功预留后启动器会记住名称。把启动窗口显示的 HTTPS 网址发给访客，首次访问时点 **Visit Share**。
4. 使用时保持 Mac 开盖、联网，结束后在启动窗口按 **Control + C**。下次双击桌面快捷方式会沿用同一网址。

访客首次会进入「通用助手示例」，可以免费试跑会议、快递或学习计划。新手指引从创建项目开始，带你依次认识七个页面，可跳过，也可从顶部重新打开。

每个浏览器会得到独立的工作区，项目和报告保存在站主 Mac 的 `~/Library/Application Support/MultiTurnLens/guest-site/`。清除 Cookie 或更换浏览器后会进入新的工作区。固定剧本和规则演示可以免费体验。访客测试自己的产品时可接入公网 HTTPS 接口，使用远程模型模拟用户或判分时，可在「产品接入」配置模型服务商、模型 ID 和自己的 API 密钥。工作区预算是可选的，打开后会预留每次请求可能使用的金额。支持 Chat Completions 的其他服务可自填地址。接入凭据会保存在站主的电脑上，请使用专用测试密钥。

## 验证

```bash
.venv/bin/python -m pytest -q
cd frontend
npx playwright install chromium
npm run test:e2e
```

核心代码位于 `backend/`、`multiturnlens_core/`、`adapters/` 和 `frontend/`，剧本在 `datasets/`。第三方航空模拟基准的固定版本、使用方法和上游 MIT 许可见 [航空适配器](benchmarks/tau2_airline/README.md) 和 [上游许可证](benchmarks/tau2_airline/upstream/LICENSE)。QueryChat、AIChat 等可选集成需要另行准备相应产品或服务。

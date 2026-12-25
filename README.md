# 方案 A · 日股双动量实盘助手（手机 PWA + GitHub Actions 自动更新）

> **隐私边界**：本仓库仅托管**公开行情信号计算**与静态网页，**不包含任何个人持仓、金额或账户信息**。你的持仓与取得单价只保存在你自己的手机/电脑浏览器本地，或通过你自己的 Secret Gist 同步（不公开列出，但未加密）。

## 5 分钟一次性部署到你的 GitHub（永久免费）

### 第 1 步：在 GitHub 新建一个 Public 仓库
1. 用你的 Google 关联账号登录 [GitHub](https://github.com) → 右上角 `+` → **New repository**。
2. 仓库名填例如 `scheme-a-signal`，勾选 **Public**（免费账号需 Public 才能启用 GitHub Pages），不要勾选 Initialize README → 点 **Create repository**。

### 第 2 步：把本 `webapp` 文件夹推送上去
在终端进入本目录执行（把 `<你的用户名>` 换成你的 GitHub 用户名）：

```powershell
git init -b main
git add .
git commit -m "init: Scheme A PWA and daily signal workflow"
git remote add origin https://github.com/<你的用户名>/scheme-a-signal.git
git push -u origin main
```

### 第 3 步：打开 GitHub Pages（生成手机网址）
1. 进入刚建好的仓库 → **Settings** → 左侧 **Pages**。
2. **Source** 下拉框直接选 **`GitHub Actions`**（会自动保存）。
3. 进入仓库 **Actions** 标签 → 点击左侧 `Daily Scheme A Signal & Pages Deploy` → 点一次 **Run workflow** 触发首次实时部署。
4. 等待约 1 分钟绿勾完成后，即可通过 `https://<你的用户名>.github.io/scheme-a-signal/` 访问你的专属手机网址！

### 第 4 步：日常自动更新
- 周一至周五安排在 **06:17 / 06:47 / 07:27 JST** 运行。GitHub 的定时任务经常晚几个小时才启动，所以重复安排了多次；调仓日前夜另有 01:23 / 03:41 两次，提前启动后等美股收盘再计算。
- 即使这样也不能保证 09:15 前一定更新。网页按手机时间判断今天是不是调仓日：信号没更新时会提示，并且不给出下单清单。这时打开 **Actions → Daily Scheme A Signal & Pages Deploy → Run workflow** 手动触发。
- 行情缺天时，先用小时线补；补不上就提示。缺的正好是信号日，就停止给出下单清单，调仓日当天还会让工作流显示失败（GitHub 默认会给你发邮件）。
- 调仓提醒需要在 **Settings → Secrets and variables → Actions** 里添加 `NOTIFY_WEBHOOK`（Slack 或 Discord 的 webhook 地址），`PAGES_URL` 可选。不设置就不会发提醒。

### 第 5 步：添加到手机桌面（像原生 App 一样用）
- **iPhone (Safari)**：打开上面的网址 → 底部 **分享按钮** → **添加到主屏幕**。
- **Android (Chrome)**：打开网址 → 右上角 `⋮` → **添加到主屏幕 / 安装应用**。

---

## 换电脑 / 手机↔Mac↔Windows 同步持仓
- **最简方式**：点击网页右上角 **☁️ 同步** → 复制状态码发给自己，在另一台设备粘贴导入即可。
- **全自动云同步**：在 GitHub Settings → Developer settings → Personal access tokens (Tokens classic) 生成一个**只勾选 `gist` 权限**的 Token，填入网页「☁️ 同步」中点一次「上传到私有 Gist」，把生成的 Gist ID 填到 Mac/Windows 即可三端同步。内容**没有加密**：Secret Gist 不会被搜索到，但拿到链接的人都能看到。

---

## 开发
```bash
pip install -r requirements.txt pytest
python -m pytest -q tests && node --test tests/*.test.js   # 测试
python research/fetch_data.py                              # 下载行情到 research/data（不提交）
python research/study.py && python research/challenge.py    # 参数稳健性、候选方案检验
python research/t_trading.py                              # 半仓 1579 + 半仓做T 的可行性
```
- `scripts/update_signal.py` 计算信号；`docs/logic.js` 计算订单和调仓日；`research/backtest.py` 是税后回测引擎。测试会核对三者用的是同一套规则。
- 方案 A 从 2027-01-04 起改用「3/6/12 个月」和「12 个月」两种动量信号各占一半。
- A4 流程图每个版本一张：`docs/scheme_a_logic_flowchart_a4_<版本键>.png`（`A_1579` / `A_1458` / `C_1321`），由 `scripts/generate_flowchart_a4.py` 生成，每次部署前按最新信号重新生成，1 月 4 日起会自动换成新规则的图。直链例如 `https://yijie119.github.io/scheme-a-signal/scheme_a_logic_flowchart_a4_A_1579.png`。
- 交互式净值与持仓回测图：`docs/backtest_preview.html`，手机页「流程图」卡片里有按钮，直链 `https://yijie119.github.io/scheme-a-signal/backtest_preview.html`。先运行 `research/fetch_data.py`，再运行 `python scripts/generate_backtest_preview.py` 生成。它不随每日信号更新；改了模型，或改了 `generate_flowchart_a4.py` 里的 `METRICS_END` 之后，要重新生成。页面里只有换算成 100 万円的曲线，不含原始行情。
- 回测结果见 [research/RESULTS.md](research/RESULTS.md)。

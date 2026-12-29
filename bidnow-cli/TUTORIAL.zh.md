# 真机上手教程（CLI + Telegram 机器人）

从零到在手机上用上，大约 10 分钟。全程不需要公网 IP、不需要服务器、不需要装数据库。

---

## 0. 你需要准备

- 一台能上网的电脑（macOS / Linux / Windows 都行），用来跑 bot 进程
- Python 3.9 以上：`python3 --version`
- 一个 Telegram 账号
- 电脑要能访问 `https://www.bidnow.my` 和 `https://api.telegram.org`（国内网络请自备代理）

> bot 是「主动连出去」的长轮询模式：只需要能访问 Telegram 的 API，**不需要**公网 IP、端口映射或 webhook。

---

## 1. 安装

### 方式 A：从仓库里装（推荐，改代码也方便）

```bash
git clone https://github.com/felixwongyh/reverse-api-engineer.git
cd reverse-api-engineer/bidnow-cli

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

装完会得到两个命令：

```bash
bidnow --help
bidnow-telegram --help   # 没配 token 时会提示 set TELEGRAM_BOT_TOKEN
```

### 方式 B：不安装，直接跑

```bash
cd reverse-api-engineer/bidnow-cli
PYTHONPATH=src python3 -m bidnow_cli active --limit 5
PYTHONPATH=src python3 -m bidnow_cli.tg.bot
```

整个项目零第三方依赖，只用标准库。

---

## 2. 先确认 CLI 能用

在写 bot 之前，先跑通抓取，能排除 90% 的网络问题。

```bash
# 在售拍卖，按关键词
bidnow active --keyword "Mont Kiara" --limit 5

# 州属 + 价格区间 + 排序
bidnow active --state Selangor --max-price 300000 --sort price-asc --limit 10

# 已结束拍卖（含成交价列）
bidnow past --state Penang --limit 10

# 单场拍卖详情 + 该房产历次拍卖
bidnow show 295974

# 只下 POS
bidnow pos 295974 -o ./pos
bidnow pos 295974 -o ./pos --all      # 连历史轮次的 POS 一起下
```

正常输出长这样：

```
ID      DATE        TIME      RESERVE (RM)  BMV %  PROPERTY TYPE               STATE   ADDRESS
295976  2027-01-04  11:00 AM  240,000       0      Condominium / SOHO House …  Melaka  No. A-01-17, Residensi Seri Serindit…
```

如果这一步就失败，先解决网络/代理，别急着配 bot。

---

## 3. 创建 Telegram bot，拿 token

1. 手机或电脑打开 Telegram，搜索 **@BotFather**（认准蓝色认证勾）
2. 发送 `/newbot`
3. 依次回复两个问题：
   - **bot 显示名**：随便写，比如 `BidNow 拍卖助手`
   - **bot 用户名**：必须全局唯一、以 `bot` 结尾，比如 `felix_bidnow_bot`
4. BotFather 会回一段话，里面有一行：

   ```
   Use this token to access the HTTP API:
   1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   ```

   **这串就是 `TELEGRAM_BOT_TOKEN`**，等于密码，不要贴到公开地方。

顺手可以设置头像和描述（可选）：

```
/setdescription   → 选你的 bot → 输入：BidNow.my 拍卖房产搜索，支持 /watch 关注降价
/setuserpic       → 选你的 bot → 上传图片
```

### 验证 token

```bash
export TELEGRAM_BOT_TOKEN=1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
bidnow-telegram --check
```

返回 `ok: @felix_bidnow_bot (id 123456789)` 就说明 token 有效。

Windows PowerShell 用：

```powershell
$env:TELEGRAM_BOT_TOKEN="1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
bidnow-telegram --check
```

---

## 4. 拿到你自己的 chat id（强烈建议，避免别人用你的 bot）

默认任何找到你 bot 的人都能用，跑久了会烧你的机器资源。拿到自己的 id 后加白名单。

**方法一（最简单）**：在 Telegram 里搜 **@userinfobot**，点 Start，它会回你的 `Id: 123456789`。

**方法二（用 token 查）**：先给你的 bot 随便发一句 `hi`，然后：

```bash
curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getUpdates" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print([m['message']['chat']['id'] for m in d['result'] if 'message' in m])"
```

输出的数字就是你的 chat id。

---

## 5. 启动 bot（前台跑，先看日志）

```bash
export TELEGRAM_BOT_TOKEN=1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
export TELEGRAM_ALLOWED_CHATS=123456789          # 你的 chat id，多个用逗号分隔

bidnow-telegram
```

正常会看到：

```
INFO:bidnow.tg:bot started, polling Telegram
INFO:bidnow.tg:watch loop every 1800.0s
```

然后去 Telegram 找你的 bot，点 **Start** 或发 `/start`，应该立刻收到主菜单。

> `409 Conflict: terminated by other getUpdates request` 说明同一个 token 有两处在跑，先关掉另一处。

---

## 6. 手机上怎么用

### 搜索

直接在聊天框发地名或楼盘名，例如：

```
Mont Kiara
```

会回一页 5 条的结果，带按钮：

```
🏠 在售拍卖
🔎 Mont Kiara
共 4 条 · 第 1–4 条

1. RM 580,000 · 2027-01-11 02:30 PM
   Condominium / SOHO House / Apartment · Kuala Lumpur
   No. MK2-01-10, Block MK2, Arte Mont Kiara, …

[1. RM580k · 01-11]
[2. RM1.30M · 12-29]
[下一页 »]  [🏠 菜单]  [⚙️ 筛选]
```

### 详情 / 历史 / POS

点编号按钮进详情，底部是：

- **📄 POS PDF** → bot 直接把 PDF 文件发到聊天里，可以转发、存到手机
- **🕘 历史** → 这套房产历次拍卖的保留价、成交价、BMV、有没有 POS；顶部有「共 N 轮 / 有成交记录 X 轮 / 最低 RM…」的汇总（也可以直接在聊天里发 `/history 295974`），最低那轮不在当前页时会出现 `📉 看最低那轮` 按钮，点进去就是那一轮的详情，可下那轮的 POS
- **🔗 打开网页** → 跳 bidnow 原页面
- **« 返回列表** → 回到原来的位置（不是回到第一页）

### 筛选（州属 / 类型 / 价格 / 排序）

发 `/filter`：

```
[✅ 在售] [已结束]
[📍 州属] [🏢 类型]
[💰 价格] [↕️ 排序]
[✅ 查看结果] [♻️ 清除筛选]
```

点「州属」→ 选 `Penang` → 自动回到筛选页并显示 `📍 州属: Penang` → 点「查看结果」。

价格和排序是固定档位：

- 💰 价格：不限 / ≤ RM200k / RM200k–500k / RM500k–1M / ≥ RM1M
- ↕️ 排序：最新上架 / 拍卖日期↑ / 拍卖日期↓ / 价格↑ / 价格↓ / BMV↓
- 🏢 类型：Condominium、Flat House、Terrace House、Shop Office 等（站点原始分类）

需要任意金额区间（比如 300k–450k）时用 CLI 的 `--min-price/--max-price`，bot 里只有上面这些档位。

筛选会记住，之后你发的关键词搜索也会叠加这些条件。发 `/filter` → 「清除筛选」可清空。

### 关注推送（`/watch`）

这是日常最省事的用法——不用天天自己搜：

```
/watch Mont Kiara                      # 关注关键词
/filter → 选 Selangor + ≤RM200k → /watch   # 关注当前筛选条件
/watches                               # 看我的关注（带删除按钮）
/unwatch 1                             # 按编号删除
```

也可以用行内参数，一次写清条件（比 /filter 的固定档位精确）：

```
/watch state=Selangor type=Link House / Townhouse / Terrace House max=300000
/watch state=Kuala Lumpur type=Condominium / SOHO House / Apartment min=300000 max=500000
/watch kind=past state=Penang
/watch Mont Kiara max=600000
```

| 参数 | 例子 | 说明 |
|---|---|---|
| 直接写文字 | `Mont Kiara` | 关键词 |
| `state=` | `state=Selangor` | 州属，大小写不敏感，会校验 |
| `type=` | `type=Flat House` | 类型，必须用站点全名（`Link House / Townhouse / Terrace House` 不是 `Terrace House`）|
| `min=` `max=` | `max=300000` | 保留价区间，支持 `300,000`、`RM300000` |
| `sort=` | `sort=bmv-desc` | 也可写 `BMV↓`、`价格↑`、`拍卖日期↑` |
| `kind=` | `kind=past` | 在售（默认）/ 已结束 |

行内参数会覆盖 `/filter`；不带参数时才用当前 `/filter` 条件。
现成的组合清单见 **[PRESETS.zh.md](PRESETS.zh.md)**（含 6 个常用场景和真实的州属/类型全表）。

第一次 `/watch` 只回一句基线：

```
✅ 已关注「Mont Kiara」
当前匹配 4 条，已记为基线。
之后有新上架、降价（含重新挂出）或改期，我会主动推给你。
```

之后每 30 分钟检查一次，只在有变化时推：

```
🔔 关注「mont kiara」· 🔻1 🆕1

🔻 RM 575,000 → RM 518,000 (-10%) · 重新挂出
   2027-01-11 12:00 PM · Kuala Lumpur · 第 5 次拍卖
   No. C-3A-07, Residensi Xtreme Meridian, …

🆕 新上架 RM 333,000
   2026-12-29 11:00 AM · 第 2 次拍卖
   No. MK3-08-03, Arte Mont Kiara, …
```

三种事件：

| 图标 | 含义 | 怎么判断 |
|---|---|---|
| 🆕 | 新上架 | 出现没见过的拍卖 ID |
| 🔻 | 降价 | 同一拍卖 ID 保留价变低；或同一房产换新拍卖 ID 且更便宜（会标「重新挂出」） |
| 📅 | 改期 | 同一拍卖 ID 的日期变了 |

「第 N 次拍卖」是从该房产的历史记录推出来的，数字越大说明流拍的次数越多。

### 命令速查

| 命令 | 作用 |
|---|---|
| 直接发文字 | 按关键词搜在售拍卖 |
| `/active [关键词]` | 在售拍卖列表 |
| `/past [关键词]` | 已结束拍卖（含成交价） |
| `/filter` | 州属 / 类型 / 价格 / 排序 |
| `/watch [关键词]` | 关注；不带参数则关注当前筛选 |
| `/watches` | 我的关注 |
| `/unwatch <编号｜id｜all>` | 取消关注 |
| `/show 295974` | 直接查详情 |
| `/history 295974` | 历次轮次 + 流拍/最低价统计（不用先开详情）|
| `/pos 295974` | 直接要 POS |
| `/start` `/menu` | 主菜单 |

---

## 7. 让它常驻（关掉终端也能推送）

### 简单版：nohup

```bash
cd ~/reverse-api-engineer/bidnow-cli
TELEGRAM_BOT_TOKEN=xxx TELEGRAM_ALLOWED_CHATS=123456789 \
  nohup .venv/bin/bidnow-telegram > bidnow-bot.log 2>&1 &
tail -f bidnow-bot.log
```

### 正式版：systemd（Linux）

`/etc/systemd/system/bidnow-bot.service`：

```ini
[Unit]
Description=BidNow Telegram bot
After=network-online.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/home/youruser/reverse-api-engineer/bidnow-cli
Environment=TELEGRAM_BOT_TOKEN=1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxx
Environment=TELEGRAM_ALLOWED_CHATS=123456789
Environment=BIDNOW_WATCH_INTERVAL=1800
ExecStart=/home/youruser/reverse-api-engineer/bidnow-cli/.venv/bin/bidnow-telegram
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bidnow-bot
journalctl -u bidnow-bot -f      # 看日志
```

> 注意：`Restart=always` 加上「同一 token 只能跑一份」，别在同一台机器上又手动跑一个，否则会 409 抢更新。

### macOS：launchd

```bash
# ~/Library/LaunchAgents/com.bidnow.bot.plist
# ProgramArguments 指向 .venv/bin/bidnow-telegram，加 EnvironmentVariables
launchctl load ~/Library/LaunchAgents/com.bidnow.bot.plist
```

### 关注状态存在哪

`~/.cache/bidnow-cli/watches.json`（可用 `BIDNOW_TG_STATE` 改）。搬家/换机器时把这个文件一起带走，基线就不丢，不会把老房源当新的推一遍。

---

## 8. 可调参数

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | 必填 | BotFather 给的 token |
| `TELEGRAM_ALLOWED_CHATS` | 空（谁都能用） | chat id 白名单，逗号分隔 |
| `BIDNOW_WATCH_INTERVAL` | `1800` | 关注检查间隔（秒），设 `0` 关掉推送 |
| `BIDNOW_TG_DELAY` | `0.3` | 抓 bidnow 的请求间隔（秒），别调太小 |
| `BIDNOW_TG_STATE` | `~/.cache/bidnow-cli/watches.json` | 关注状态文件 |
| `BIDNOW_TG_LOG` | `INFO` | `DEBUG` 可看每次抓取的细节 |

---

## 9. 常见问题

**① bot 完全没反应**

- 进程还在吗：`ps aux | grep bidnow-telegram`
- 日志有没有 `getUpdates failed`：多半是网络到不了 `api.telegram.org`，需要代理
- 配了 `TELEGRAM_ALLOWED_CHATS` 但 id 写错了：临时去掉这个变量再试，确认能用后再加回去

**② `409 Conflict: terminated by other getUpdates request`**

同一个 token 有多份进程在轮询。`pkill -f bidnow-telegram` 后只留一份。

**③ 搜索回「⚠️ 抓取失败」**

bidnow 临时抽风或网络抖动。等一会儿重发；CLI 里可以用 `--delay 1` 放慢确认是不是被限速。

**④ 点 POS 提示「这场拍卖没有 POS 文档」**

不是所有拍卖都有 POS（政府地、招标案常常没有）。用「🕘 历史」看哪一轮有 `📄` 标记。

**⑤ 关注一直不推**

- 关注是按每 2 页（约 24 条）最新列表比对，冷门区域变化本来就慢
- 检查间隔是 30 分钟，刚建的关注要等下一轮
- 看日志有没有 `watch ... failed`
- 想立刻验证：`/watches` 里删掉重建（会重新记基线，但不会丢功能）

**⑥ 想重置所有关注**

```bash
rm ~/.cache/bidnow-cli/watches.json
# 重启 bot
```

**⑦ 换了个 bot token**

改环境变量重启即可；关注状态和 chat id 绑定，新的 bot 需要重新 `/watch`（除非 chat id 不变）。

---

## 10. 使用边界

- 抓的是公开页面，请保持默认请求间隔（0.3–0.4 秒），不要改成 0 并发扫全站
- 站点条款、`robots.txt` 请自行遵守；数据仅作参考，实际以拍卖师公告和 POS 为准
- 成交价是站点公开才有；付费墙后的数据拿不到
- bot 只在内存里缓存搜索结果，不落盘用户名/内容，唯一持久化的是关注快照

---

## 11. 最短路径回顾

```bash
# 1. 装
git clone https://github.com/felixwongyh/reverse-api-engineer.git
cd reverse-api-engineer/bidnow-cli && python3 -m venv .venv && source .venv/bin/activate && pip install -e .

# 2. 验证抓取
bidnow active --keyword "Mont Kiara" --limit 3

# 3. 配 bot（token 来自 @BotFather，chat id 来自 @userinfobot）
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_ALLOWED_CHATS=...
bidnow-telegram --check

# 4. 开跑
bidnow-telegram

# 5. 手机上：发 "Mont Kiara" → 点详情 → 📄 POS；再发 /watch Mont Kiara
```

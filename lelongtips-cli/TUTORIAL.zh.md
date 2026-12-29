# lelongtips-cli 从零到能跑

目标：在自己电脑上跑起 `lelongtips` 命令，再挂一个 Telegram bot，有新盘/降价时手机收到通知。

---

## 0. 前提

- macOS / Linux（Windows 用 WSL）
- Python 3.9 以上
- 有一个 lelongtips 账号（免费账号就够，**不登录看不到真实价格**）

---

## 1. 安装

```bash
cd lelongtips-cli
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
lelongtips lookups
```

看到州属、类型、排序三行输出就成功了。

---

## 2. 拿登录 cookie（关键一步）

不登录的话，卡片价格是 `RM1,42x,xxx` 这种打码状态，地址也只有邮编+地区。

1. 浏览器登录 https://www.lelongtips.com.my
2. 按 `F12` → **Network** 标签
3. 刷新页面，点第一条发往 `www.lelongtips.com.my` 的请求
4. 在 **Request Headers** 里找到 `Cookie:`，把整行值复制出来
5. 存进环境变量：

```bash
export LELONGTIPS_COOKIE='laravel_session=xxxx; XSRF-TOKEN=yyyy; ...'
```

验证：

```bash
lelongtips search --state Selangor -n 3
```

价格是 `RM230,900` 这种完整数字，说明 cookie 生效了。若又变成打码，说明 cookie 过期，重复第 4 步。

> 想让它开机自动带上，把 `export` 那行写进 `~/.bashrc` 或 `~/.zshrc`。

---

## 3. 常用查询

```bash
# 雪兰莪 20 万以内的 Flat
lelongtips search -s Selangor -t Flat --max-price 200000

# 吉隆坡 30–50 万的公寓，按跌幅排序
lelongtips search -s "Kuala Lumpur" -t Condominium --min-price 300000 --max-price 500000 --sort bmv

# 已结束的拍卖（查历史成交氛围）
lelongtips search --status past -s Perak -n 40

# 关键词
lelongtips search -k "Seri Kembangan"

# 导出
lelongtips search -s Selangor --json > selangor.json
lelongtips search -s Selangor --csv > selangor.csv
```

排序可选：`recent`（最新）、`bmv`（跌幅最大）、`price-asc`、`price-desc`、`bu`（建筑面积）、`la`（地皮面积）。

查看单个房源：

```bash
lelongtips show 'https://www.lelongtips.com.my/property/xxxx/Lelong-Auction-Condo'
```

> 注意：详情页必须用**带 token 的链接**，不能用 921696 这种数字 id。

### 3.1 历史轮次（免费也能看）

详情页的「Previous Record(s)」是付费栏位，但同一间房产在**已结束的拍卖**里也有记录，
所以工具用公开搜索结果按地址重建时间线：

```bash
lelongtips history 'https://www.lelongtips.com.my/property/xxxx/Lelong-Auction-Condo'
lelongtips history "Chancellor Condo" --pages 5
```

输出：

```
DATE        PRICE        CHANGE     STATUS    ID
2025-03-12  RM440,000    -          past      881234
2026-08-13  RM216,000    -51%       past      902111
2027-01-05  RM230,900    +7%        upcoming  921696
```

`--pages` 控制每种状态翻几页（每页 12 条），越大越全也越慢。

---

## 4. 建 Telegram bot

### 4.1 拿 token

1. Telegram 搜 `@BotFather`
2. `/newbot` → 起名字 → 拿到 `123456:ABC-DEF...`
3. 记下来

### 4.2 拿 chat id

1. 给自己的 bot 发一句话
2. 浏览器打开 `https://api.telegram.org/bot<TOKEN>/getUpdates`
3. 找 `"chat":{"id":123456789`，这个数字就是 chat id

### 4.3 跑起来

```bash
export TELEGRAM_BOT_TOKEN='123456:ABC-DEF...'
export LELONGTIPS_COOKIE='laravel_session=...'
lelongtips-telegram
```

看到 `bot @yourbot ready · 0 watches` 就好了。

### 4.4 在 Telegram 里用

- 直接发关键词：`Ampang` → 出结果列表
- `/filter` → 点按钮选州属、类型、价格、排序 → 「🔍 开始搜索」
- 点某一条 → 详情卡（价格、上次成交价、降幅、面积、地契）
- `/watch state=Selangor max=300000` → 关注这组条件
- `/watches` → 看关注列表；`/unwatch ab12` → 删

关注之后，bot 每 30 分钟查一次（`LELONGTIPS_POLL_SECONDS=1800` 可改），有新上架、降价、改期会主动推给你。

---

## 5. 开机自启（Linux）

```bash
sudo tee /etc/systemd/system/lelongtips-bot.service > /dev/null <<'EOF'
[Unit]
Description=LelongTips Telegram bot
After=network-online.target

[Service]
User=YOUR_USER
WorkingDirectory=/home/YOUR_USER/lelongtips-cli
Environment=TELEGRAM_BOT_TOKEN=123456:ABC-DEF
Environment=LELONGTIPS_COOKIE=laravel_session=...
ExecStart=/home/YOUR_USER/lelongtips-cli/.venv/bin/lelongtips-telegram
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl enable --now lelongtips-bot
journalctl -u lelongtips-bot -f
```

macOS 用 `launchd`，把同样的环境变量写进 plist 即可。

---

## 6. 会遇到的问题

**价格又是打码的**
cookie 过期了。重新复制一遍 `Cookie` 请求头。

**详情页提示 "listing ids alone cannot open a detail page"**
要用搜索结果里带 token 的完整链接，数字 id 打不开详情页。

**某些字段显示 "Locked"**
原告、拍卖官、拍卖地点、律师、被告这几项是付费会员才能看，工具不会绕。

**POS / Proclamation 下载不了**
站点不提供直链，只能点「Request E-POS」填表申请。工具不会替你提交表单。

**搜索结果总数不准**
站点本身不显示总数，工具是按分页最后一页推算的（约 `页数 × 12`），只作参考。

**被 Cloudflare 挡（403）**
站点对数据中心 IP 和 AI 抓取有拦截。用家里的网络跑，别放服务器上高频跑，客户端默认每次请求间隔 0.4 秒。

**历史成交价只有一条**
站点详情页只展示最近一次 past auction price。用 `lelongtips history <地址或链接>` 从公开搜索结果重建时间线；
付费账号的「Previous Record(s)」表格是站内功能，工具不解析未授权的数据。

# bidnow-cli

从命令行查询 [BidNow.my](https://www.bidnow.my) 的拍卖房产：在售拍卖（Auction Details）和已结束拍卖的历史成交记录（Past Auction Transactions）。

零第三方依赖，只用 Python 标准库。

## 安装

```bash
cd bidnow-cli
python3 -m pip install -e .
bidnow --help
```

不想安装也可以直接跑：

```bash
PYTHONPATH=src python3 -m bidnow_cli --help
```

## 命令

### 1. 在售拍卖列表

```bash
bidnow active                                  # 最新挂出的拍卖
bidnow active --keyword "Mont Kiara"
bidnow active --state Selangor --type "Flat House"
bidnow active --max-price 300000 --sort price-asc
bidnow active --auction-date 2027-01-04 --limit 20
```

### 2. 已结束 / 过期拍卖（含成交价）

```bash
bidnow past --state Penang --limit 20
bidnow past --min-price 200000 --max-price 400000 --sort date-desc
bidnow past --auction-date 2024-11-15 --json > results.json
```

过期列表数据量很大（13 万+ 条），建议配 `--limit` / `--pages` 使用。

### 3. 单个拍卖详情 + 历史拍卖记录

```bash
bidnow show 295976                                   # 用拍卖 ID
bidnow show <auction-property-url>                   # 用详情页 URL
bidnow show <slug>/<id>
bidnow history 295976                                # 只看 Past Auction Transactions
```

`show` 输出示例：

```
Auction #295976   reference MLC26120159

Property
  Title        1st Floor, Block A, Residensi Seri Serindit, ...
  Address      No. A-01-17, 1st Floor, Block A, ...
  Type         Condominium / SOHO House / Apartment | State: Melaka | Tenure: -
  Size         885 Sq.ft built-up | land -
  Market value RM 240,000 | Restriction: No Info

Auction
  Date         2027-01-04 11:00 AM
  Venue        www.eszamauctioneer.com
  Auctioneer   Eszam Auctioneer Sdn Bhd ...
  Bank         Hong Leong Bank Berhad
  Lawyer       Thomas Ong Leong & Associates ...
  Defendant    Wong Sok Quan
  Reserve      RM 240,000  (BMV 0%)
  Deposit      10%
  Type         Bank Auction / LACA

Past auction transactions (5)
   DATE        TIME      REFERENCE    RESERVE (RM)  SOLD (RM)  BMV %  VENUE
→  2027-01-04  11:00 AM  MLC26120159  240,000       -          0      www.eszamauctioneer.com
   2026-08-13  11:00 AM  MLC26080037  216,000       -          10     www.eszamauctioneer.com
   ...
```

`→` 标记当前这次拍卖，其余是同一房产此前的拍卖轮次（保留价 / 成交价 / BMV）。

### 4. 下载 POS（Proclamation of Sale）

```bash
bidnow pos 295974                          # 下到当前目录
bidnow pos 295974 -o ./pos                 # 指定目录
bidnow pos 295974 --all                    # 连同该房产历次拍卖的 POS 一起下
bidnow active --state Melaka --limit 10 --download-pos ./pos   # 列表批量下载
bidnow past --state Penang --limit 20 --download-pos ./pos
```

POS 文件直接挂在静态路径上，匿名可下（`https://www.bidnow.my/` + `pos_file_path`），文件名形如 `POS_KL26120582_295974.pdf`（reference + 拍卖 ID）。已存在且非空的文件默认跳过，`--force` 覆盖。

`show` / `history` 输出里的 `POS` 列会标出哪次拍卖有 POS 可下：

```
   DATE        TIME      REFERENCE   RESERVE (RM)  SOLD (RM)  BMV %  POS  VENUE
→  2027-01-11  12:00 PM  KL26120582  518,000       -          31     PDF  www.leongauctioneer.com
   2026-12-23  12:30 PM  KL26120380  575,000       -          23     PDF  www.eszamauctioneer.com
   2026-11-26  10:30 AM  KL26110321  750,000       -          0      -    NCM
```

注意：不是每场拍卖都有 POS（政府地/招标等常常没有），没有时命令返回 1 并提示。另有 `enotice_file_path` / `eflyer_file_path`（电子通告、传单），`show` 会给出链接，字段为 `enotice_url` / `eflyer_url`。

### 5. Telegram 机器人

> 真机从零上手的完整步骤（建 bot、拿 chat id、手机操作、systemd 常驻、排错）见 **[TUTORIAL.zh.md](TUTORIAL.zh.md)**，常用筛选/关注组合见 **[PRESETS.zh.md](PRESETS.zh.md)**。

不用装任何 TG 库，用标准库实现 Bot API（长轮询 + inline keyboard + 文件上传），跟 CLI 共用同一套抓取逻辑。

```bash
# 1) 找 @BotFather 建 bot，拿到 token
export TELEGRAM_BOT_TOKEN=123456:ABC...
bidnow-telegram --check        # 确认 token 有效，打印 @username
bidnow-telegram                # 启动长轮询
```

后台常驻（不需要公网 IP / webhook）：

```bash
nohup bidnow-telegram > bidnow-bot.log 2>&1 &
```

在 Telegram 里：

| 操作 | 效果 |
|---|---|
| 直接发 `Mont Kiara` | 按关键词搜在售拍卖 |
| `/active [关键词]` | 在售拍卖列表 |
| `/past [关键词]` | 已结束拍卖（含成交价） |
| `/filter` | 州属 / 房产类型 / 价格区间 / 排序，按钮点选 |
| 点列表里的编号按钮 | 打开该拍卖详情 |
| 详情页 `📄 POS PDF` | 把 POS 以 PDF 文件发到聊天里 |
| 详情页 `🕘 历史` | 该房产历次拍卖的保留价 / 成交价 / BMV |
| 详情页 `🔗 打开网页` | 打开 bidnow 原页面 |
| `/watch Mont Kiara` | 关注这个关键词，有新上架 / 降价 / 改期就推送 |
| `/watch state=Selangor type=Flat House max=300000` | 行内写清条件，不受 /filter 档位限制 |
| `/watch`（先设好筛选） | 关注当前筛选条件，如「Selangor · ≤RM300k」 |
| `/watches` | 我的关注列表，带删除按钮 |
| `/unwatch <id>` / `/unwatch all` | 取消关注 |
| `/show 295974` | 不看列表直接查详情 |
| `/history 295974` | 该房产历次轮次 + 流拍/最低价统计 |
| `/pos 295974` | 直接要 POS |

列表每页 5 条，翻页复用已抓取的页面（搜索结果在内存缓存 15 分钟）；点开详情后可以「返回列表」回到原来的位置。

**关注推送**：第一次 `/watch` 只记基线（告诉你当前匹配多少条），之后每轮检查（默认 30 分钟）只推变化：

- 🆕 新上架 — 新的拍卖 ID
- 🔻 降价 — 同一房产重新挂出、保留价更低（bidnow 流拍后通常是换新拍卖 ID 再挂，所以按 `property.id` 串联历史价格判断，不会漏）
- 📅 改期 — 同一场拍卖的日期变动

推送里每条都带「第 N 次拍卖」（从该房产的历史记录推算），可以直接点按钮进详情、下 POS。关注状态存在 `~/.cache/bidnow-cli/watches.json`，重启 bot 不丢。

| 环境变量 | 说明 |
|---|---|
| `TELEGRAM_BOT_TOKEN` | 必填，@BotFather 给的 token |
| `TELEGRAM_ALLOWED_CHATS` | 可选，逗号分隔的 chat id 白名单（私用 bot 建议设置） |
| `BIDNOW_TG_DELAY` | 抓 bidnow 的请求间隔，默认 `0.3` 秒 |
| `BIDNOW_WATCH_INTERVAL` | 关注检查间隔（秒），默认 `1800`；设为 `0` 关闭推送 |
| `BIDNOW_TG_STATE` | 关注状态文件，默认 `~/.cache/bidnow-cli/watches.json` |
| `BIDNOW_TG_LOG` | 日志级别，默认 `INFO` |

bot 不落盘、不存用户数据，搜索上下文只在内存里；需要更严的权限就把 bot 设为私有并配白名单。

### 6. 可用的筛选值

```bash
bidnow lookups          # 州属、房产类型、拍卖类型、排序方式
```

### 常用参数

| 参数 | 说明 |
|---|---|
| `--keyword` | 按地点或房产名搜索，如 `"Mont Kiara"` |
| `--state` | 州属名称，如 `Selangor` |
| `--type` | 房产类型，如 `"Condominium / SOHO House / Apartment"` |
| `--min-price` / `--max-price` | 保留价区间（RM） |
| `--auction-date` | 拍卖日期 `YYYY-MM-DD` |
| `--auction-type` | `LACA` / `Non-LACA` / `JomBid` / `TENDER CASE` |
| `--sort` | `new` / `date-asc` / `date-desc` / `price-asc` / `price-desc` / `bmv-asc` / `bmv-desc` |
| `--limit` / `--pages` | 抓多少条 / 抓多少页 |
| `--download-pos DIR` | 把每条结果的 POS PDF 下到 DIR |
| `--json` / `--csv` | 机器可读输出 |
| `--delay` | 请求间隔秒数，默认 0.4 |
| `--cookie` | 可选 Cookie（默认读 `BIDNOW_COOKIE` 环境变量） |

## 数据来源

站点是 Laravel + Vue，列表和详情数据都以 JSON 直接内嵌在 HTML 的 `var aps = {...}` / `var ap = {...}` / `var property = {...}` 里：

| 数据 | 地址 |
|---|---|
| 在售拍卖 | `https://www.bidnow.my/properties/auction?page=N` |
| 过期拍卖 | `https://www.bidnow.my/properties/auction-result?listing=expired&page=N` |
| 拍卖详情 + 历史记录 | `https://www.bidnow.my/auction-property/<slug>/<id>` |
| 州属 / 类型字典 | `https://www.bidnow.my/select2/auction_property/{state,property_type}` |
| POS / 通告 / 传单 | `https://www.bidnow.my/<pos_file_path>`（路径在详情 JSON 里） |

因此不需要登录、不需要浏览器，也不需要解析 DOM。CLI 只做三件事：取 HTML → 用括号配对取出内嵌 JSON → 规范化字段。

说明：

- 页面把「完整地址、成交价」等内容在 UI 上做了登录/付费墙，但 JSON 里有时仍有值（例如已公开的成交价），CLI 会照实输出；拿不到时为 `-`。
- 详情页同一房产的历次拍卖记录来自 `property.aps`，字段包含 `reserved_price`、`auction_result_price`、`bmv_percent`、`auction_venue`、`pos_file_path` 等，所以历次 POS 也能一起下。
- 前端把 POS 下载按钮包在 `if (user)` 里，但文件本身没有鉴权，直接 GET 即可。
- 州属/房产类型字典缓存在 `~/.cache/bidnow-cli/lookups.json`（7 天），可用 `--refresh-lookups` 强制刷新，或设置 `BIDNOW_CACHE_DIR` 改位置。

## 开发

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

结构：

```
src/bidnow_cli/http.py    请求层（UA、gzip、重试、限速、二进制下载）
src/bidnow_cli/parse.py   从 HTML 里提取内嵌 JSON
src/bidnow_cli/client.py  列表/详情抓取与字段规范化
src/bidnow_cli/cli.py     命令行与输出格式
src/bidnow_cli/tg/api.py  Telegram Bot API（getUpdates / sendMessage / sendDocument）
src/bidnow_cli/tg/ui.py   消息文本与 inline keyboard
src/bidnow_cli/tg/store.py 搜索会话缓存（分页不重复抓）
src/bidnow_cli/tg/watch.py 关注订阅、快照 diff、状态持久化
src/bidnow_cli/tg/bot.py  命令与按钮的分发逻辑
```

## 注意

- 请遵守站点条款与 `robots.txt`，保持默认的请求间隔，不要高频抓取。
- 数据仅作参考，实际以律师/拍卖师与 POS（Proclamation of Sale）为准。
- 页面结构变化时，`js_var()` 找不到变量会直接报错，调整 `parse.py`/`client.py` 即可。

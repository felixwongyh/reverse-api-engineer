# Telegram 机器人从零上手

这份教程假设你只有一台能联网的 Linux/macOS 机器，没装过 Telegram 库，也没有公网 IP。
全程用标准库长轮询，不需要 webhook、不需要域名、不需要开端口。

---

## 1. 建一个 bot，拿到 token

1. Telegram 里搜 **@BotFather**，发 `/newbot`。
2. 给它起一个显示名（随便，例如 `Auction Network 助手`）。
3. 再起一个用户名，必须以 `bot` 结尾，例如 `myauctionnet_bot`，被占用就换一个。
4. BotFather 回一串 token，形如：

   ```
   7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   ```

   这串就是 `TELEGRAM_BOT_TOKEN`，别贴到公开地方。

可选但推荐：在 BotFather 里发 `/setcommands`，把命令菜单填上，手机里会有提示：

```
search - 搜索在售拍卖
filter - 设置筛选
fairs - 拍卖会列表
fair - 某场拍卖会
calendar - 拍卖会日历
show - 房产详情
history - 历次拍卖
watch - 关注条件
watches - 我的关注
unwatch - 删除关注
```

---

## 2. 在本机跑起来

```bash
cd auctionnetwork-cli
python3 -m pip install -e .          # 或者 PYTHONPATH=src 直接跑

export TELEGRAM_BOT_TOKEN=7123456789:AAHxxxxxxxx
auction-telegram --check             # 打印 ok: @myauctionnet_bot (id 71...) 就算通了
auction-telegram                     # 前台跑，Ctrl-C 退出
```

`--check` 只调一次 `getMe`，不会开始收消息；token 写错会直接报 `Unauthorized`。

---

## 3. 拿到自己的 chat id（建议配白名单）

不配白名单也能用，但任何人只要知道你的 bot 用户名都能查。私用建议锁死。

1. 在 Telegram 里给 bot 发一句 `/start`。
2. 在机器上取最近一条 update：

```bash
curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getUpdates" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print([m["message"]["chat"]["id"] for m in d["result"] if "message" in m])'
```

3. 把 id 写进环境变量再启动：

```bash
export TELEGRAM_ALLOWED_CHATS=123456789        # 多个用逗号分隔
auction-telegram
```

不在白名单里的会话只会收到一句「未授权的会话。」，不会触发抓取。

---

## 4. 日常怎么用

| 你想做的事 | 发什么 |
|---|---|
| 找某个小区的拍卖房 | 直接把小区名/地名发过去，如 `Mont Kiara` |
| 用编号查 | `227984` |
| 限定州属 + 类别 + 价格 | `/filter` 里点选，再点「✅ 查看结果」 |
| 一句话写清条件 | `/watch state=Selangor type=Terrace max=300000` |
| 看这个月有哪些拍卖会 | `/fairs` 或 `/fairs 2027-01` |
| 哪天有拍卖会 | `/calendar 2027-01` |
| 某场拍卖会的房产和传单 | `/fairs` → 点那场 |
| 看银行、拍卖官、地点、律师 | `/show 227984` → 详情页（匿名时这些行显示 🔒 会员专享） |
| 下载 POS 等文件 | 详情页 `📄 文件`（有会员 Cookie 才有内容） |
| 找某家拍卖行的原始资料 | 详情页各「核对」按钮：`🏛 Ehsan` / `🔨 Rajan` / `⚡ Vision` / `📋 Leong` / `🏟 Arena` / `📜 Heritage` / `🏷 Palma` |
| 要 Palma 的 POS 原件 | `🏷 Palma 核对` → 点 `📄 POS`，PDF 直接发过来 |
| 要 Property Auction House 的 POS 原件 | `🏠 PAH 核对` → 点 `📄 POS`，PDF 直接发过来 |
| 想知道这套房在 Praise Million 的哪一场 | `🔔 Praise 核对` → 场次参考号（银行+日期+时间）、本场套数、场地 |
| 想拿 Praise Million 那场的 POS / 资料 | 同一页的 `📄 COS <银行>`（Conditions of Sale 链接）和 `📄 Lot 明细`（会员页，要你自己的 Praise Cookie） |
| 想看 Ng Chan Mau 自家的储备价、有没有降过价 | `🏦 NCM 核对` → 他家卡片上的储备价 / 原价 / 面积 / 有没有 POS，命中后还会读详情页补定金、场地、房/卫 |
| 关掉某个关注 | `/watches` → 点「🗑 删除」 |

几个注意点：

- **类别名要用站点的写法**。`type=Terrace` 会被模糊匹配到 `Terrace / Link / Townhouse`；写 `type=Terrace House` 也能匹配，但 `type=Link House` 找不到。
- **价格写数字**：`max=300000`。写成 `max=RM300,000` 也行，`RM` 和逗号会被去掉。
- **带空格的文字值不用引号**，会一直读到下一个 `key=value`：`/watch type=Terrace / Link / Townhouse max=300000`。
- 详情页的「完整拍卖资料」和文件是网站会员功能，bot 里会显示 `🔒 ... 会员专享`，点「打开网页」到站点看。
- **核对按钮只是换一个公开来源看同一套房**，不是解锁会员内容。每家拍卖行公开到什么程度不一样：Arena / Palma / Rajan / Vision 的 POS 是公开文件（点了直接发 PDF），Leong 要填申请表，Heritage 的 POS 被它自己的 robots.txt 挡着（只给链接）。
- **Praise Million：能读的只有三块**。`/properties`、`/events/<id>`、`/*.pdf` 在 robots.txt 的 `Disallow` 里（还有 `Crawl-delay: 10`），所以工具只碰：`/events`（场次）、`/legal-owners/cos`（每家银行的 Conditions of Sale 链接）、`/auctions/<id>`（lot 明细——robots 允许，但站方对游客 `302` 到 `/login`，所以要你先 `auction praise login` 或在 bot 里点 `🔑 提交 Praise Cookie`，工具不登录、不绕）。**PDF 一概不下载**，只给你链接，点开自己下。
- **过期房源 / 成交记录**：站方 `Expired Listing`、`Transacted Sales` 是 Gold 起且服务端按会员过滤（匿名 `status=expired` 返回 0 条），所以 CLI 不绕墙，改成自己攒：`auction archive scan` 走 `sitemap.xml` 的公开页面，记下每套房 `Active / Sold / Called Off / 已下架(404)`，`archive ls` / bot `/sold` 查询。只有储备价，没有成交价（那个只在 Gold 会员页面上）。
- **AuctionNetwork 主站会员（Silver 起）**：`auction login`（或 bot 里 `/login`）导入一次你自己的会话，`show` 的会员字段和 `docs` 的 POS 就都能拿到；不想交 Cookie 就用手动另存的页面走 `auction show --html`。工具不代登录。
- **Ng Chan Mau 只到卡片层**：他们的 `robots.txt` 对普通客户端是 `Allow: /`，但整站套着 Cloudflare WAF，从机房网络请求会拿到 `403 Sorry, you have been blocked`（本项目不绕）。所以 `🏦 NCM 核对` 给卡片上的储备价、原价（降价）、面积、`Auc Doc` 有没有 POS，命中后再读详情页补定金、拍卖场地、房/卫（银行/借款人是会员字段：在线抓取只显示 `🔒`；你在自己浏览器里登录后另存的页面默认就会读出银行/借款人/参考号/门牌号；想在线跑就先 `auction ncm login` 导入一次你自己的会话 Cookie，之后自动带上，工具不代登录；不想开终端也行：在 bot 里发 `/ncm login`，按提示把 `Cookie:` 那一行（或 `cookies.txt` 文件）发给它，存好后 bot 会删掉那条消息，`/ncm session` 只看掩码，`/ncm logout` 删掉）；被封的网络可以用 `auction ncm list --html 页面.html` 离线解析你存下来的页面。
- **不想一家家点就用 `auction cross <id>`**：一次问完 10 家，出一张表；带 `?` 的是只共享邮区的弱命中（比如同一邮区里另一个楼盘），`--strict` 会直接丢掉。一家被 WAF 挡只影响那一行。
- **PAH 只列还在筹备中的场次**：eBid 的公开接口没有历史，场次一跑完 lot 就消失；要看历次请回 AuctionNetwork 的 `🕘 历史拍卖`。
- Palma 的筛选值要写站点的原话（`--type "Link House / Townhouse / Terrace House"`），写错会被站点静默忽略，所以 CLI 先查 `auction palma lookups` 的字典，写错直接报错。

---

## 5. 后台常驻

临时：

```bash
nohup auction-telegram > auction-bot.log 2>&1 &
tail -f auction-bot.log
```

systemd（推荐，开机自启、崩了自动重拉）：

```ini
# /etc/systemd/system/auction-bot.service
[Unit]
Description=Auction Network Telegram bot
After=network-online.target

[Service]
Environment=TELEGRAM_BOT_TOKEN=7123456789:AAHxxxxxxxx
Environment=TELEGRAM_ALLOWED_CHATS=123456789
Environment=AUCTIONNETWORK_WATCH_INTERVAL=1800
ExecStart=/usr/local/bin/auction-telegram
Restart=always
RestartSec=5
User=youruser

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now auction-bot
journalctl -u auction-bot -f
```

`auction-telegram` 的路径用 `which auction-telegram` 查；用 `PYTHONPATH=src` 跑的话就把 `ExecStart` 写成
`/usr/bin/python3 -m auctionnetwork_cli.tg.bot`，并加 `WorkingDirectory`。

---

## 6. 环境变量一览

| 变量 | 默认 | 说明 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | 无（必填） | BotFather 给的 token |
| `TELEGRAM_ALLOWED_CHATS` | 空（不限制） | chat id 白名单，逗号分隔 |
| `AUCTIONNETWORK_TG_DELAY` | `0.3` | 抓站点请求间隔（秒） |
| `AUCTIONNETWORK_WATCH_INTERVAL` | `1800` | 关注检查间隔（秒），`0` = 关推送 |
| `AUCTIONNETWORK_TG_STATE` | `~/.cache/auctionnetwork-cli/watches.json` | 关注状态文件 |
| `AUCTIONNETWORK_CACHE_DIR` | `~/.cache/auctionnetwork-cli` | 州属/类别字典缓存 |
| `AUCTIONNETWORK_COOKIE` | 空 | 可选，会员 Cookie（CLI 和 bot 都会带上） |
| `AUCTIONNETWORK_TG_LOG` | `INFO` | 日志级别 |

---

## 7. 常见问题

**`error: set TELEGRAM_BOT_TOKEN`**
没导出环境变量，或者 `export` 写在了另一个 shell 里。systemd 里要用 `Environment=`。

**`Unauthorized` / 401**
token 被 BotFather 重置了（`/revoke`）或者复制时带了空格。

**`Conflict: terminated by other getUpdates request`**
同一个 token 有两个进程在轮询。`ps aux | grep auction-telegram` 找出多余的，kill 掉指定 PID。

**`抓取失败: ... timed out`**
站点慢或网络抖动。重发一次；批量场景把 `AUCTIONNETWORK_TG_DELAY` 调到 `0.8`。

**点了旧消息里的按钮，提示「这个按钮已过期」**
搜索分页缓存在内存 15 分钟，重启 bot 后按钮里的短 token 也会失效。重新搜一次即可。

**照片/传单发不出去**
bot 是把 `https://www.auctionnetwork.com.my/storage/...` 的 URL 交给 Telegram 去拉取。如果 Telegram 的服务器拉不到（站点临时抖动），会报一次失败；重试即可。传单是 jpg，走的是 `sendDocument`，保留原图。

**只看得到日期，看不到历次保留价**
历次保留价在网站上就是 Premium 会员专享，匿名的 `<dd>` 里只有升级链接。bot 不会绕过付费墙。

**为什么详情里没有银行、拍卖官、地点？**
`Full Auction Info` 整块在匿名页面上只渲染「Upgrade membership to view」，bot 会把它显示成 `🔒 银行、拍卖官、场地、借款人、律师、描述为会员专享`。拍卖会（`/fairs`）里的场地/拍卖官/银行是公开的，可以用那个对照。

**不用会员，能不能从别处补出银行/拍卖官？**
能补一部分，两条路：

1. `auction fair-for 227984` — 去拍卖会页面反查这套房产属于哪场，给出该场的拍卖官、银行、场地。每场只列十来套，命中率有限，没命中会直接说 `not listed in any indexed fair`。
2. `auction ehsan match 227984` — 拿地址去 Ehsan 拍卖行的公开清单里模糊匹配，命中就能看到银行、借款人、储备价、日期时间、场地（Ehsan 详情页是公开的）。`auction ehsan show MBBT3075` 单看一套，`auction ehsan list --source maybank` 按银行翻。bot 里点详情页的 `🏛 Ehsan 核对` 按钮即可。
3. `auction arena match 227984` — Arena 的字段最全：银行、律师行、储备价、市场价，**POS 也是公开的**（`/pos-pdf?...&watermark=true`，PDF 里写着借款人姓名和 NRIC），`auction arena pos <lot> -o ./pos` 直接存（`--link` 只打印链接）。`auction arena list --addr "Residensi Encorp"` 的地址筛选是真能用的。
4. `auction leong match 227984` — Leong 的详情页会跳去 POS 申请表（他们的 POS 不公开），但清单里公开了储备价、建筑面积、Lot 号和**银行编号**（如 `LA26/773/MBBisl-Houzkey` = Maybank Islamic 的 Houzkey 计划）。`auction leong auctions` 还能看到他们的拍卖日程。
5. `auction vision match 227984` — Vision Skybidz（Johor 为主）的详情页字段很全：银行、借款人、律师行、押金、地契限制，POS 也是按钮直链 PDF，`auction vision pos 3134 -o ./pos` 存下来。它的站内搜索能用（州 / 类型 / 日期 / 价格 / 关键词），所以命中率比 Rajan 高；bot 里是 `⚡ Vision 核对` 按钮，再点 `📄 POS` 会发 PDF。
6. `auction rajan match 227984` — 同样按地址反查 Rajan 拍卖行。Rajan 的详情页最全：银行、借款人、押金、场地，**还直接给 POS 的 PDF**，`auction rajan pos 3919 -o ./pos` 就能存下来；bot 里点 `🔨 Rajan 核对`，再点 `📄 POS` 会直接把 PDF 发到聊天里。注意 Rajan 的站内搜索是坏的（`keyword=` 被忽略），所以只能索引首页/在售/已结束三页，没命中就按提示去官网手查 id。

7. `auction heritage match 227984` — Heritage Auctioneers 把页面分成两套：首页「Upcoming Auction Property」那 8 条是本轮在拍的 lot，详情页有完整的 `Auction Details`（银行、借款人、拍卖类型、日期时间、场地、律师行、订金、Reference No.，还有 POS 直链）；`menu=list` 那 700 页是存档，只有地址、类型、面积、年限、储备价。所以 `heritage match` 会先把在售的 8 条拿来比对，再去存档清单的地址框搜（整句带标点常返回 0，会退化成两个最长词 + 镇名逐个试），最后逐条抓详情页用完整地址打分，街道名必须一致才算命中。`auction heritage upcoming` 直接列本轮；`auction heritage show <id>` 看单条（id 是加密串，带 `/` 和 `+`，要加引号）。POS 落在 `/assets/uploads/pos/`，他们 robots.txt 明确 `Disallow: /assets/*`，所以 `heritage pos` 只打印链接、bot 里也是链接按钮，不代下载。

**我有会员账号，bot 能看全吗？**
CLI 侧可以：`export AUCTIONNETWORK_COOKIE='laravel_session=...'` 后用 `auction show` / `auction docs`，解析器会读出 `dd` 里的真实值和 `/storage/...` 文件链接。bot 也会读 `AUCTIONNETWORK_COOKIE`，配上后点 `📄 文件` 就能收到 POS。

**会不会很难维护？**
页面结构一变，解析会拿到空字段（或者直接 `NotFound`）。`tests/fixtures/` 里存了截下来的真实页面，改 `client.py` 的正则后跑
`PYTHONPATH=src python3 -m unittest discover -s tests -v` 就能离线确认。

---

## 8. 使用建议

- 私有 bot + 白名单，别拉进大群。
- 默认 30 分钟检查一次关注已经够用；把间隔压到几分钟对站点不友好，也容易触发限流。
- 机器人只做「发现与提醒」，真正的竞拍决策请以拍卖官公告和 POS 文件为准。

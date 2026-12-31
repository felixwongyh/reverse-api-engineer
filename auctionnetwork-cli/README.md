# auctionnetwork-cli

从命令行查询 [AuctionNetwork.com.my](https://www.auctionnetwork.com.my) 的拍卖房产、拍卖会（auction fair）日程与传单：搜索在售拍卖、看单个房产详情（含银行/拍卖官/地点/借款人/律师/描述）、历次拍卖记录、按月份列出拍卖会、批量下载照片、传单和 POS 类文件。

零第三方依赖，只用 Python 标准库。

## 安装

```bash
cd auctionnetwork-cli
python3 -m pip install -e .
auction --help
```

不想安装也可以直接跑：

```bash
PYTHONPATH=src python3 -m auctionnetwork_cli --help
```

## 命令

### 1. 搜索在售拍卖

```bash
auction search                                      # 默认：按拍卖日期排序，共 3,500+ 条
auction search --keyword "Mont Kiara"
auction search --state Selangor --category "Terrace / Link / Townhouse" --max-price 300000
auction search --min-price 200000 --max-price 400000 --sort price-asc --limit 20
auction search --state Penang --pages 3 --csv > penang.csv
auction search --fair 270111-rajanmbb               # 某场拍卖会的房产
```

输出示例：

```
DATE        TIME  RESERVE (RM)  TYPE                      TENURE    STATE     ADDRESS
----------  ----  ------------  ------------------------  --------  --------  ------------------------------------------------
2027-01-18  -     40,000        Flat                      Freehold  Selangor  Jalan RP 5, Taman Rawang Perdana, 48000 Rawang
2027-01-07  -     48,000        Low Cost Apartment        -         Selangor  Apartment Kemuning, Taman Bunga Raya, 48300 Rawang
```

列表页只有 12 条/页，卡片上能看到的字段是：拍卖日期、保留价、房产小类（subtype）、地契（tenure）、地址（州属从地址末尾推断）。拍卖时间、类别、房号等要进详情页才有。

### 2. 单个房产详情 + 历次拍卖

```bash
auction show 227984                                  # 用房产编号
auction show <详情页 URL>
auction show dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1
auction history 227984                               # 只看 Previous Auctions
auction photos 227984 -o ./photos                     # 下载房产照片（有就下）
```

`show` 输出示例：

```
Property #227984

  Address      Dataran Setia 5, Taman Bemban Setia, 31000 Batu Gajah, Perak
  Type         Single Storey Terrace House (Terrace / Link / Townhouse)
  State        Perak | Tenure: Leasehold
  Size         1,399 sq. ft. land | built-up -
  Restriction  -

  Reserve      RM 228,000
  Auction      28th January 2027 (Thurs), 11.00AM (2027-01-28 11:00)
  Listing      Auction / Active
  Photos       0
  Link         https://www.auctionnetwork.com.my/properties/dataran-setia-5-...

Full auction info
  Plaintiff    (members only)
  Auctioneer   (members only)
  Venue        (members only)
  Time         (members only)
  Borrower     (members only)
  Solicitor    (members only)
  Description  (members only)
  Documents    Other Document (members only)

Previous auctions (1)
DATE        RESERVE (RM)
----------  ------------
2026-08-18  -
(previous reserve prices are members-only on the site)
```

`Previous Auctions` 是同一房产此前的拍卖轮次——流拍后重新挂出，网站会在同一页追加一行。历次保留价在页面上是会员墙（Premium members only），匿名只看得到日期。

`Full auction info` 是详情页第二块（`PLAINTIFF / ASSIGNEE`、`Auctioneer`、`Auction Venue`、`Auction Time`、`Borrower`、`Solicitor`、`Description`），匿名访问时这里渲染的是「Upgrade membership to view」链接，所以逐个字段打印 `(members only)`；右侧栏的文件按钮同理。想看真实值就带上自己的会员 Cookie（见下一节），解析器会原样读出 `dd` 里的内容，不需要改代码。

### 3. 下载文件（POS / 其他文件）

```bash
auction docs 227984                 # 下到当前目录
auction docs 227984 -o ./docs       # 指定目录
auction docs 227984 --json          # 机器可读
```

详情页右侧栏的 `doc-actions` 里是文件按钮（`POS`、`Other Document` 等）。匿名访问时按钮是 `<button data-gated-doc>`，点了只会弹「Please upgrade membership to download」，`docs` 会直接报：

```
error: documents are members-only on the site (Other Document)
```

带上会员 Cookie 后，按钮变成 `/storage/...` 的下载链接，`docs` 就会真正下载，文件名是 `<slug>-<download 文件名>`（没有后缀时按 URL 补 `.pdf`）。`show` 里的 `Documents` 行会列出所有文件。

```bash
export AUCTIONNETWORK_COOKIE='laravel_session=...; XSRF-TOKEN=...'
auction docs 227984 -o ./docs       # 用你自己账号的 Cookie
```

#### 一次性导入会员会话（AuctionNetwork 主站）

和 NCM 一样：工具**不替你登录**，你在浏览器登录一次，把会话交进来，之后所有 `show / docs / search` 自动带上。

```bash
auction login                        # 本机有 Firefox 且已登录 → 直接读，什么都不用粘
auction login --firefox <cookies.sqlite>  # 指定 profile 文件
auction login                        # 没有 Firefox → 提示粘贴（F12 → 右键请求 → Copy as cURL 整段，或 Cookie: 那一行）
auction login --file cookies.txt      # 插件导出的 Netscape 格式
auction session                       # 看存了什么（只显示前 4 位）
auction logout                        # 删掉
```

- 存在 `~/.config/auctionnetwork/cookie`（`0600`，`$AUCTIONNETWORK_AN_COOKIE_FILE` / `$XDG_CONFIG_HOME` 可改），不在仓库里、不打印完整值。
- 优先级：`--cookie` > `$AUCTIONNETWORK_COOKIE` > 本地文件。所以要临时换账号，`AUCTIONNETWORK_COOKIE=... auction show 227984` 就行。
- 存了但页面还是会员墙：`show` 会在 stderr 提醒「Cookie 可能已过期」，`docs` 报 members-only 时也会补一句。
- Telegram 里同样能导：`/login`（见下）、`/sync`、`/session`、`/logout`。
- 为什么不能「发个链接给我、我登录、你自动抓」：Cookie 是在**你的浏览器**里生成的，bot 在另一台机器上看不到；想让它看到只有两条路 —— 在你电脑上跑（就是现在的 `/sync`），或者做一个代理去截登录请求，那是钓鱼站的做法，也过不了 Cloudflare，本项目不做。
- 粘贴不用那么麻烦：DevTools 右键请求 → **Copy as cURL** 整段发过来就行（`-H 'Cookie: …'`、`curl -b '…'` 都认），`Cookie: Cookie: …` 这种重复前缀也认。

**Silver 就够。** 他们的档位是 Silver（90 天 RM180）/ Gold（1 年 RM480）/ Platinum（2 年 RM900）；Silver 已包含 **Full Auction Particular**（银行、拍卖官、场地、借款人、律师、描述）和 **E-POS**（就是 `auction docs` 下载的那份 PDF），还有 Advance Search、Upcoming Auction、Private Auction、Auction Flyer。只有 Gold 以上才多出 **Expired Listing** 和 **Transacted Sales** —— 这两样本项目没有做，所以 Silver 不会缺东西。

#### 最省事的一条路：本机小工具 `tools/member_login.py`

不想碰 DevTools 的话，在**跑 bot 的那台电脑**上执行：

```bash
python3 tools/member_login.py --site ncm     # 或 --site an
```

它会自己开一个只监听 `127.0.0.1` 的页面 `http://127.0.0.1:8765`，你在这个页面里正常登录，**登录成功那一刻 Cookie 就被抓下来、存进 `auction login` 用的那个 0600 文件**，然后回 Telegram 发 `/sync` 就行 —— 不用复制、不经过聊天记录、也不上传到任何地方。

- 原理：它把自己当作你浏览器和站点之间的本地反向代理，只读 `Set-Cookie`，转发登录表单但**不记录、不落盘**（不放心就加 `--read-firefox`：完全不代理，只在你点按钮时读 Firefox 的 `cookies.sqlite`，密码完全不经过它）。
- 只绑 `127.0.0.1`，不装证书、不改系统代理，`Ctrl-C` 就结束。
- Cloudflare 自己的 `cf_clearance` / `__cf_bm` 这类 Cookie 会被丢掉 —— 它们绑 IP 和 UA，存进 CLI 只会让它看起来更像假浏览器。

#### 过期 listing / 成交记录：站方锁 Gold，但公开页面自己留了线索

`Expired Listing` 和 `Transacted Sales` 是 **Gold 起**的功能，而且服务端真的按会员过滤：匿名请求 `explore?status=expired` 直接返回 `0 properties`（不是被前端藏起来，是没有数据），`explore` 只给 `Active`。这一层不绕。

但公开页面上仍留着三样东西，足够自己攒一份历史档案：

| 公开的东西 | 位置 | 能回答什么 |
|---|---|---|
| 每套房的状态 `Active / Sold / Called Off` | 详情页 `Status` | 上次到底卖成了、还是叫停 |
| `sitemap.xml` 的 2000 个房产 URL | `https://auctionnetwork.com.my/sitemap.xml` | 已被删掉（下架）的房源 —— 实测抽样 40 个里 29 个现在 404 |
| 过去约 500 场拍卖会页面 | `/auction-fairs/<slug>` | 当时每场挂了哪些房、储备价多少（最早到 2026-01） |

于是有了 `archive`：

```bash
auction archive scan                 # 走 sitemap 的 2000 个公开页面，约 13 分钟（0.25–0.4s/页）
auction archive scan --limit 200     # 先试个小的
auction archive ls --status Sold --state Putrajaya
auction archive ls -q Conezion --json
auction archive stats
```

- 存 `~/.config/auctionnetwork/archive.sqlite`（`$AUCTIONNETWORK_ARCHIVE_FILE` 可改）；重复扫只更新变化：状态一变、储备价一改都会记下来，页面变 404 就记成 `Gone`。
- Telegram：`/sold` 看最近的成交，`/sold Conezion` 查某套房「卖了没」——没卖会直接告诉你它是 `Called Off` 还是 `Gone`。
- **成交价拿不到**：`Sold` 页面上只有储备价，`transacted price` 只出现在 Gold 会员的页面里，任何公开位置都没有。档案不猜这个数字。
- 想要成交价的正路是升 Gold（RM480/年），然后用同一套 `auction login` / `show --html` 读 —— 解析器只读页面的 `dd`，到时候补一个字段就行，不用改架构。

#### 更省事的办法：把会员页面另存下来（不用交出 Cookie）

你是会员的话，其实不必把会话交给任何程序 —— 在浏览器里登录后另存详情页，让工具离线解析：

```bash
auction show https://www.auctionnetwork.com.my/properties/<slug> --html 我登录后另存的.html
auction show <slug> --html 我登录后另存的.html --json     # 机器可读
```

- 页面里 `dd` 的真实值会原样读出（`PLAINTIFF / ASSIGNEE`、`Auctioneer`、`Auction Venue`、`Auction Time`、`Borrower`、`Solicitor`、`Description` 七个字段），`auction_info_gated` 为空数组；匿名页面则照旧逐项 `(members only)`。
- **完全离线**：不发一个请求，Cookie 不离开浏览器。适合「只想知道这套房的银行/借款人是谁」。
- 限制：`--html` 只能**读**，不能下载。文件按钮在另存的页面里只是链接，`auction docs` 仍然需要 Cookie（因为要真的去 `/storage/...` 取 PDF）。
- 和 NCM 的 `--html` 一样：这是「用你自己账号本来看得到的内容」，工具不替你登录、不绕墙。

> 只读取你自己账号本来就能看到的内容，工具不伪造登录、不绕过权限。

### 4. 拍卖会（auction fair）

```bash
auction fairs                          # 近期拍卖会（网站默认视图，约 40 场）
auction fairs --month 2027-01          # 指定月份，约 36 场
auction fairs --day 2027-01-11         # 单日，3 场
auction calendar --month 2027-01       # 日历：哪天有几场
auction fair 270111-rajanmbb           # 某场拍卖会：场地、拍卖官、银行、房产清单、传单
auction fair 270111-rajanmbb --download-flyers ./flyers
auction fairs --month 2027-01 --download-flyers ./flyers   # 整月传单批量下（会逐场抓详情）
```

`fairs` 输出示例：

```
DATE        TIME   AUCTIONEER                        BANK                            VENUE
----------  -----  --------------------------------  ------------------------------  -----------------------------------
2027-01-11  11:00  Leong Auctioneer Sdn Bhd 03-795…  Malayan Banking Berhad - MBB …  Via Online Bidding at www.leong…
2027-01-11  14:30  Rajan Auctioneers Sdn. Bhd. 03-…  Malayan Banking Berhad - MBB …  Via Online Bidding at www.rajan…
```

`fair` 输出示例：

```
F261223VISIONHLB(10.30am)  (f261223visionhlb1030am)

  When         4th January 2027 (Mon), 10.30AM  (2027-01-04 10:30)
  Venue        No. 20-04, Level 20, Menara Landmark, ... Johor
  Auctioneer   Vision Skybidz Auction Centre Sdn Bhd 07-2763383
  Bank         Hong Leong Bank Berhad - HLB / Hong Leong Islamic Bank Berhad - HLIB
  Flyers       1

Properties in this fair (2)
DATE        RESERVE (RM)  CATEGORY                  ADDRESS
----------  ------------  ------------------------  ------------------------------------------------
2027-01-04  1,500,000     Terrace / Link / Townho…  Jalan Eko Botani 1/8, Taman Eko Botani, ...
2027-01-04  430,000       Apartment/ Condo/ SOHO    Tropez Residence, Jalan Persiaran Danga Perdana, ...
```

### 反查：这套房产属于哪场拍卖会？（`fair-for`）

```bash
auction fair-for 227984                     # 用缓存的索引（默认扫「近期」那一页拍卖会）
auction fair-for 227984 --month 2027-01     # 指定月份重扫
auction fair-for 227984 --refresh --json    # 强制重建索引
```

```
270120 - EAAMB  (270120-eaamb)

  When         2027-01-20
  Auctioneer   Ehsan Auctioneers Sdn. Bhd. 03-21616649/016-2161047
  Bank         Ambank (M) Berhad - AMB
  Venue        Via Online Bidding at www.ehsanauctioneers.com
```

房产详情页并没有「本场拍卖会」链接，所以索引是走拍卖会页面反查：`/auction-fairs` 列表 → 每场详情 → 它列的房产。索引存在 `~/.cache/auctionnetwork-cli/fair-index.json`，TTL 一天，所以第一次会慢（每场一个请求，约 25 秒）。

**覆盖有限**：拍卖会页面每场只列十来套房产（近期 36 场约 390 套），很多房产（尤其是没排拍卖会的银行个案）根本不在任何拍卖会页面里，这时 `fair-for` 会返回 `not listed in any indexed fair`。它补的是「这场拍卖会谁主拍、哪家银行、在哪里」，不是详情页会员区的那些字段。

### 交叉核对 Ehsan 拍卖行（公开页面）

Ehsan 自己的网站把「银行 / 借款人 / 储备价 / 拍卖日期时间 / 场地」直接写在公开页面上，正好补 AuctionNetwork 详情页会员墙里的几项：

```bash
auction ehsan list                       # 全部在售（285 套，15 套/页）
auction ehsan list --source maybank      # 按银行：maybank/rhb/hlbb/affin/ambank/cimb/bank/dual
auction ehsan show MBBT3075              # 单套：银行、借款人、押金、场地、储备价
auction ehsan match 227984               # 拿 AuctionNetwork 的地址去 Ehsan 反查
```

`auction ehsan show MBBT3075`：

```
MBBT3075  ·  Terrace House

  Address      No 12, Lorong IPJ 36, Perumahan Inderapura Jaya, Kuantan 25150, Pahang
  Reserve      RM 220,000
  Auction      2027-01-27 09:00
  Venue        KUANTAN LAND OFFICE
  Bank         MALAYAN BANKING BERHAD / MAYBANK ISLAMIC BERHAD
  Borrower     MOHD SYAFIQ BIN ABDUL
  Auctioneer   Ehsan Auctioneers Sdn Bhd
  Deposit      10%
  State        Pahang / Leasehold
  Size         1,195
  POS          on request (Ehsan emails it after you submit the form)
  Link         https://www.ehsanauctioneers.com/Page/projectDetails/MBBT3075
```

`auction ehsan match` 先取 AuctionNetwork 的地址，再对 Ehsan 现有清单做模糊匹配（地址分词 + 邮编加权），按匹配度排序：

```
Residensi Bukit Tiara, Jalan Karunmas 10, 43300 Seri Kembangan, Selangor
  reserve RM 300,000  ·  auction 2027-01-05 15:30

Ehsan candidates
  [1.00] RHB6141  Lot 18
         UNIT NO. A-20-22, BLOCK A, RESIDENSI BUKIT TIARA, JALAN KARUNMAS 10, 43300 SERI KEMBANGAN
         reserve RM 300,000 · -
         https://www.ehsanauctioneers.com/Page/projectDetails/RHB6141
```

首次 `match` 会翻 19 页建索引（约 10 秒），索引缓存在 `~/.cache/auctionnetwork-cli/ehsan-index.json`（一天）；想只扫几页用 `--pages 3`。

两点边界：Ehsan 的 POS/拍卖通告不公开下载（页面写「available upon request」，要填表让他们邮件发），本工具只给链接不代提交；只抓 `<Page/...>` 下的公开列表和详情，不碰 robots.txt 禁止的 `/ads/`、`/upload/` 目录。

### 交叉核对 Rajan Auctioneers（银行 + 借款人 + POS 原件）

Rajan 自己的 PHP 站很敞开：详情页不但有银行、借款人（Defendant / Assignors）、押金、储备价、日期时间、场地，**还直接给 Proclamation of Sale 的 PDF 下载**——也就是 AuctionNetwork 拿会员墙挡住的同一份文件。

```bash
auction rajan list                       # 首页精选 + 在售 + 已结束，去重
auction rajan list --source search       # 只看在售（带日期时间）
auction rajan list --source search --state Selangor
auction rajan show 3919                  # 单套全部字段 + POS 链接
auction rajan pos 3919                   # 下载 POS PDF
auction rajan match 227984               # 拿 AuctionNetwork 地址反查 Rajan
```

`auction rajan show 3919`：

```
3919  ·  office suite unit

  Address      Unit No. P-21-29, Menara Kayangan Damai (Paxtonz), Jalan PJU 8/1, 47820 Petaling Jaya, Selangor
  Lot          RA1 Krishnan A/L Kuppan
  Reserve      RM 250,000
  Auction      2027-01-04 15:00
  Venue        VIA ONLINE BIDDING AT www.rajanauctioneers.com
  Bank         AIA BHD
  Borrower     RA1 Krishnan A/L Kuppan
  Deposit      10 %
  Tenure       Leasehold interest for a term of 94 years (ending on 09.07.2118)
  Size         32.52 square metres (350 square feet)
  POS          https://www.rajanauctioneers.com/images/proclaim/..._krishnan_al_kuppan.pdf
  Link         https://www.rajanauctioneers.com/viewdetails.php?Id=3919
```

`auction rajan pos 3919 -o ./pos` 会把那份 9 页 PDF 存成 `rajan-3919-<原名>.pdf`；Telegram 里点详情页的 `🔨 Rajan 核对`，命中后按 `📄 POS 3919` 直接把 PDF 发给你。

要提醒的一点：**Rajan 的站内搜索是坏的**。`search.php` 的模板把结果循环注释掉了，`keyword=` 参数完全被忽略，只能靠 `state=` 过滤，每次最多返回 30 条；`current.php` 只在当天有拍卖时才有内容。所以 `rajan match` 的索引只覆盖「首页精选 + search + completed」这三页（约 70 个 id），命中率有限，没命中会提示去官网手查。详情页本身是稳的，已知 id 就能拿到银行和 POS。

还有一个可以对照的例子：同一套 Semenyih 的房子，AuctionNetwork 上 `Jalan Eco Forest 1/1B` 只显示储备价 650,000，Rajan 的 `3928` 号页面则给出 RHB 银行、借款人、场地，外加 POS。

### 交叉核对 Vision Skybidz（银行 + 借款人 + 律师 + POS 原件）

第三家（Johor 的 Vision Skybidz Auction Centre）。它的详情页比 Rajan 还全：银行、借款人、**律师行（Solicitor）**、押金、地契限制（Restriction）、Tenure、储备价、日期，POS 是一个按钮直链 PDF。和 Rajan 不同的是，**它的站内搜索是真的能用**——州、房产类型、日期区间、价格区间、关键词都有效，所以 `match` 是「先搜再打分」，不用靠猜。

```bash
auction vision list                               # 9 套/页
auction vision list --keyword "Tropez"            # 关键词（他们自己的搜索框）
auction vision list --state Johor --type TERRACE/TOWNHOUSE --price-max 750000
auction vision show 3134                          # 全部字段 + POS 链接
auction vision pos 3134 -o ./pos                  # 下载 POS PDF
auction vision match 227984                       # 拿 AuctionNetwork 地址反查
```

`auction vision show 3134`：

```
3134  ·  TERRACE/TOWNHOUSE

  Title        HLB LACA (LOT 001) - JB
  Address      No. 75, Jalan Eko Botani 1/8, Taman Eko Botani, 79100 Iskandar Puteri, Johor.
  Lot          LOT 001
  Reserve      RM 1,500,000
  Auction      2027-01-04
  Bank         Hong Leong Bank Berhad
  Borrower     Feng, Yong & Gai, Jiaxing
  Solicitor    Messrs Manjit Singh Sachdev, Mohammad Radzi & Partners
  Deposit      10%
  Tenure       Freehold
  Restriction  0
  Size         195.08 Square Metres (2,099.82 Square Feet)
  POS          https://www.vsauction.com.my/upload/8ce6f49e....pdf
  Link         https://www.vsauction.com.my/details.php?id=3134
```

那份 POS 是 16 页、547 KB，文本层里写着 `PROCLAMATION OF SALE`、`HONG LEONG BERHAD`、`EKO BOTANI`，与页面字段对得上。列表卡片上的地址在 ~80 字符处就被截断了，所以 `match` 会先按关键词搜出候选、再逐个拉详情页用完整地址打分（候选通常只有几条，多花一两次请求而已）。

Telegram：详情页的 `⚡ Vision 核对` 按钮，或 `/vision 227984`；命中后 `📄 POS` 直接把 PDF 发到聊天里。

一个可以对照的例子（同一套 Tropez Residence）：

```
AuctionNetwork: premium_gated=true，银行/借款人/文件都不可见，储备价 RM430,000
Vision 3135   : Hong Leong Bank Berhad · Zheng, Dongyu & Huang, Meizhu
                Messrs Faizal Siow Brockett & Cho · 10% · 2027-01-04 10:30 · POS PDF 562 KB
```

边界：Vision 的线上出价要注册 e-bidder（`register_option.php`，会进到账号流程），本工具只读公开页面，不代注册、不代出价。

### 交叉核对 Leong Auctioneer（储备价 + 面积 + 银行编号 + 批次）

Leong 是 KL 的老牌拍卖行（`leongauctioneer.com`）。跟前面三家不同，**它把 POS 藏起来了**：每个 `/property-for-auction/Details/<id>` 都会 302 跳到 `/PosRequests/Create/<id>`，要留姓名和联系方式，再由办公室把 PDF 邮件发给你。本工具只读公开清单，`pos` 子命令给你那个申请表的链接——不代填、不代提交。

公开且可自动抓的部分反而很适合核对：

- `GET /Listing/GetMyAuctionData` 是 JSON，给出他们的拍卖日程（银行 + 日期 + id）
- `GET /property-for-auction/IndexLink?page=N&state=&propertyType=&type=` 给出每套的地址、储备价、建筑面积、拍卖日期、**银行编号（Ref No.，如 `LA26/773/MBBisl-Houzkey`，能看出是 Maybank Islamic 的 Houzkey 计划）**、**Lot 号**
- 他们的地址搜索框是 POST，要带表单 token，所以 `match` 改成翻完全部在售页（15 套/页）再按地址打分

```bash
auction leong auctions                        # 他们的拍卖日程（银行 + 日期）
auction leong list --state Selangor           # 州名自动映射成他们的 id
auction leong list --type Terrace --expired   # 已结束的场次
auction leong show 14888
auction leong match 227984 [--expired]        # 默认只在售，--expired 连历史一起比
auction leong pos 14888                       # 只打印 POS 申请链接
```

同一套 Eco Forest 排屋的三方对照（这套房三家都登了）：

```
AuctionNetwork  jalan-eco-forest-22a-...   premium_gated=true，RM451,980
Leong   14888   No. 6, Jalan Eco Forest 2/2A, 43500 Semenyih
                Land Area 167 sq. metres · lot 3 · 2027-01-11
                Ref LA26/773/MBBisl-Houzkey  ← 银行编号里藏着 Maybank Islamic + Houzkey
                POS：不公开，走 /PosRequests/Create/14888 申请表
```

`status` 字段会告诉你是 `active` 还是 `expired`；`--expired` 用来查历史成交/撤回的场次。

Telegram：详情页 `📋 Leong 核对` 按钮或 `/leong 227984`；命中的是公开链接 + `📄 POS 申请` 按钮（不是发文件，因为他们不发文件）。

### 交叉核对 Arena Auctioneers（银行 + 律师行 + 市场价 + POS PDF）

Arena（`arenaauctioneers.com`，Shah Alam）是目前字段最全的一家，而且**POS 直接公开**（带水印）：

- `GET /properties/?addr=<地址片段>` 的地址筛选真的能用（`keywords=` 那个框反而被忽略），州/类型/价格也走同一套 GET 参数；他们自己的 `states=` 偶尔会漏进别州的房子（Arena 数据本身的问题），要精确就再加 `--addr`
- `GET /property/<id>` 用 `<dt>/<dd>` 给出：`Bank / Plaintiff`、`Auction Date`（含时间）、`Firm`（律师行）、`Reserve Price`、`Market Price`、`Type`、`POS`，另有 `LACA` / `1st AUCTION` 之类的标签
- `/pos/<id>` 是段 JS 跳转，落到 `/pos-pdf?bank=<银行>&lotid=<id>&type=none&watermark=true`，**任何人可下载**，PDF 里直接写着借款人姓名和 NRIC

```bash
auction arena list --addr "Residensi Encorp"      # 他们的 addr 搜索是子串匹配
auction arena list --state Johor --bank AMBANK --max-price 400000
auction arena show 100807                          # 银行 / 律师行 / 储备价 / 市场价 / POS 状态
auction arena pos 100807 -o ./pos                  # 下载 POS PDF（--link 只看链接）
auction arena match 227984                         # 按地址反查 Arena 的 lot
```

同一套 Residensi Encorp 的对照：

```
AuctionNetwork  residensi-encorp-...-johor-5   premium_gated=true，RM330,000
Arena   100807  AMBANK (M) BERHAD (P) · NOR DING & CO (JOHOR BAHRU)
                8 Jan 2027, 11:30 AM · LACA · 1st AUCTION
                Reserve RM330,000 · Market RM396,000
                POS PDF：公开（watermark=true），内含借款人姓名与 NRIC，直链即可下载
```

`match` 会先拿整段地址去 `addr=` 搜，搜不到再逐步放宽成两个最长词、单个最长词，最后按地址打分，并顺手把命中 lot 的详情页补上（律师行、市场价、POS 状态）。

Telegram：详情页 `🏟 Arena 核对` 按钮或 `/arena 227984`；命中行有 `📄 POS` 按钮，点了直接把 PDF 发到聊天里。

### 交叉核对 Heritage Auctioneers（银行 + 借款人 + 场地 + POS 链接）

Heritage（`heritageauctioneers.my`）是 PHP 的 `index.php?module=…&menu=…` 应用，页面分两种，字段完全不一样：

- **在售（`menu=detail`）**：首页「Upcoming Auction Property」那 8 张卡就是本轮在拍的 lot，详情页有 `Auction Details` 区块 —— 银行、借款人（含种族）、拍卖类型（Court/Land Office）、日期时间、地点、律师行、订金、Reference No.，外加 POS PDF 的直链。`auction heritage upcoming` 就是这个列表。
- **存档（`menu=property`）**：`menu=list` 那 700 页 × 5 条的清单，只有地址、类型、面积、年限、储备价、浏览数；详情页有地址全称、Restriction、Lot No.、Reference No.，但**没有**银行/日期/POS。

两个 `menu` 的 id 是加密串（含 `/`、`+`），必须 URL 转义，而且 **id 只在产生它的那个 menu 下有效**（拿 `menu=property` 的 id 去查 `menu=detail` 会得到「We can't find the page」），所以 `show`/`pos` 直接给 id 时会两个 menu 都试一遍。

```bash
auction heritage upcoming                          # 本轮在拍：日期 / 时间 / 储备价 / 地点
auction heritage list --address AMANJAYA --pages 2 # 存档清单，地址框用单词最灵
auction heritage list --state Kedah --type "Terrace/ Link/ Superlink"
auction heritage show "g4RdOthLO5t+cTtxO9XXoA=="   # 完整记录（银行 / 借款人 / 律师行 / 场地）
auction heritage pos "g4RdOthLO5t+cTtxO9XXoA=="    # 只给 POS 链接（见下面 robots 说明）
auction heritage match 227984                      # 按地址反查 Heritage 的 lot
```

同一套实物的对照（Symphony Hills 那套）：

```
AuctionNetwork  no-10-jalan-beethoven-2a-…  会员可见字段
Heritage        NO. 10, JALAN BEETHOVEN 2A, SYMPHONY HILLS, CYBER 9, 63000 Sepang
                4 Jan 2027, 09:00 AM · Lot 1 · Reserve RM1,385,100
                AmBank (M) Berhad · Court/Land Office Auction · E-LELONG HIGH COURT
                POS：/assets/uploads/pos/…pdf（robots.txt 挡 /assets，只给链接）
```

`match` 的候选来源有两路：先取「在售」那 8 条（它们一定有日期/银行/POS），再用整段地址去存档清单的地址框试，地址框对整句带标点的短语经常返回 0，所以会退化成两个最长词 + 镇名逐个试；最后逐条抓详情页，**用详情页的完整地址**打分（清单卡片只有类型 + 城镇，拿来打分没有意义），并要求街道名和门牌号一致 —— 同一个 taman 不同路的房子（`Jalan Kenanga` vs `Jalan Anggerik`）、同一条路不同门牌（`Jalan Nusaputra 1/2E` vs `4/1C`）都不会被误配。打平手时优先有拍卖日期的那条（在售排在存档前面）。

Telegram：详情页 `📜 Heritage 核对` 按钮或 `/heritage 227984`；命中行的 `📄 POS` 是**链接按钮**（点开由浏览器下载），不是在聊天里发文件。

### 交叉核对 Palma Auctioneers（银行 + 借款人 + 律师行 + 场地 + POS PDF）

Palma 自己在 **BidNow** 上开庭（`palma.bidnow.my`），所以数据结构和 bidnow.my 一样：整页数据塞在内联 JS 里 —— 列表页 `var aps = {...}`（12 条/页），详情页 `var ap = {...}` + `var property = {...}`。这里拿到的字段比 Palma 在 AuctionNetwork 上的挂牌多：

- **本轮**：原告银行、借款人（`defendant_assignor`）、律师行、拍卖场地与时间、订金比例、储备价、Reference No.、POS / eFlyer / eNotice 的 PDF 直链
- **历次**：`property.aps` 是同一套房产的每一轮拍卖，逐轮给日期、储备价、Reference No. 和**那一轮的 POS**（流拍重挂降价一目了然）

两个坑：

- 详情页 URL 里的 slug 是装饰品，`/auction-property/-/<id>` 会 302 到规范地址，所以只给 id 也能查；
- 筛选值写错时服务端**静默忽略**（`state=Narnia` 照样返回全部 118 条），所以州属/类型/拍卖类型会先拿 BidNow 自己的 select2 字典核对，写错就报错并列出可选值，不会给你一份没过滤的清单。

```bash
auction palma list                                   # 在售 118 条，12 条/页
auction palma list --state Penang --max-price 400000
auction palma list --type "Link House / Townhouse / Terrace House" --sort price
auction palma list --date 2027-01-20 --pages 2
auction palma show 294224                            # 银行 / 借款人 / 律师行 / 场地 / 订金 / 轮次
auction palma history 294224                         # 只列历次拍卖的日期、储备价与 Reference
auction palma pos 294224 -o ./pos                    # 直接存 POS PDF（BidNow 公开下载）
auction palma pos 294224 --link                      # 只看链接
auction palma match 227984                           # 按地址反查 Palma 的 lot
auction palma lookups                                # 州属 / 类型 / 年限 / 拍卖类型字典
```

`lookups` 用的是 BidNow 主站的 select2 接口（`www.bidnow.my/select2/auction_property/<kind>`，租户子域没有这个路由），结果缓存 7 天到 `~/.cache/auctionnetwork-cli/palma-lookups.json`。

同一套实物的对照（Empire Damansara 那套）：

```
AuctionNetwork  empire-damansara-no-2-jalan-pju-88a-…   RM 250,000 · 8 Jan 2027
Palma           294224  RM 250,000 · 8 Jan 2027 11:00 AM · LACA
                No. C-03-3A, 3rd Floor, Block C, Empire Soho 1
                Ambank(M) Berhad · Zain Megat & Murad (KL) · S3SK Properties Sdn Bhd
                场地 palma.bidnow.my · 订金 10% · Reference SL26120904
                历次：2024-10-02 RM 230,000（SL24091194）
                POS：/files/upload/ap/294224/pos_file/…pdf（公开）
```

`match` 直接用清单卡片上的完整地址打分（不像 Heritage 只有类型+城镇），街道名与门牌号必须一致才算命中；命中的前几条会再抓详情页，把银行、律师行、场地和 POS 链接补上。

Telegram：详情页 `🏷 Palma 核对` 按钮或 `/palma 227984`；命中行的 `📄 POS` 是回调按钮，点了直接把 PDF 发进聊天（文件公开、无水印）。

### 交叉核对 Property Auction House（银行 + 律师行 + 储备价 + POS PDF）

Property Auction House（`auctions.com.my`，03-2070 2226）自己在 **eBid** 上开庭 —— AuctionNetwork 上那五场 PAH 拍卖会的场地都写着 `via online bidding at ebid.auctions.com.my`。eBid 背后是 Spring Boot 的 JSON API（`ebid.auctions.com.my/AuctionBackend`），公开接口不少：

| 用途 | 接口 |
|---|---|
| 在拍清单 | `POST /pub/search-property-room-asset`，body `{address, fileReference, auctionDate, selectedBankUuid, currentPage, pageSize}` |
| 场次（场地 / 日期 / 银行） | `GET /pub/room/active-room-list` |
| 银行字典（筛选要 UUID） | `GET /bank-config/pub/get-active-room-bank-list` |
| POS PDF | `GET /asset-property/pub/download-property-pos-file?uuid=<uuid>` |
| 照片 | `GET /asset-property/pub/download-property-image?uuid=<uuid>` |

每条 lot 给：银行、律师行、储备价、Lot No.、面积、年限、类型、状态、`propertyUploadedPOSUuid`。POS 是**公开下载**（HTTP 200 `application/pdf`，`content-disposition` 里的文件名就是 lot reference，实测 344 KB），里面才有借款人姓名和拍卖条款 —— AuctionNetwork 上那份原件是会员专享。

```bash
auction pah list --keyword "Shah Alam"                # 地址子串，注意大小写不敏感
auction pah list --bank "Public Bank" --date 2027-01-05
auction pah list --ref PAH42520                       # 按编号（子串）直接找
auction pah rooms                                     # 场次：日期 / 时间 / 银行 / 本场几套
auction pah banks                                     # 现在在替哪些银行拍
auction pah show "PAH42549(3)"                        # 银行 / 律师行 / 储备价 / 场次 / 状态
auction pah pos "PAH42549(3)" -o ./pos                # POS PDF 直接存（公开文件）
auction pah pos PAH42520 --link                       # 只看链接
auction pah match 227984                              # 按地址反查 PAH 的 lot
```

同一套实物的对照（Suria Jaya 那套）：

```
AuctionNetwork  suria-jaya-jalan-padang-jawa-seksyen-16-…   RM 290,000 · 5 Jan 2027
PAH             PAH42549(3)  SOFO · 829 sqft · Freehold · Ready
                Unit No. 17-28, Suria Jaya, Jalan Padang Jawa, Seksyen 16, 40200 Shah Alam
                Public Bank Berhad · M/S Zairina Loh & Wong · Lot 2
                场次 (PBB) KUALA LUMPUR 05-01-2027 · 10:30 AM
                POS：/pub/download-property-pos-file?uuid=8d28e4b5-…（公开）
```

三个必须记住的点：

- **只列还在筹备中的场次**。场次一跑完，lot 就从 API 里消失（`auctionDate=2026-12-01` 返回 0），所以这个来源是「接下来有什么」，不是历史；想查历史得回 AuctionNetwork 的 `history`。
- **时间给的是 UTC**（`2027-01-05T03:00:00.000+00:00`），CLI 和 bot 都换算成马来西亚时间（UTC+8）再显示，和拍卖会 / 目录上的 11:00 AM 对得上。
- **银行要换成 UUID**：`selectedBankUuid` 传错银行名服务端不报错、直接忽略，所以先查 `/bank-config/pub/get-active-room-bank-list` 再匹配，写错就报错并列出可选银行。

上架接口是 `POST`，字段名是驼峰（`fileReference` / `auctionDate` / `currentPage` / `pageSize`），`pageSize` 最大 100（默认 20）；`address` 和 `fileReference` 都是子串匹配，所以 `match` 直接拿 AN 的地址当关键词、再按整段地址打分。

Telegram：详情页 `🏠 PAH 核对` 按钮或 `/pah 227984`；命中行的 `📄 POS` 是回调按钮，点了直接把 PDF 发进聊天。

### 交叉核对 Praise Million（场次参考号 + 银行 COS + 会员 lot 页）

Praise Million（古晋，`082-349 069`）只在自己的站上开拍。他们的 `robots.txt` 限制很细：

```
User-agent: *
Disallow: /search
Disallow: /admin/
Disallow: /api/
Disallow: /*.pdf
Disallow: /vehicles
Disallow: /properties
Disallow: /marketings
Disallow: /events/
Disallow: /index.php
Crawl-delay: 10
```

逐条读下来，能读的其实有三块，工具就只用这三块：

| 路径 | 状态 | 用途 |
|---|---|---|
| `/events`（无结尾斜杠） | ✅ 允许 | 场次卡片：参考号 / 日期时间 / 套数 / 场地 / eBidding |
| `/legal-owners/cos` | ✅ 允许 | 每家银行卖家的 **Conditions of Sale** PDF 链接 |
| `/auctions/<id>` | ✅ 允许（但**站方 302 到 `/login`**） | 会员 lot 明细：储备价 / 银行 / lot 号 / POS 链接 |
| `/properties`、`/properties/<id>`、`/events/<id>` | ❌ Disallow | 从不请求 |
| `/*.pdf` | ❌ Disallow | **从不下载**，只把链接给你 |

`/events` 是 Laravel 服务端渲染的，每场一张卡片：

| 卡片字段 | 例子 |
|---|---|
| Event Type | `Property Auction Event` |
| eBidding | `Yes` |
| Ref | `AMB-270106-1100` ← 银行代码 + YYMMDD + HHMM |
| Date / Time | `Wed, Jan 6, 2027 11:00 AM` |
| Lots | `11` |
| Auction Venue | `https://praisemillion.com.my (ONLINE BIDDING ONLY)` |

```bash
auction praise events                  # 在售的「Property Auction Event」（--type all 连车拍一起）
auction praise show AMB-270106-1100    # 单场：日期时间 / 套数 / 银行 / eBidding / 场地 / 链接
auction praise find 227984             # AN 这套房落在他们哪一场（按日期 + 时间对）
auction praise cos                     # 各家银行的 Conditions of Sale 链接（公开页）
auction praise cos --bank MBB          # 只查一家：MBB / MAYBANK / RHB / PBB / HLBB …
auction praise login                   # 导入你自己浏览器的 Praise Cookie（可选）
auction praise auction 1279            # 会员 lot 页：字段 + PDF 链接（要有 Cookie）
```

真实对照（AN 的古晋房源 ↔ Praise Million 的场次）：

```
RPR Matang Malihah II, Off Jalan Batu Kawa-Matang, 93050 Kuching, Sarawak
AN 场次 2027-01-05 14:30 · 储备价 RM 68,000

Praise Million 场次（他们只公开到场次这一层）
  [1.00] RHB-270105-1430 · 2 套 · 2027-01-05 14:30
         银行 RHB Bank Berhad
         场地 https://praisemillion.com.my (ONLINE BIDDING ONLY)
         https://praisemillion.com.my/events/1278
```

要点：

- **参考号本身就是校验值**：`RHB-270105-1430` = RHB 银行 / 2027-01-05 / 14:30，和 AN 的场次时间一对就对上；`Lots` 还告诉你这一场一共几套。
- **`/auctions/<id>` 是会员页，不是被挡，是需要登录**：匿名请求会 `302` 到 `/login`（工具会直说，不会假装「页面没数据」）。想让 bot 读它，就 `auction praise login` 或 bot 里点 `🔑 提交 Praise Cookie` —— 用你自己的会话，工具不登录、不绕任何限制。
- **PDF 一律只给链接**：`/*.pdf` 在 `Disallow` 里，所以 POS / COS / 传单都只显示 URL，点开由你的浏览器下载。
- **Crawl-delay: 10 是硬要求**：`praise` 子命令默认 `--delay 10`，场次页 / COS 页 / lot 页各自在进程内缓存 10 分钟，bot 反复点不会反复请求。

bot：详情页的 `🔔 Praise 核对` 按钮或 `/praise 227984`，命中行给三个按钮 —— `🔗 网页`（场次页）、`📄 COS <银行>`（该银行的 Conditions of Sale 链接）、`📄 Lot 明细`（`xa:<event id>`，没 Cookie 时变成 `🔑` 并说明登录墙）。

### 交叉核对 Ng Chan Mau & Co（自家储备价 + 降价 + POS 标记）

Ng Chan Mau & Co（`ngchanmau.com`）是 AN 上出场最多的一家拍卖行之一 —— AN 里不少场次的场地直接写着 `Via Online Bidding at www.ngchanmau.com`。他们在自家站上公开整份在拍清单，每张卡片都带**自家储备价**、**降价前的原价**、**这套有没有拍卖文件（`Auc Doc`）**、地契、面积和每平尺价。

`robots.txt` 对普通客户端很宽松，只把一批具名 AI 爬虫整站挡掉：

```
User-agent: *
Content-Signal: search=yes,ai-train=yes,use=reference
Allow: /

# AI Agents
User-agent: Perplexity-User
Disallow: /

User-agent: Claude-User
Disallow: /
...（FireCrawl / ChatGPT-User / Google-Agent / MistralAI-User / Kimi-User 等，逐个整站 Disallow）
```

具名那批只匹配它们各自的产品 token，本工具发的是普通 Chrome UA 的脚本请求，受 `User-agent: *` 那组 `Allow: /` 管辖，读的也只有公开的列表页。真正的障碍不是 robots：**整站（含 `cdn.ngchanmau.com`）套着 Cloudflare WAF**，从数据中心网络请求任何页面都回 `403 Sorry, you have been blocked`（`robots.txt` 本身例外）。这是防火墙按来源网络拦人，本项目不去绕它（不解 challenge、不伪造指纹），而是给出能看懂的报错，并留了离线通道：

```bash
auction ncm list                       # 第 1 页 12 条；被封时直接打印上面的说明
auction ncm list --keyword Puchong     # 他们服务端的关键词过滤
auction ncm list --page 3 --max-price 400000
auction ncm find 227984                # 拿 AN 的地址当关键词，命中后按整段地址打分
auction ncm show 155336/Suria-Residence-Cheras-Selangor   # 单套详情页
auction ncm find 227984 --detail       # 命中后顺手打开他们的详情页补字段
auction ncm list --html saved.html     # 用你浏览器里存下来的页面离线解析
auction ncm show 155336 --html saved-detail.html
auction ncm show 155336 --html 我登录后另存的.html            # 会员字段默认就读（--no-member 可跳过）
```

卡片字段（`<article data-card-url="…/property/<id>/<slug>">`）：

| 卡片字段 | 例子 |
|---|---|
| 类型 | `1 Storey Terrace House, Corner Lot, Renovated` |
| 地址 | `Lorong Ibu Kota Kanan 2, Taman Ibu Kota, Gombak 53100, Kuala Lumpur` |
| 地契 / 每平尺 | `Freehold`、`RM322 psf` |
| 面积 | `Land Area: 3,097 sq.ft` 或 `Built Up: 344 sq.ft` |
| 拍卖 | `To be auctioned today at 9:00 AM`（相对说法按马来西亚时间换算成日期） |
| 储备价 | `RM 1,000,000`；降过价的卡片还带划掉的原价 `RM 1,200,000` |
| `Auc Doc` | 这套有拍卖文件（POS）时才出现 |

真实对照（AN 的一套 Rawang 房源 ↔ Ng Chan Mau 的卡片）：

```
Jalan Tasik Biru 17, Laguna Biru, Taman Tasik Biru, 48050 Rawang, Selangor

NCM-134267 · Apartment · RM 135,000（原 RM 190,000，降 29%）
🗓 2026-12-30 09:00 · 850 sq.ft · RM158 psf
📄 有 POS（Auc Doc）
匹配度 0.93 · Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang, Selangor
```

详情页 `/property/<id>/<slug>` 另有一层（页面顶部还带一段 `RealEstateListing` 的 JSON-LD，机器可读）：

```
Suria Residence, Cheras, Selangor  (Apartment)
Suria Residence, Jalan Residence, Bandar Mahkota Cheras, 43200 Cheras, Selangor
3+1 房 / 2 卫 · 1,055 sq.ft · Freehold · RM247 psf
拍卖 2026-12-31 09:30（tomorrow at 9:30 AM）
储备价 RM 261,000（RM247 psf）
定金 10% of Reserve Price
场地 Hulu Langat Land Office
     Bangunan Sultan Hisamuddin Alam Shah, ... 43650 Bandar Baru Bangi, Selangor Darul Ehsan.
🔒 Defendant / Assignor, Plaintiff / Assignee 需登录他们网站才能看，本工具不代取
📄 POS 走他们的申请表单（不公开下载），要原件请在他们页面上操作
登记参拍 https://www.ngchanmau.com/reg-to-bid/155336
```

要点：

- **银行/原告、借款人/被告是会员字段**：匿名页面上写的是 `Login to view`，在线抓取时 CLI 就只打 `🔒 ... 需登录他们网站`。登录后的页面会多出 `Reference No.`、银行、借款人，地址前还多一段 `Unit No. ...`；把这种页面另存下来喂给 `--html`，工具**默认就把它们读出来**（`--no-member` 可跳过）。网络请求永远匿名 —— 不登录、不带 Cookie、不伪造会话、不解任何 challenge，所以在线时这几个字段本来就取不到。`address` 仍是公开地址（取页面 JSON-LD），带门牌号的那行放在 `unit_address`。
- **别把会员字段外传**：`Defendant / Assignor` 是个人姓名，含这些字段的输出（含 CSV/JSON）请只留在自己机器上。

#### 一次性导入登录态（之后自动带上）

工具**不替你登录**（不填密码、不提交登录表单、不解 challenge）。你在自己浏览器里登录一次，把会话 Cookie 导入，之后所有 `ncm` 命令自动带上：

1. 浏览器登录 `ngchanmau.com`，按 `F12` → **Network** → 点任意一个请求 → **Request Headers** → 复制 `Cookie:` 整行
   （`laravel_session` 是 HttpOnly，`document.cookie` 读不到，所以从这里拿，别用书签脚本）；
2. 导入（三选一）：
   - **Firefox 用户最省事**：`auction ncm login --firefox` —— 直接读你自己 Firefox 配置里 `ngchanmau.com` 的 Cookie（Firefox 存的是明文 SQLite，只用标准库就能读；Chrome/Edge 用系统密钥加密，本项目不引第三方库，读不了）；
   - `pbpaste | auction ncm login`（Windows：`Get-Clipboard | auction ncm login`）；
   - `auction ncm login --file cookies.txt`（浏览器插件导出的 Netscape 格式）；
3. 之后直接跑，无需再传任何参数：

```bash
auction ncm show 155336
auction ncm list --keyword Puchong
auction ncm find 227984 --detail
```

- 存到 `~/.config/auctionnetwork/ncm-cookie`（`$XDG_CONFIG_HOME` 可改），权限 `0600`，不在仓库里、也不会打印完整值。
- `auction ncm session` 看存了没有、有哪些名字（值只显示前 4 位）；`auction ncm logout` 删掉。
- 优先级：`--cookie` > `AUCTIONNETWORK_COOKIE` > 本地文件。
- Cookie 过期后页面会回到 `Login to view`，CLI 会提示「Cookie 可能已过期」，重新 `login` 一次即可。
- 不想碰 Cookie 就继续用 `--html` 另存页面，完全不联网。
- **POS 不是公开文件**：「Download Auction Document」弹的是 `POST /property/pos-request` 的申请表（姓名/邮箱/手机），所以这里没有 `pos` 子命令，也不下任何 PDF。
- **能看出被砍过多少**：他们保留上一口价并划线，AN 只给当前那一口；两边并排就知道这套降了几轮。
- **`Auc Doc` 只是“有 POS”的标记**，不是文件本身：文件在他们详情页的申请表后面，`auction ncm show` 能读出定金、场地、房/卫、项目资料，POS 原件仍要人工申请。
- **每页 12 条**：归档那次抓到的列表共 557 页（约 6,700 套）；`find` 走他们的服务端关键词过滤，不翻页扫全站，默认每个关键词只读 2 页。
- fixture 两份：`tests/fixtures/ncm-listing.html` 是 2026-07-16 的归档列表页（只去掉页面外框，12 张卡片原样保留）；`tests/fixtures/ncm-detail.html` 是一份浏览器另存的详情页（只去掉 `<style>`、可执行 `<script>` 和图标 SVG 路径，JSON-LD 与所有字段原样保留）。

bot：详情页的 `🏦 NCM 核对` 按钮或 `/ncm 227984`；命中行给「网页」链接 —— 没有 POS 回调，因为拿不到文件地址。被 WAF 挡住的网络会直接回一段解释。

#### 在 Telegram 里导入 AuctionNetwork 会员会话（`/login`）

```
你： /login
bot： 1. 打开 auctionnetwork.com.my/login 登录（Silver 就够）
      2. F12 → Network → 复制整行 Cookie:
      3. 发给我，或发 cookies.txt 文件            ⏳ 15 分钟
你： Cookie: laravel_session=…; XSRF-TOKEN=…
bot： ✅ 已保存 Auction Network 会话  laravel_session=abcd…(40), XSRF-TOKEN=efgh…(36)
      现在详情页会自动带上它：会员字段和 📄 文件 就会出现。
```

- 详情页在还没导入时，会员墙下方会写「有 Premium / Silver 账号？`/login`」；导入后如果仍锁着，改写「Cookie 可能已过期」。
- 存完 bot 立刻删掉那条消息；`/session` 只看掩码；`/logout` 删文件。白名单（`TELEGRAM_ALLOWED_CHATS`）没配时直接拒绝。
- 终端里 `auction login` 存的 Cookie，正在跑的 bot 下一条消息就会用上（`sync_cookies`），不用重启。

#### 在 Telegram 里导入这份 Cookie（`/ncm login`）

CLI 的 `ncm login` 在 bot 里也有，流程一样，只是「粘贴」换成了聊天窗口：

```
你： /ncm login
bot： 步骤 1/2/3（F12 → Network → 复制 Cookie 整行，或发 cookies.txt 文件）… 15 分钟内有效
你： Cookie: laravel_session=…; XSRF-TOKEN=…          ← 也可以直接发 cookies.txt 文件
bot： ✅ 已保存  laravel_session=abcd…(40), XSRF-TOKEN=efgh…(36)
      现在 /ncm 227984 会自动带上它。
```

- **只有白名单能用**：没设 `TELEGRAM_ALLOWED_CHATS` 时 `/ncm login` 直接拒绝 —— 否则任何人都能往你的 bot 里塞 Cookie。
- **你那条消息会被删掉**：存好后 bot 立刻 `deleteMessage`（凭证不该留在聊天记录里）；删不掉（群组里机器人没权限、超过 48 小时）会明确让你手动删。
- **只显示前 4 位**：`/ncm session` 回的是 `laravel_session=abcd…(40)` 这种掩码，全文只在 `~/.config/auctionnetwork/ncm-cookie`（0600）里。
- **存完立刻生效**：bot 会把 NCM 客户端换成带 Cookie 的那个，不用重启。
- **失效能看出来**：之后 `/ncm <编号>` 如果读到的是未登录视图，页面顶部会写「本地存的 Cookie 可能已过期，`/ncm login` 重新导一次」。
- `/ncm logout` 删掉本地文件；顺手在网站上退出一次，让旧 Cookie 彻底失效。
- 也可以不开终端：`auction ncm login --firefox` 在你自己的机器上导完，正在跑的 bot 下一次查询就会自动换上新 Cookie（不用重启）。bot 在别的机器上时，读不到你的浏览器，只能在聊天里发。

为什么不「自动登录」：那要么得把密码存在机器上、要么得代解 Cloudflare 的人机校验 —— 两件都不做。所谓「自动」只到这里：**你贴一次，之后每一次查询都自动带上**。

### 一键核对：一套房产 × 全部拍卖行（`cross`）

上面 10 家不用再一个个点。给 `cross` 一个 AN 房产（数字 id / slug / 链接），它按顺序问完全部 10 家，一次打印成一张表：

```bash
auction cross 155336
auction cross "jalan-sayang-1-green-residence-43200-cheras-selangor-4" --limit 1
auction cross 155336 --sources arena,rajan,ehsan      # 只问几家
auction cross 155336 --strict                          # 只要共享街道/项目名的强命中
auction cross 155336 --json                            # 给脚本用
```

真实输出（2027-01-05 那套 Green Residence）：

```
Jalan Sayang 1, Green Residence, 43200 Cheras, Selangor
AN 储备价 RM 459,300 · 拍卖 2027-01-05 15:00

  · arena     Arena Auctioneers  无匹配
  ...
  ✅ rajan     Rajan Auctioneers  [1.00] 3940  RM 459,300
              Unit No. C-32-3, Block C, Jalan Sayang 1, Green Residence, 43200 Cheras
              2027-01-05
              https://www.rajanauctioneers.com/viewdetails.php?Id=3940
  ✅ ehsan     Ehsan Auctioneers  [0.51?] AMB7233  RM 360,000
              Unit No. B-13A-03A, Vina Residency, 43200 Cheras
  ⛔ ncm       Ng Chan Mau & Co  Cloudflare WAF 拒绝了这个网络的请求（HTTP 403）
  ✅ praise    Praise Million  [0.90] RHB-270105-1430

10 个来源：3 有命中 / 6 无匹配 / 1 被挡 / 0 出错，共 3 条（强 2 / 弱 1）
```

读法：

- `✅` 有命中 · `·` 无匹配 · `⛔` 被挡（robots/WAF，工具不绕） · `⚠️` 出错 —— **一家被挡不影响其他九家**
- `[0.87]` 是地址相似度；带 `?` 的是**弱命中**：只共享邮区/城市，不是同一栋。上例 ehsan 那条是 Vina Residency，看着像、其实是别处的房，`--strict` 会直接丢掉这类
- praise 按**场次日期**匹配（不是地址），ncm 会用到 `auction ncm login` 存的 Cookie
- 一次全跑约 1–2 分钟（10 家 × 每家 1–2 页 + 礼貌间隔），`--delay` 可以再调慢

bot：`/start` → `🔎 一键核对` → 发房产编号/地址，或直接 `/cross 227984`，或详情页顶部的 `🔎 一键核对全部拍卖行`；先回「⏳ 正在挨个问…」，跑完就地替换成这张表。

### 5. Telegram 机器人

> 从零上手（建 bot、拿 chat id、手机操作、systemd 常驻、排错）见 **[TUTORIAL.zh.md](TUTORIAL.zh.md)**，常用筛选/关注组合见 **[PRESETS.zh.md](PRESETS.zh.md)**。

与 bidnow 版同样用标准库实现 Bot API（长轮询 + inline keyboard + 文件上传），跟 CLI 共用同一套抓取逻辑。机器人界面是中文。

```bash
export TELEGRAM_BOT_TOKEN=123456:ABC...
auction-telegram --check        # 确认 token 有效，打印 @username
auction-telegram                # 启动长轮询
nohup auction-telegram > auction-bot.log 2>&1 &    # 后台常驻
```

**Windows：双击就能跑。** 文件夹里有 `start-bot.bat`，用记事本打开，改这两行，存盘，双击：

```bat
set "TELEGRAM_BOT_TOKEN=8123456789:AAF...xyz"
set "TELEGRAM_ALLOWED_CHATS=123456789"
```

- token 找 [@BotFather](https://t.me/BotFather) 发 `/newbot` 拿。
- chat id 不知道就先留空：直接双击，给 bot 发一句话，它会回「你的 chat id 是 123456789」，填回去再双击。
- 白名单为空 = 谁都能用；填了就只有名单里的人能用。
- 双击后窗口会一直开着（关窗口 = 停 bot），启动横幅里也顺手印了会员登录助手的命令。

| 操作 | 效果 |
|---|---|
| `/start` | 主菜单：搜索 / 筛选 / 拍卖会 / 关注 / 已成交 / 一键核对 / 会员登录，全部是按钮 |
| 直接发 `Mont Kiara` / `227984` | 按关键词（地名、楼盘、房产编号）搜在售 |
| `/search [关键词]` | 搜索列表 |
| `/filter` | 州属 / 类别 / 价格 / 类型 / 排序，按钮点选 |
| 点列表编号按钮 | 打开房产详情 |
| 详情页 `🖼 照片` | 把房产照片发到聊天里 |
| 详情页 `🕘 历史拍卖` | 该房产历次拍卖日期（保留价会员可见） |
| 详情页 `📄 文件` | 把 POS 等文件发到聊天里（匿名时按钮不出现，页面会写明会员专享） |
| `/fairs [YYYY-MM]` | 拍卖会列表，可翻月 |
| 点拍卖会按钮 | 场地、拍卖官、银行、本场房产 |
| 拍卖会详情 `📄 下载传单` | 把 flyer（jpg）发到聊天里 |
| `/calendar [YYYY-MM]` | 哪天有几场拍卖会 |
| `/show 227984` / `/history 227984` | 不看列表直接查 |
| 详情页 `🏛 Ehsan 核对` / `/ehsan 227984` | 用 Ehsan 公开页面补银行、借款人、场地 |
| 详情页 `🔨 Rajan 核对` / `/rajan 227984` | 用 Rajan 公开页面补银行、借款人、场地，并取 POS |
| Rajan 核对页 `📄 POS` | 把 Rajan 公开的 POS PDF 直接发到聊天里 |
| 详情页 `⚡ Vision 核对` / `/vision 227984` | 用 Vision Skybidz 公开页面补银行、借款人、律师，并取 POS |
| Vision 核对页 `📄 POS` | 把 Vision Skybidz 公开的 POS PDF 直接发到聊天里 |
| 详情页 `📋 Leong 核对` / `/leong 227984` | 用 Leong 公开清单补储备价、面积、银行编号、批次 |
| Leong 核对页 `📄 POS 申请` | 打开 Leong 的 POS 申请表（他们的 POS 不公开下载） |
| 详情页 `🏟 Arena 核对` / `/arena 227984` | 用 Arena 公开页面补银行全名、律师行、市场价 |
| Arena 核对页 `📄 POS` | 直接把 Arena 公开的 POS PDF 发到聊天里 |
| 详情页 `📜 Heritage 核对` / `/heritage 227984` | 用 Heritage 公开页面补银行、借款人、拍卖场地与日期 |
| Heritage 核对页 `📄 POS` | 给出 POS PDF 链接（他们的 robots.txt 挡 `/assets`，不代下） |
| 详情页 `🏷 Palma 核对` / `/palma 227984` | 用 Palma 在 BidNow 上的公开页面补银行、借款人、律师行、场地、历次储备价 |
| Palma 核对页 `📄 POS` | 直接把 Palma 公开的 POS PDF 发到聊天里 |
| `/login` / `/session` / `/logout` | 在聊天里导入 AuctionNetwork 会员会话（Silver 及以上）；会员字段和 `📄 文件` 立刻出现，存完删掉你那条消息 |
| `🔑 会员登录` 按钮（`/start` 菜单里） | 全按钮流程：选站点 → `🔗 打开本机登录页` / `🦊 从 Firefox 读取` / `📋 粘贴步骤` / `🔑 会话状态` / `🚪 退出登录`，不用记任何命令 |
| `/ncm login` / `/ncm session` / `/ncm logout` | 在聊天里导入、查看（掩码）、删除 Ng Chan Mau 会话 Cookie；粘贴后 bot 会删掉你那条消息 |
| 还没导入 Cookie 时，`/start` 菜单底部会提一句 | 一句话提示「会员字段还没打开，`/ncm login`」，导入后自动消失（不打扰） |
| 详情页 `🏠 PAH 核对` / `/pah 227984` | 用 Property Auction House 在 eBid 上的公开数据补银行、律师行、储备价、场次 |
| PAH 核对页 `📄 POS` | 直接把 PAH 公开的 POS PDF 发到聊天里 |
| 详情页 `🔔 Praise 核对` / `/praise 227984` | 用 Praise Million 自己的场次表核对参考号 / 场次时间 / 本场套数；再给银行 COS 链接和会员 lot 页（`/auctions/<id>`，要你自己的 Cookie） |
| 详情页 `🏦 NCM 核对` / `/ncm 227984` | 用 Ng Chan Mau 自家清单补他家储备价、原价（降过多少）、面积、有没有 POS；命中后再读详情页补定金、场地、房/卫 |
| `/watch state=Selangor type=Terrace max=300000` | 关注条件，有新上架 / 降价 / 改期就推送 |
| `/watches` / `/unwatch 1` / `/unwatch all` | 管理关注 |

列表每页 5 条，翻页复用已抓取的页面（搜索结果在内存缓存 15 分钟）；点开详情后可以「返回列表」回到原来的位置。

**关注推送**：第一次 `/watch` 只记基线（告诉你当前匹配多少条），之后每轮检查（默认 30 分钟）只推变化：

- 🆕 新上架 — 出现了新的房产页（新 slug）
- 🔻 降价 — 同一房产页的保留价变低（流拍后重新挂出时网站沿用同一页，所以按 slug 就能串起来）
- 📅 改期 — 同一房产页的拍卖日期变了

推送里每条都能点进详情。关注状态存在 `~/.cache/auctionnetwork-cli/watches.json`，重启 bot 不丢。

| 环境变量 | 说明 |
|---|---|
| `TELEGRAM_BOT_TOKEN` | 必填，@BotFather 给的 token |
| `TELEGRAM_ALLOWED_CHATS` | 可选，逗号分隔的 chat id 白名单（私用 bot 建议设置） |
| `AUCTIONNETWORK_TG_DELAY` | 抓站点的请求间隔，默认 `0.3` 秒 |
| `AUCTIONNETWORK_WATCH_INTERVAL` | 关注检查间隔（秒），默认 `1800`；设为 `0` 关闭推送 |
| `AUCTIONNETWORK_TG_STATE` | 关注状态文件，默认 `~/.cache/auctionnetwork-cli/watches.json` |
| `AUCTIONNETWORK_COOKIE` | 可选，会员 Cookie；配上后详情页的银行/拍卖官/描述和文件都按真实内容发送 |
| `AUCTIONNETWORK_CACHE_DIR` | 字典缓存目录，默认 `~/.cache/auctionnetwork-cli` |
| `AUCTIONNETWORK_TG_LOG` | 日志级别，默认 `INFO` |

bot 不落盘、不存用户数据，搜索上下文只在内存里；需要更严的权限就把 bot 设为私有并配白名单。

### 6. 可用的筛选值

```bash
auction lookups          # 州属、类别、拍卖类型、排序方式
auction lookups --refresh   # 重新从站点抓州属/类别
```

### 常用参数

| 参数 | 说明 |
|---|---|
| `--keyword` / `-q` | 房产编号、地址或地点，如 `"Mont Kiara"`、`227984` |
| `--state` | 州属，如 `Selangor`、`Kuala Lumpur` |
| `--category` / `--type` | 类别，如 `"Terrace / Link / Townhouse"` |
| `--min-price` / `--max-price` | 保留价区间（RM） |
| `--listing-type` | `Auction` / `For Sale` / `Private Treaty` |
| `--fair` | 拍卖会 slug，如 `270111-rajanmbb` |
| `--sort` | `auction`（拍卖日期↓，默认）/ `listing`（最新上架）/ `price-asc` / `price-desc` |
| `--page` | 直接看第 N 页（不能和 `--limit`/`--pages` 同用） |
| `--limit` / `--pages` | 抓多少条 / 抓多少页 |
| `--download-photos DIR` | 把每条结果的照片下到 DIR |
| `--json` / `--csv` | 机器可读输出 |
| `--delay` | 请求间隔秒数，默认 0.4 |
| `--cookie` | 可选 Cookie（默认读 `AUCTIONNETWORK_COOKIE` 环境变量） |

## 数据来源

站点是 Laravel 服务端渲染，数据直接写在 HTML 里（没有内嵌 JSON），所以 CLI 用正则从页面抓字段：

| 数据 | 地址 | 页面里的位置 |
|---|---|---|
| 在售拍卖列表 | `https://www.auctionnetwork.com.my/explore?page=N` | `<article class="listing-row">`，12 条/页 |
| 房产详情 | `https://www.auctionnetwork.com.my/properties/<slug>` | `Property Basic Info`、`Full Auction Info`、侧栏 `Auction summary` + `doc-actions` |
| 历次拍卖 | 同上，`Previous Auctions` 区块 | `<table class="mini-table">`（保留价是会员墙） |
| 拍卖会列表 | `https://www.auctionnetwork.com.my/auction-fairs?month=YYYY-MM&day=YYYY-MM-DD` | `<table class="fairs-table">` + 日历 `cal-cell` |
| 拍卖会详情 | `https://www.auctionnetwork.com.my/auction-fairs/<slug>` | `<h1>`、`<dl class="fair-meta">`、`property-card`、`flyer-link` |
| 照片 / 传单 | `/storage/properties/...`、`/storage/auction-fairs/...` | 静态文件，匿名可下 |
| Ehsan 在售清单 | `https://www.ehsanauctioneers.com/Page/allProperty/N` | `thumbnail-property` 卡片，15 套/页，`N` 是 offset 不是页码 |
| Ehsan 单套详情 | `https://www.ehsanauctioneers.com/Page/projectDetails/<ref>` | `<h1 class="title">`、`<div class="ratings">`、`<h4 class="title">字段</h4>` + `<div>: 值</div>` |
| Rajan 在售 / 精选 | `https://www.rajanauctioneers.com/search.php?state=<州>`、`/index.php` | 三种卡片模板：`row list-box`（schema 微数据）、`agile_top_brands_grids`、`details-grid-w3lsagile` |
| Rajan 已结束 | `https://www.rajanauctioneers.com/completed.php` | `agile_top_brands_grids` 卡片，状态写在 `<i class="btn btn-primary">Sold Out</i>` |
| Rajan 单套详情 | `https://www.rajanauctioneers.com/viewdetails.php?Id=<id>` | `<h3 class="page-header">` 类型、`<td>字段</td><th>值</th>` 表格、`a.dl-pos` 指向 POS PDF |
| Vision Skybidz 列表 | `https://www.vsauction.com.my/bidding.php?state=…&property_type=…&keyword=…&p=N` | `div.news-left`（`onclick` 带 id）、`<h4>` 标题/价格、`<li><span>日期/时间/面积` |
| Vision Skybidz 详情 | `https://www.vsauction.com.my/details.php?id=<id>` | `<strong>字段</strong><br>值 行、POS 按钮 `onclick="location.href='upload/….pdf'"` |
| Leong 拍卖日程 | `https://leongauctioneer.com/Listing/GetMyAuctionData` | JSON：`Id` / `BankCode` / `AuctionDateFormatFullCalendar` |
| Leong 列表 | `https://leongauctioneer.com/property-for-auction/IndexLink?page=N&state=&propertyType=&type=` | `a.media-heading` 卡片、`<h5>` 类型、`<p><strong>字段 : </strong>值` |
| Leong POS | `https://leongauctioneer.com/PosRequests/Create/<id>` | 申请表单（姓名/联系），PDF 由对方邮件发送——只给链接 |
| Arena 列表 | `https://arenaauctioneers.com/properties/?addr=&states=&general_type=&bank=&minprice=&maxprice=&page=properties&pg=N` | `a.prc-card-link` 卡片、`span.prc-price`、`span.prc-chip`（日期/银行/LACA） |
| Arena 详情 | `https://arenaauctioneers.com/property/<id>` | `<dt>字段</dt><dd>值</dd>`（Bank / Plaintiff、Firm、Reserve、Market）、`span.pd-tag` |
| Arena POS | `/pos/<id>` → JS 跳到 `/pos-pdf?bank=…&lotid=…&type=none&watermark=true` | 公开 PDF，含借款人姓名 + NRIC |
| Heritage 在售 | `https://www.heritageauctioneers.my/index.php?module=property`（首页「Upcoming Auction Property」） | `div.content-auction-property` 里的卡片：`menu=detail&id=<加密串>`、`Auction Date: dd/mm/yyyy (hh:mm AM)`、`Lot No` |
| Heritage 存档清单 | `index.php?module=property&menu=list&address=&negeri=&jenis=&ms=N` | 5 张/页，700 页；卡片只有类型/城镇/面积/年限/储备价/浏览数 |
| Heritage 详情 | `index.php?module=property&menu=detail&id=<加密串>` | `<h5>字段</h5><table>`（地址、Type、Tenure、Restriction、Lot No.）+ `Auction Details` 区块（银行、借款人、场地、律师行、订金、Reference No.） |
| Heritage POS | `/assets/uploads/pos/<id>-<ts>.pdf` | robots.txt `Disallow: /assets/*`，只给链接 |
| Palma 列表（BidNow 租户） | `https://palma.bidnow.my/properties/auction?state=&property_type=&auction_type=&price_min=&price_max=&auction_date=&property_title=&sort=&page=N` | 内联 JS `var aps = {...}`（`data[]` 里带 `property.full_address`），12 条/页 |
| Palma 详情 | `https://palma.bidnow.my/auction-property/<slug>/<id>`（slug 可省，`/x/<id>` 会 302） | `var ap = {...}`（`plaintiff_assignee`、`ap_lawyer`、`defendant_assignor`、`ap_auction_venue`、`deposit_percent`、`pos_file_path`）+ `var property = {...}`（`full_address`、`market_value`、`aps[]`） |
| Palma 字典 | `https://www.bidnow.my/select2/auction_property/<state\|property_type\|tenure\|auction_type>` | JSON `{results:[{id,text}], pagination:{more}}`，每类 1–2 页；租户子域没有这个路由（404） |
| Palma POS / eFlyer | `https://palma.bidnow.my/files/upload/ap/<id>/…pdf` | 公开下载（HTTP 200，`application/pdf`，不需要登录） |
| PAH（eBid）在拍清单 | `POST https://ebid.auctions.com.my/AuctionBackend/pub/search-property-room-asset` | JSON `result.content[]`：`room{roomName,auctionDate,bank,manualBid}` + `assetProperty{fileReference,lotNum,address,propertyType,size,landType,reservePrice,solicitor,propertyUploadedPOSUuid,status,propertyImages}` |
| PAH 场次 / 银行 | `GET /pub/room/active-room-list`、`GET /bank-config/pub/get-active-room-bank-list` | `roomName`、`auctionDate`（UTC）、`bank{uuid,name,shortName}` |
| PAH POS / 照片 | `GET /asset-property/pub/download-property-pos-file?uuid=`、`…/download-property-image?uuid=` | 公开下载（HTTP 200 `application/pdf`，`content-disposition` 里的文件名即 lot ref） |

筛选参数（`/explore`）：`q`、`state`、`category`、`min_price`、`max_price`、`listing_type`、`auction_fair`、`sort`（`latest_auction` / `latest_listing` / `lowest_price` / `highest_price`）、`page`。

说明：

- 详情页的「完整拍卖资料」（原告/银行、拍卖官、地点、借款人、律师、描述）与文件下载是会员功能，匿名的 `<dd>` 里只有升级链接。解析器对两种形态都支持：匿名时字段为空并标 `(members only)`，带会员 Cookie 时按 `dd` 文本和下载链接原样读出。
- 详情页 URL 用的是 slug，不是编号：`/properties/<slug>`。但页面里有 `Property ID`，`auction show 227984` 会先用关键词搜一次拿到 slug 再进详情。
- 同一房产流拍重挂会沿用同一页（slug 不变，`Previous Auctions` 追加一行），所以关注功能按 slug 去重、按保留价/日期 diff。
- 州属/类别字典缓存在 `~/.cache/auctionnetwork-cli/lookups.json`（7 天），可用 `--refresh` 刷新，或设置 `AUCTIONNETWORK_CACHE_DIR` 改位置。

## 开发

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

结构：

```
src/auctionnetwork_cli/http.py    请求层（UA、gzip、重试、限速、二进制下载）
src/auctionnetwork_cli/parse.py   HTML → 文本 / 金额 / 日期 / 面积 的小工具
src/auctionnetwork_cli/client.py  列表、详情、拍卖会、日历的抓取与字段规范化
src/auctionnetwork_cli/match.py   地址分词与匹配打分（各拍卖行模块共用）
src/auctionnetwork_cli/ehsan.py   Ehsan 拍卖行：公开列表 / 详情解析
src/auctionnetwork_cli/rajan.py   Rajan 拍卖行：列表 / 详情 / POS 下载
src/auctionnetwork_cli/vision.py  Vision Skybidz：带筛选的列表 / 详情 / POS 下载
src/auctionnetwork_cli/leong.py   Leong：拍卖日程 JSON / 列表 / POS 申请链接
src/auctionnetwork_cli/arena.py   Arena：addr 搜索 / 详情 / 公开 POS PDF
src/auctionnetwork_cli/heritage.py Heritage：在售（首页）/ 存档清单 / 详情 / POS 链接
src/auctionnetwork_cli/palma.py   Palma（BidNow 租户）：列表 / 详情 / 历次轮次 / 公开 POS PDF
src/auctionnetwork_cli/ncm.py     Ng Chan Mau：列表卡片 / 关键词过滤 / 地址打分 / 详情页（含会员视图）
src/auctionnetwork_cli/session.py 你导入的会话 Cookie：解析 / 0600 落盘 / 自动带上
src/auctionnetwork_cli/pah.py     PAH（ebid.auctions.com.my）：在拍清单 / 场次 / 银行 / 公开 POS
src/auctionnetwork_cli/praise.py  Praise Million：场次表 + 银行 COS 链接 + 会员 lot 页（/auctions/<id>，只读你自己的会话，PDF 只给链接）
src/auctionnetwork_cli/cli.py     命令行与输出格式（search/show/history/photos/docs/fairs/fair/fair-for/calendar/lookups/ehsan/rajan/vision/leong/arena/heritage/palma/pah/ncm/praise）
src/auctionnetwork_cli/tg/api.py  Telegram Bot API（getUpdates / sendMessage / sendPhoto / sendDocument）
src/auctionnetwork_cli/tg/ui.py   消息文本与 inline keyboard
src/auctionnetwork_cli/tg/store.py 搜索会话缓存（分页不重复抓）
src/auctionnetwork_cli/tg/watch.py 关注订阅、快照 diff、状态持久化
src/auctionnetwork_cli/tg/bot.py  命令与按钮的分发逻辑
```

测试里的 HTML fixture 是从真实页面截下来的（列表页、详情页、有历史的详情页、拍卖会表格、拍卖会详情），所以解析改动可以直接离线验证。

## 注意

- 请遵守站点条款与 `robots.txt`（站点允许抓取，只挡 AI 训练爬虫），保持默认请求间隔。
- 十一个来源的 `robots.txt` 我逐个查过，实际规则和本工具访问的路径对照如下（UA 是普通 Chrome，命中的是 `User-agent: *` 那组）：

  | 站点 | robots.txt | 对 `*` 的规则 | 我们访问的路径 | 结论 |
  | --- | --- | --- | --- | --- |
  | auctionnetwork.com.my | 200 | `Allow: /` + `Content-Signal: search=yes,ai-train=no,use=reference` | `/properties/…`、`/fairs`、`/calendar`、`/storage/…`（登录态才取） | 允许 |
  | ehsanauctioneers.com | 200 | `Disallow: /upload/`、`/adsFile/`、`/ads/`、`/ads.zip` | 只抓 `/Page/…`；`/upload/` 只作为图片 URL 出现在页面里，从不请求 | 允许 |
  | rajanauctioneers.com | 404 | 无规则 | 首页、在售/已结束、详情、POS PDF | 无限制 |
  | vsauction.com.my | 200 | 无 `*` 规则（只有 Content-Signal 说明） | `bidding.php`、`details.php`、`upload/*.pdf` | 允许 |
  | leongauctioneer.com | 404 | 无规则 | `/Listing/GetMyAuctionData`、`/property-for-auction/…` | 无限制 |
  | arenaauctioneers.com | 200 | 见下 | `/properties/`、`/property/<id>` | 允许 |
  | heritageauctioneers.com.my | 200 | `Disallow: /assets/*`（其余没有规则） | `index.php?module=property…`（列表/详情） | 允许；`/assets/uploads/pos/*.pdf` 在 `Disallow` 里，只给链接 |
  | palma.bidnow.my | 200 | `Disallow: /beta/`（BidNow 自己的，其余全放） | `/properties/auction`、`/auction-property/…`、`/files/upload/ap/…pdf` | 允许 |
  | ebid.auctions.com.my | 200 | 无 `User-agent` 规则（只有 Cloudflare 的 content-signal 注释） | `/AuctionBackend/pub/…`、`/AuctionBackend/asset-property/pub/…` | 允许 |
  | ngchanmau.com | 200 | `Allow: /` + `Content-Signal: search=yes,ai-train=yes,use=reference`；一批具名 AI 爬虫（Perplexity-User、Claude-User、ChatGPT-User、FireCrawl…）整站 `Disallow: /` | `/property`、`/property/?page=N`、`/property/search`（只读卡片） | 允许；整站另有 Cloudflare WAF，被封时不绕过 |
  | praisemillion.com.my | 200 | `Disallow: /search`、`/admin/`、`/api/`、`/*.pdf`、`/vehicles`、`/properties`、`/marketings`、`/events/`、`/index.php`；`Crawl-delay: 10` | 读 `/events` 与 `/legal-owners/cos`；`/auctions/<id>` 只在你有会话时读（游客被站方 302 到 /login）；`/properties`、`/events/<id>`、`/*.pdf` 从不请求 | 严格按规则执行 |

- 关于 Arena：`robots.txt` 里**没有“路径级”的 AI 爬虫规则**。给 AI 爬虫的那 30 多组（GPTBot、ClaudeBot、CCBot、Bytespider、Google-Extended、MistralAI-Training 等）每组都是 `Disallow: /`，也就是**整站**，而且只约束这些具名 UA —— 本工具发的是普通 Chrome UA，不是这些产品 token，所以那 30 多组对我们不生效。约束本工具的是 `*` 那组：一段 Cloudflare 托管的 `Allow: /` + `Content-Signal`，另一段站点自己的白名单（`/properties`、`/property/`、`/listing`、各州 `*-listing`、`/media/property/` 等）+ `Disallow: /bid-register-lot` + 末尾 `Disallow: /`。
- 按 RFC 9309 合并两组 `*` 后做最长匹配、平手时 allow 胜，`Allow: /` 与 `Disallow: /` 同长度 → `/pos/<id>`、`/pos-pdf` 对本工具是**允许**的；真正被挡的只有 `/bid-register-lot`，本工具从不请求它。所以 `auction arena pos <lot>` 默认直接把 PDF 下下来（`-o` 指定目录），bot 的 `📄 POS` 也直接把文件发到聊天里。想要“只看链接、由浏览器下载”的保守模式就加 `--link`。
- 需要说明的是：robots.txt 判断的是**发请求的客户端**，不是“谁想读”。本工具是脚本发的 HTTP 请求（带普通浏览器 UA），属于 `*` 管辖；具名 AI 爬虫那 30 多组之所以不适用，是因为它们只匹配特定产品 token，而不是因为“读它的不是机器人”。另外站点把 `/pos-request` 特意 `Allow` 却没列 `/pos-pdf`，从白名单看像是只想公开申请页；这一层是站点自己的 robots 写得自相矛盾（`Allow: /` 与 `Disallow: /` 并存），按标准以最长匹配 + allow 优先为准，此处按标准执行。
- 关于 PAH 的两套站点：拍卖数据在 `ebid.auctions.com.my`，它的 `robots.txt` 只有一段 Cloudflare content-signal 注释（`search` / `ai-input` / `ai-train` 的说明），**没有任何 `User-agent` 规则**，所以我们读的 `/AuctionBackend/...` 都没有被限制。官网 `www.auctions.com.my` 是 Next.js，它的 `robots.txt` 反而很严：`Disallow: /api/`、`/_next/`、`*.json`、`/*?*`（所有带查询串的 URL），所以本工具**从不请求官网**（它的搜索页是纯前端渲染，带了查询串也抓不到东西）；能用的公开入口只有 `urllist.txt` / `sitemap.xml`，但那些页面缺银行/日期/POS，价值不如 eBid 的 API。
- 关于 Ng Chan Mau：`robots.txt` 对 `*` 是 `Allow: /`，具名 AI 爬虫那批都是整站 `Disallow: /`（只匹配它们自己的产品 token，本工具发的是普通 Chrome UA 的脚本请求）。但他们的网站整站套 Cloudflare WAF：从这台机器请求 `/property`、`/property/search`、连 `cdn.ngchanmau.com` 的图片都是 `403 Sorry, you have been blocked`（只有 `robots.txt` 放行）。这是来源网络被防火墙拦，不是 robots 限制，本工具**不做任何绕过**（不解 JS challenge、不伪装 TLS 指纹、不换别人家的 UA），只把它变成可读的报错 + `--html` 离线解析通道。能读两层：列表卡片（储备价、原价/降价、`Auc Doc`、面积、地契）和详情页（定金、场地+地址、房/卫、项目资料、JSON-LD 里的场次时间）。`Plaintiff / Assignee`、`Defendant / Assignor`（以及登录后才出现的 `Reference No.` 和门牌号）是会员字段：在线抓取只显示 `🔒`，你自己另存的登录页面默认就会解析出这些字段（网络抓取仍然匿名，不登录、不代取）；POS 是 `POST /property/pos-request` 的申请表，不是公开文件，所以没有 `pos` 子命令。
- 关于 Praise Million：`praisemillion.com.my` 的 `robots.txt` 是这个项目里**限制最严的一家** —— `/properties`（房源列表与详情）、`/events/<id>`（场次清单）、`/*.pdf`（POS、传单）全部 `Disallow`，还带 `Crawl-delay: 10`。允许的路径里，`/events` 给场次（参考号 / 时间 / 套数 / 场地），`/legal-owners/cos` 给每家银行的 Conditions of Sale 链接，`/auctions/<id>` 是**会员页**：robots 允许，但站方对游客直接 `302` 到 `/login`，所以只有你自己导入 Praise Cookie 之后才读 —— 工具不登录、不绕限制。PDF 一概不下载，只把链接给你，点开用浏览器自己下。
- 关于 Palma：`palma.bidnow.my` 的 `robots.txt` 就是 BidNow 主站那份 —— `User-agent: *` 只有 `Disallow: /beta/`，`/properties/auction`、`/auction-property/…` 和 `/files/upload/ap/…pdf` 都不在限制里，所以 POS 默认直接下载（`--link` 可只给链接）。POS 是公开文件（匿名 HTTP 200 `application/pdf`，没有水印），和 AuctionNetwork 上会员才能下载的原件是两回事 —— 本工具不碰拍卖行的会员内容，只读每家自己公开的那份。
- 关于 Heritage：`robots.txt` 只有 `User-agent: *` 一组，`Disallow: /assets/*`，其余路径默认允许。POS PDF 全部落在 `/assets/uploads/pos/`，正好被挡，所以 `auction heritage pos` 只打印链接（由浏览器打开），bot 里也是 URL 按钮，不代下载。
- `auctionfair.my` 和 Arena 一样是 Cloudflare 那套 `Content-Signal: search=yes,ai-train=no,use=reference` + 具名 AI 爬虫整站 `Disallow`。这个工具是查房用的：读公开页面、抽字段、给人看，不把内容拿去训练模型，所以跟 `ai-train=no` 不冲突；请求间隔默认 0.5s。
- 数据仅作参考，实际以拍卖官、银行与 POS（Proclamation of Sale）为准。
- 页面结构变化时解析会拿到空字段或直接报 `NotFound`，调整 `client.py` 里的正则即可（fixture 在 `tests/fixtures/`）。

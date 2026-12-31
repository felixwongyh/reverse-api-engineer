# 预设配置清单（`/filter` 点选版 + `/watch` 一句话版）

挑一条复制进 Telegram 就能用。每条都给「一句话命令」「点选路径」「CLI 等价命令」三种写法。
数量是 **2026-12-30** 在站点上跑出来的真实结果（`Auction` 类型），之后会变，只作参考。

---

## 先记住四件事

1. **`/watch` 支持行内参数**，比 `/filter` 的固定档位精确：

   ```
   /watch state=Selangor type=Terrace / Link / Townhouse max=300000
   ```

   可用字段：`kw` `state` `type`（=类别）`min` `max` `listing` `fair` `sort`。
   带空格的类别名不用加引号，会一直读到下一个 `key=value`。

2. **行内参数会覆盖 `/filter`**；不带参数的 `/watch` 才用当前 `/filter` 条件。

3. **类别名按站点的写法**（8 选 1）：

   ```
   Apartment/ Condo/ SOHO
   Factory/ Warehouse/ Workshop
   Flat
   Hotel/ Resort/ Clubhouse
   Land
   Semi Detached/ Bungalow/ Villa
   Shop/ Office/ Retail
   Terrace / Link / Townhouse
   ```

   大小写不敏感，写一半（`type=Terrace`、`type=condo`）也能模糊匹配到唯一一项。

4. **价格只写数字**：`max=300000`、`min=1000000`。`RM` 和逗号会被自动去掉。

---

## 配方 A：雪兰莪排屋 ≤ RM300k（自住找房主力）

目前 **65 条**。

```
/watch state=Selangor type=Terrace / Link / Townhouse max=300000
```

点选路径：`/filter` → `📍 州属` 选 `Selangor` → `🏢 类别` 选 `Terrace / Link / Townhouse`
→ `💰 价格` 选 `≤ RM300k` → `✅ 查看结果`。

CLI：

```bash
auction search --state Selangor --category "Terrace / Link / Townhouse" \
  --max-price 300000 --sort price-asc --limit 30
```

---

## 配方 B：雪兰莪廉价屋 / 组屋 ≤ RM150k（预算更紧）

目前 **7 条**。数量少但基本都是真便宜货，适合先看一圈再决定要不要盯。

```
/watch state=Selangor type=Flat max=150000
```

CLI：

```bash
auction search --state Selangor --category Flat --max-price 150000 --sort price-asc
```

---

## 配方 C：雪兰莪公寓 ≤ RM500k（投资/出租）

目前 **429 条**。条件宽，建议加 `--sort price-asc` 看最便宜的。

```
/watch state=Selangor type=Apartment/ Condo/ SOHO max=500000
```

CLI：

```bash
auction search --state Selangor --category "Apartment/ Condo/ SOHO" \
  --max-price 500000 --sort price-asc --limit 40
```

---

## 配方 D：吉隆坡公寓 ≤ RM1M

目前 **210 条**。

```
/watch state=Kuala Lumpur type=Apartment/ Condo/ SOHO max=1000000
```

CLI：

```bash
auction search --state "Kuala Lumpur" --category "Apartment/ Condo/ SOHO" \
  --max-price 1000000 --limit 40
```

---

## 配方 E：槟城公寓 ≤ RM500k

目前 **97 条**。

```
/watch state=Penang type=Apartment/ Condo/ SOHO max=500000
```

CLI：

```bash
auction search --state Penang --category "Apartment/ Condo/ SOHO" --max-price 500000
```

---

## 配方 F：柔佛排屋 ≤ RM300k（新加坡通勤圈）

目前 **54 条**。

```
/watch state=Johor type=Terrace / Link / Townhouse max=300000
```

CLI：

```bash
auction search --state Johor --category "Terrace / Link / Townhouse" --max-price 300000
```

---

## 配方 G：雪兰莪土地（看地不看房）

目前 **27 条**。

```
/watch state=Selangor type=Land
```

CLI：

```bash
auction search --state Selangor --category Land --csv > selangor-land.csv
```

土地卡片上的 `Land Area / Built Up` 前半段就是地契面积，`show` 里会分别列「土地 / 建筑」。

---

## 配方 H：雪兰莪店铺 / 办公室（收租）

目前 **40 条**。

```
/watch state=Selangor type=Shop/ Office/ Retail
```

CLI：

```bash
auction search --state Selangor --category "Shop/ Office/ Retail" --sort price-desc --limit 20
```

---

## 配方 I：雪兰莪半独立 / 洋房 ≥ RM1M（高端盘）

目前 **47 条**。用 `min` 过滤，再用 `price-desc` 看天花板。

```
/watch state=Selangor type=Semi Detached/ Bungalow/ Villa min=1000000
```

CLI：

```bash
auction search --state Selangor --category "Semi Detached/ Bungalow/ Villa" \
  --min-price 1000000 --sort price-desc --limit 20
```

---

## 配方 J：雪兰莪厂房 / 仓库

目前 **2 条**（货少，适合挂着等新盘）。

```
/watch state=Selangor type=Factory/ Warehouse/ Workshop
```

CLI：

```bash
auction search --state Selangor --category "Factory/ Warehouse/ Workshop"
```

---

## 配方 K：盯某场拍卖会（同一个拍卖官/银行集中放盘）

拍卖会 slug 在 `auction fairs --month 2027-01` 的 `fair` 列（或网站 URL）里，例如 `270111-rajanmbb`。

```
/watch fair=270111-rajanmbb
```

CLI：

```bash
auction fairs --month 2027-01                       # 找 slug
auction fair 270111-rajanmbb                        # 场地 / 拍卖官 / 房产 / 传单
auction search --fair 270111-rajanmbb --sort price-asc
```

想每天被告知“今天有几场、在哪里”，用 `/calendar`：

```
/calendar 2027-01
```

---

## 配方 L：按房产编号直接查（别人发你一个编号）

```
/show 227984
/history 227984
```

CLI：

```bash
auction show 227984                 # 含 Full auction info（匿名显示会员专享）
auction history 227984
auction photos 227984 -o ./photos
auction docs 227984 -o ./docs       # POS 等文件（需要会员 Cookie）
```

编号是网站详情页里的 `Property ID`，不是 URL 里的数字串（URL 用的是 slug）。

## 配方 M：拿 Heritage 的在售清单补银行 / 借款人 / 场地

Heritage 首页那 8 条就是本轮在拍，详情页有银行、借款人、拍卖日期与场地、律师行，还有 POS 直链：

```bash
auction heritage upcoming                                   # 本轮全部（日期 / 时间 / 储备价 / 地点）
auction heritage list --address AMANJAYA                    # 存档清单按地址找（用单词最灵）
auction heritage list --state Kedah --pages 3                # 5 条/页，--pages 连着翻
auction heritage show "kFcUrywIXKcq//g5s0G7Ig=="            # 单条完整记录
auction heritage pos  "kFcUrywIXKcq//g5s0G7Ig=="            # 只给 POS 链接
auction heritage match 227984                               # 用 AN 这套房反查 Heritage
```

bot：详情页 `📜 Heritage 核对` 按钮，命中行点 `📄 POS` 会打开 PDF 链接（他们的 robots.txt 挡 `/assets`，不代下）。

注意 id 是加密串，带 `/` 和 `+`，命令行要加引号；同一个 id 只在自己那个 `menu` 下有效，`show` 会自动两种都试。

---

## 配方 N：拿 Palma（BidNow 租户）的在售清单补银行 / 借款人 / 律师行 / POS

Palma 自己在 BidNow 上开庭，公开数据比它在 AuctionNetwork 上的挂牌多：银行、借款人、律师行、场地、订金，还有历次每一轮的储备价和 POS PDF。

```bash
auction palma list                                   # 在售 118 条，12 条/页
auction palma list --state Penang --max-price 400000  # 槟城 ≤ RM400k
auction palma list --type "Link House / Townhouse / Terrace House" --sort price
auction palma list --date 2027-01-20 --pages 2        # 某一天在拍的全部
auction palma show 294224                            # 银行 / 借款人 / 律师行 / 场地 / 订金 / 轮次
auction palma history 294224                         # 只列历次日期 + 储备价（看降价幅度）
auction palma pos 294224 -o ./pos                    # POS PDF 直接存下来（公开文件）
auction palma match 227984                           # 用 AN 这套房反查 Palma
auction palma lookups                                # 州属 / 类型 / 年限 / 拍卖类型字典（写错值时也会列出来）
```

bot：详情页 `🏷 Palma 核对` 按钮，命中行点 `📄 POS` 直接把 PDF 发进聊天。

筛选值必须用站点的原话（比如 `Terrace` 是 `Link House / Townhouse / Terrace House`）；写错时 BidNow 会**静默忽略**，CLI 会先核对字典并报错。

---

## 配方 O：拿 Property Auction House（eBid）的在拍清单补银行 / 律师行 / POS

PAH 自己开 eBid 平台，公开 API 给得挺全：银行、律师行、储备价、Lot No.、场次，还有 POS PDF（文件里才有借款人名字和拍卖条款，官网那份是会员专享）。

```bash
auction pah rooms                                     # 先看接下来有哪些场次（日期 / 银行 / 几套）
auction pah list --keyword "Shah Alam"                # 地址子串，大小写不敏感
auction pah list --bank "Public Bank" --date 2027-01-05
auction pah list --ref PAH42520                       # 按编号找
auction pah banks                                     # 现在在替哪几家银行拍
auction pah show "PAH42549(3)"                        # 银行 / 律师行 / 储备价 / 场次 / 状态
auction pah pos "PAH42549(3)" -o ./pos                # POS PDF 直接存（公开文件）
auction pah match 227984                              # 用 AN 这套房反查 PAH
```

bot：详情页 `🏠 PAH 核对` 按钮，命中行点 `📄 POS` 直接把 PDF 发进聊天。

两个注意点：**只列还在筹备中的场次**（场次跑完 lot 就消失，查历史要回 `auction history`）；时间接口给的是 UTC，CLI 已换算成马来西亚时间。银行筛选传的是 UUID，写错银行名会被服务端静默忽略，所以 CLI 先查字典、写错直接报错。

---

## 配方 P：核对 Praise Million 的场次（古晋 / 东马房源）

Praise Million 只在自家站开拍，而且把 `/properties`、`/events/<id>`、`/*.pdf` 全挡在 robots.txt 外（还要求 `Crawl-delay: 10`）。能读的只有 `/events` 场次表，但那张表信息密度不低：参考号 = 银行 + 日期 + 时间。

```bash
auction praise events                  # 在售房产场次（--type all 连车拍）
auction praise show AMB-270106-1100    # 单场：时间 / 套数 / 银行 / eBidding / 场地
auction praise find 227984             # AN 这套房落在哪一场（日期 + 时间对）
auction praise cos --bank MBB          # 该银行卖家的 Conditions of Sale 链接（公开页，只给链接）
auction praise auction 1279            # 会员 lot 页：字段 + POS 链接（要先 auction praise login）
```

bot：详情页 `🔔 Praise 核对`，命中行点「链接」直接开他们的场次页（本工具不代下 PDF）。

东马房源（古晋 / 美里 / 诗巫）在 AN 上的银行字段常年是空的，用这个场次表能补回「哪家银行在哪天几点开拍」。

---

## 配方 Q：核对 Ng Chan Mau 的储备价和降价（全马，尤其 Shah Alam / Puchong / KL）

Ng Chan Mau（`ngchanmau.com`）的 `robots.txt` 对普通客户端是 `Allow: /`，整站另有 Cloudflare WAF —— 机房网络会被 403 挡掉，家用/公司网络正常。能读的是他们的 `/property` 列表卡片，每张卡片带**他家自己的储备价**、**降价前的原价**（划线那个）、面积、地契和 `Auc Doc`（有没有 POS）。

```bash
auction ncm list                        # 第 1 页 12 条
auction ncm list --keyword Puchong      # 他们服务端的关键词过滤
auction ncm list --page 5 --max-price 300000
auction ncm find 227984                 # 拿 AN 的地址当关键词，按整段地址打分
auction ncm show 155336/Suria-Residence-Cheras-Selangor   # 单套：定金 / 场地 / 房卫 / 项目资料
auction ncm find 227984 --detail        # 命中后打开他们的详情页
auction ncm list --html saved.html      # 被 WAF 挡住时：解析浏览器里存下来的页面
auction ncm show 155336 --html 登录后另存.html            # 你自己登录的页面：银行 / 借款人 / 参考号 / 门牌（默认就读）
auction ncm login                                        # 一次性导入你自己的会话 Cookie，之后自动带
auction ncm session                                      # 看存了哪些 Cookie（值只显示前 4 位）
```

bot：详情页 `🏦 NCM 核对`，命中行点「网页」开他们的详情页（POS 在他们页面上，本工具不代下）。

会员字段（银行 / 借款人 / `Reference No.` / 门牌号）只在你**自己登录后另存**的页面上存在，喂给 `--html` 就默认读出来（`--no-member` 可跳过）；想在线跑就 `auction ncm login` 导入一次自己浏览器的会话 Cookie（存在 `~/.config/auctionnetwork/ncm-cookie`，0600），之后自动带上；工具不代登录。`Defendant / Assignor` 是个人姓名，别外传。

用法要点：AN 的储备价是「这场拍卖的底价」，NCM 卡片上的原价是「他们自己上一轮挂的价」，两个并排就知道这套被砍了几轮。卡片上出现 `Auc Doc` 只说明有 POS，文件本身要点进他们的详情页看。

---

## 配方 R：一键核对全部拍卖行（`cross`）+ 5 套真实房产实测

以前是一套房子点 10 次。现在一条命令问完 10 家，只回一张表：

```bash
auction cross 155336                                   # 数字 id
auction cross "jalan-sayang-1-..."                     # slug
auction cross 155336 --sources arena,rajan,leong       # 只问这几家
auction cross 155336 --strict                          # 只要强命中（共享街道/项目名）
auction cross 155336 --json > cross-155336.json        # 存档/对比
```

**怎么挑 3–5 套来试**（命中率最高 → 最低）：

1. 拍卖日期在 **未来 2 周内** 的（其他拍卖行也挂同一场，交叉概率最高）；
2. 标题里带**楼盘名**的（`Green Residence`、`Damai Hillpark` 比只写路名好命中）；
3. 大马主要州属（雪兰莪 / 吉隆坡 / 柔佛 / 槟城）——小地方的盘别家通常不上；
4. 太远的（3 个月后）基本只有 AN 自己有。

```bash
# 1) 取几套
auction search --state Selangor --keyword Cheras --limit 5
# 2) 批量跑（每套 1–2 分钟）
for id in 155336 227984 230118; do auction cross "$id" --limit 1; done
```

**5 套真实房产的实测结果**（2026-12-30，从机房网络跑，Ng Chan Mau 全程被 WAF 挡）：

| AN 房产 | AN 储备价 / 拍卖日 | 命中的拍卖行 | 结论 |
|---|---|---|---|
| Jalan Sayang 1, Green Residence, 43200 Cheras | RM 459,300 · 2027-01-05 15:00 | **rajan [1.00]** ref 3940，RM 459,300，同一天<br>**praise [0.90]** RHB-270105-1430（同场次）<br>ehsan [0.51?] AMB7233 = Vina Residency（**别的楼盘**） | 强 2 / 弱 1 |
| Damai Hillpark, Jalan Damai Perdana 6/1F, 56000 Cheras | RM 430,000 · 2027-01-11 12:00 | **leong [1.00]** ref 14884，RM 430,000，同一天 | 强 1 |
| Pangsapuri Sering Casuarina, Jalan Sg. Sering 3, 43200 Cheras | RM 196,830 · 2027-03-24 | palma [0.51?]、rajan [0.59?]、leong [0.55?] —— 全是同邮区的**别**的楼盘 | 强 0 / 弱 3 |
| Angkasa Condominium, Jalan Puncak Gading, 56000 Cheras | RM 324,000 · 2027-03-18 | 无 | 0 |
| Jalan Desa Wangsa, Taman Desa Wangsa, 43200 Cheras | RM 220,000 · 2027-02-23 | ehsan [0.55?] 又是那套 Vina Residency | 强 0 / 弱 1 |

读到三件事：

- **同一条街、同一个储备价** 时相似度直接 1.00，这类才值得点进去；
- 带 `?` 的几乎都是「同一邮区、别的楼盘」（43200 Cheras 特别容易撞），`--strict` 一开就清干净；
- **日期越远，别家越不会挂**：2027-03 的两套全空，2027-01 的两套都有 1.00 命中。

## 组合技巧

- **先宽后窄**：先 `/search Selangor` 看总数（目前 956 条），再加 `--max-price` 收窄。
- **价格排序**：`--sort price-asc` 找最便宜，`price-desc` 看高端。默认 `auction` 是按拍卖日期从近到远。
- **CSV 落地**：`auction search ... --csv > out.csv`，字段是平的，可以直接丢进 Excel。
- **批量下照片**：`auction search --state Penang --limit 10 --download-photos ./photos`（没有照片的房产会跳过，网站上大多数盘只有 1 张图）。
- **批量下传单**：`auction fairs --month 2027-01 --download-flyers ./flyers`（会逐场进详情页，36 场大概要一两分钟）。

---

## 已知边界

- 卡片上没有拍卖时间、类别、房号——进 `show` 才有（时间形如 `11.00AM`，CLI 会转成 `11:00`）。
- 详情页的「完整拍卖资料」和文件是会员功能，匿名 `<dd>` 里只有升级链接；`show` 会逐项标 `(members only)`，带会员 Cookie 时按真实值输出。
- 历次拍卖只公开日期，保留价显示为会员墙；`history` 里写的是「会员可见」。
- 过滤参数里 `state` 在拍卖会列表页**不生效**（站点忽略它，返回全量），所以 `fairs` 没有 `--state`。

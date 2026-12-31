# e-Lelong 使用教程

马来西亚高等法院拍卖网站 [e-Lelong](https://elelong.kehakiman.gov.my/BidderWeb)，命令行 + Telegram 双通道，
一条命令下载「拍卖公告」（Proclamation of Sale，简称 POS）。

> 注意：该站只对马来西亚 IP 开放。沙箱里连不上，所以全部接口是从两份 HAR 抓包反推出来的。

## 一、反推出来的接口

| 环节 | 请求 |
|---|---|
| 会话 | `GET /BidderWeb/Home/Index` → 下发 `ASP.NET_SessionId`，页面里带 `__RequestVerificationToken` |
| 搜索 | `POST /BidderWeb/Home/SearchAuction`（表单，`X-Requested-With: XMLHttpRequest`）→ JSON `{auctions, totalCount}` |
| 详情 | `GET /BidderWeb/Home/Detail/{RowId}` → HTML，POS 文档 ID 藏在内联脚本里 |
| POS 文件 | `GET https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx?DocumentID={guid}` |

搜索请求体：

```
__RequestVerificationToken=...&state=0&priceRange=0&landUsed=0
&restrictionInInterest=0&tenure=0&auctionDate=&propertyAddress=cheras&pageIndex=0&pageSize=20
```

筛选码（从页面下拉菜单里读出来的）：

- `state`：0 全部 · 2 吉隆坡 · 4 布城 · 5 柔佛 · 6 吉打 · 7 吉兰丹 · 8 马六甲 · 9 森美兰 · 10 彭亨 · 11 槟城 · 12 霹雳 · 13 玻璃市 · 16 雪兰莪 · 17 登嘉楼
- `priceRange`：0 全部 · 500000（≤50万）· 1000000（50万–100万）· 10000000（100万–1000万）· 10000001（>1000万）
- `landUsed`：0 全部 · 1 农业 · 2 建筑 · 3 商业 · 4 住宅 · 5 其他
- `restrictionInInterest`：0 全部 · 1 土著单位 · 2 马来保留地 · 3 其他
- `tenure`：0 全部 · 1 永久地契 · 2 租赁地契
- `auctionDate`：`dd/mm/yyyy`；`pageIndex` 从 0 开始

## 二、安装

```bash
cd elelong-cli
python3 -m venv .venv
. .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .
```

## 三、命令行

```bash
elelong search -s Selangor -k cheras
```

```
page 1/1 · 10 auction(s)
ID       AUCTION          PRICE        DEP   STATE            TYPE           ADDRESS
99316    2027-01-05T09:00 RM660,000    10%   Selangor         Terrace        No. 33, Jalan Damai Perdana 7/1D...
99586    2027-01-07T09:00 RM480,000    10%   Selangor         Terrace        No. 38, Jalan Damai Perdana 3/3A...
```

常用参数：

```bash
elelong search -s Selangor --range "<=500k" --land-use residential --tenure freehold
elelong search -k cheras --all --csv > cheras.csv     # 翻完所有页导出
elelong show 99586                                     # 详情卡
elelong pos 99586 -o ./pos                             # 下载 POS
elelong lookups                                        # 查看所有可用的筛选值
```

`show` 和 `pos` 既能接受 ID，也能直接贴网址：
`elelong pos https://elelong.kehakiman.gov.my/BidderWeb/Home/Detail/99586`。

## 四、Telegram 机器人

```bash
export ELELONG_TG_TOKEN=123456:ABC...   # 找 @BotFather 要
elelong-telegram
```

- 直接发文字 → 按地址搜索
- `/filter` → 州属 / 土地用途 / 地契 / 价格 按钮，选完按 **Cari**
- 点数字按钮 → 详情卡；按 **📄 POS** → 机器人直接把 PDF 发给你
- `/pos 99586` → 也可以直接按 ID 要 POS
- `/watch cheras` → 新上架、降价自动推送（`/watches` 查看，`/unwatch <key>` 删除）

监控记录存在 `.elelong-watches.json`，默认每 15 分钟查一次。

## 五、测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
Ran 65 tests ... OK
```

测试用 `tests/fixtures/` 里从真实页面裁剪出来的样本，会话 token 和业主姓名已替换。

# e-Lelong 使用教程

马来西亚高等法院拍卖网站 [e-Lelong](https://elelong.kehakiman.gov.my/BidderWeb)，命令行 + Telegram 双通道，
一条命令下载「拍卖公告」（Proclamation of Sale，简称 POS）。

> 两个坑要分清：**网站每晚 8 点到次日早上 6 点（马来西亚时间）关机维护**；另外境外 IP 也连不上。
> 先跑 `elelong check`，它会告诉你当前是哪个原因。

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

## 三、先自检

```bash
elelong check
```

```
Malaysia time: 2027-01-01 09:12
home page: ok, 41,880 bytes, session token found
search: ok, 8 result(s) for 'cheras'
  first: #99316 · RM660,000 · No. 33, Jalan Damai Perdana 7/1D, …
```

三条都对就说明会话、搜索都通了。报错时会提示是「关机时段」还是「网络不通」。

## 四、命令行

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
elelong show 99586                                     # 详情卡（含法院、银行、业主）
elelong pos 99586 -o ./pos                             # 下载 POS
elelong pos 99316 99586 100235 -o ./pos                # 一次下多份
elelong photos 99586 -o ./photos            # 只抓这套房自己的照片
elelong photos 99586 -o ./photos -v         # 顺便打印每张图的来源和网址                       # 下载房产照片
elelong export -s Selangor --range "<=500k" -o ./selangor   # 整批导出
elelong lookups                                        # 查看所有可用的筛选值
```

文件按编号命名（`99586 - Perisytiharan Jualan (20201222) +@001.pdf`、`99586-1.jpg`），
批量下载不会互相覆盖。

### 整批导出

```bash
elelong export -s Selangor -k cheras -o .\cheras
```

```
8 listing(s) → cheras\listings.csv
[1/8] #99316 pos 99316 - Perisytiharan Jualan (20201222) +@001.pdf
...
POS: 8 new, 0 already there, 0 failed → cheras
```

导出后目录结构：

```
cheras\
├── listings.csv     编号、日期、底价、定金、州属、类型、地契、地址、案号、链接
├── listings.json    完整字段
├── pos\             每套房源一份 PDF
└── photos\          加 --photos 才有
```

- `--no-pos` 只出索引
- `--photos` 连照片一起下
- `--dry-run` 只写索引，不下载
- **重复跑会跳过已下载的文件**，所以可以挂计划任务每天跑

### 用 3 个真实房源自测

```bash
elelong show 99316      # 排屋 Bandar Damai Perdana，RM660,000
elelong show 99586      # 同区排屋，RM480,000
elelong show 100235     # Taman Sri Cheras 排屋，RM690,000
elelong pos 99316 99586 100235 -o ./pos
elelong photos 99586 -o ./photos            # 只抓这套房自己的照片
elelong photos 99586 -o ./photos -v         # 顺便打印每张图的来源和网址
```

`show` 和 `pos` 既能接受 ID，也能直接贴网址：
`elelong pos https://elelong.kehakiman.gov.my/BidderWeb/Home/Detail/99586`。

## 五、Telegram 机器人（Windows 双击启动）

**第一步**：双击 `start-bot.bat`。它会自动生成 `bot.env` 并用记事本打开。

**第二步**：在 `TELEGRAM_BOT_TOKEN=` 后面粘贴 token（找 [@BotFather](https://t.me/BotFather) 发
`/newbot` 拿），保存，关掉记事本。

**第三步**：再双击一次 `start-bot.bat`。窗口会一直开着显示日志，按 Ctrl+C 停止。

`bot.env` 里的配置项：

| 键 | 默认值 | 说明 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | **必填**，机器人 token |
| `ELELONG_WATCH_INTERVAL` | `15` | 多少分钟检查一次监控 |
| `ELELONG_STATE` | `.elelong-watches.json` | 监控记录存哪里 |
| `ELELONG_POLL_TIMEOUT` | `30` | 收消息超时秒数 |
| `ELELONG_COOKIE` | — | 站点要求 cookie 时才填 |

- `bot.env` 不会进 git，只有启动器读它：启动器把每行 `键=值` 变成环境变量，代码本身只认环境变量
  `TELEGRAM_BOT_TOKEN`。
- 想看配置有没有读到：命令行运行 `start-bot.bat --check`，会打印配置（token 只显示前 4 位）。
- 启动器依次找 `.venv\Scripts\python.exe` → `venv\…` → `python` → `py -3`，并自动把 `src` 加进
  `PYTHONPATH`，所以**不装包也能跑**。
- 报错时窗口不会一闪而过，会停下来让你看原因。

其它系统（macOS / Linux）：

```bash
export TELEGRAM_BOT_TOKEN=123456:ABC...
elelong-telegram
```

### 机器人功能

```bash
export ELELONG_TG_TOKEN=123456:ABC...   # 找 @BotFather 要
elelong-telegram
```

- 直接发文字 → 按地址搜索
- `/filter` → 州属 / 土地用途 / 地契 / 价格 按钮，选完按 **🔍 搜索**
- 点数字按钮 → 详情卡；**📄 拍卖公告 POS** 发 PDF，**📷 照片** 发相册（超过 10 张自动分批发多个相册）
- `/pos 99586`、`/photos 99586` → 直接在聊天里要文件
- `/watch cheras` → 新上架、降价自动推送（`/watches` 查看，`/unwatch <编号>` 删除）

监控记录存在 `.elelong-watches.json`，默认每 15 分钟查一次。机器人会识别关机时段，
20:00 之后自动停止轮询、早上 06:05 自己恢复，不会对着关掉的服务器空转；Telegram 报错时按指数退避重试。

## 六、测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
Ran 102 tests ... OK
```

测试用 `tests/fixtures/` 里从真实页面裁剪出来的样本，会话 token 和业主姓名已替换。

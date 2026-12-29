# 预设配置清单（`/filter` 点选版 + `/watch` 一句话版）

挑一条复制进 Telegram 就能用。每条都给了「一句话命令」「点选路径」「CLI 等价命令」三种写法，
数量是 2026-12-29 跑出来的真实结果，之后会变，仅作参考。

---

## 先记住三件事

1. **`/watch` 支持行内参数**，比 `/filter` 的固定档位精确：

   ```
   /watch state=Selangor type=Link House / Townhouse / Terrace House max=300000
   ```

   可用字段：`kw` `state` `type` `min` `max` `sort` `kind`。
   带空格的类型名不用加引号，会一直读到下一个 `key=value`。

2. **行内参数会覆盖 `/filter`**；不带参数的 `/watch` 才用当前 `/filter` 条件。

3. **类型名必须用站点的完整名称**，写 `Terrace House` 会报错，正确的是
   `Link House / Townhouse / Terrace House`。完整清单见文末。

---

## 配方 A：雪兰莪排屋 ≤ RM300k（自住找房主力）

目前 **27 条**在售。

**一句话：**

```
/watch state=Selangor type=Link House / Townhouse / Terrace House max=300000
```

**点选路径：**

1. 发 `/filter`
2. 点 `📍 州属` → `Selangor`
3. 点 `🏢 类型` → `Link House / Townhouse / Terrace House`
4. 点 `💰 价格` → 没有 ≤300k 这一档，**先跳过**（用上面的行内参数更准）
5. 点 `✅ 查看结果`，翻两页看看是不是你要的货色
6. 满意就发 `/watch`

> 想严格卡 300k，就只用一句话那条；想让 bot 记下 /filter 的设定，再发一次 `/watch state=... max=300000`。

**CLI 等价：**

```bash
bidnow active --state Selangor \
  --type "Link House / Townhouse / Terrace House" \
  --max-price 300000 --sort price-asc --limit 30
```

---

## 配方 B：雪兰莪廉价屋 / 组屋 ≤ RM200k（预算更紧）

目前 **24 条**。

```
/watch state=Selangor type=Flat House max=200000
```

**点选路径：** `/filter` → `📍 州属` Selangor → `🏢 类型` Flat House → `💰 价格` `≤ RM200k` → `✅ 查看结果` → `/watch`

```bash
bidnow active --state Selangor --type "Flat House" --max-price 200000
```

---

## 配方 C：吉隆坡公寓 RM300k–500k（投资/收租）

目前 **103 条**。

```
/watch state=Kuala Lumpur type=Condominium / SOHO House / Apartment min=300000 max=500000 sort=price-asc
```

**点选路径：** `/filter` → `📍 州属` Kuala Lumpur → `🏢 类型` `Condominium / SOHO House / Apartment` → `💰 价格` `RM200k–500k` → 点 `✅ 查看结果` → 发 `/watch`（点选版会包含 200–300k，想卡 300k 起用行内参数）

```bash
bidnow active --state "Kuala Lumpur" \
  --type "Condominium / SOHO House / Apartment" \
  --min-price 300000 --max-price 500000 --sort price-asc
```

---

## 配方 D：整个雪兰莪 ≤ RM300k，按 BMV 从高到低（捡漏）

目前 **403 条**，先看前几十条就够。

```
/watch state=Selangor max=300000 sort=bmv-desc
```

**点选路径：** `/filter` → `📍 州属` Selangor → `↕️ 排序` `BMV↓` → `✅ 查看结果` → `/watch`（价格档位用行内 `max=300000` 补上）

```bash
bidnow active --state Selangor --max-price 300000 --sort bmv-desc --limit 20
```

> BMV 是站点给的估价参考，不等于真实市价，看到喜欢的仍然要 `bidnow show <id>` 看历史轮次和 POS 条款。

---

## 配方 E：盯成交价 —— 雪兰莪排屋的已结束拍卖

目前 **157 条**历史记录，用来判断「流拍几次、最后多少钱成交」。

```
/watch kind=past state=Selangor type=Link House / Townhouse / Terrace House
```

**点选路径：** `/filter` → 点 `已结束` → `📍 州属` Selangor → `🏢 类型` 排屋 → `✅ 查看结果` → `/watch`

```bash
bidnow past --state Selangor --type "Link House / Townhouse / Terrace House" --limit 20
```

列表里带 `成交 RM xxx` 的就是有成交价的；点进详情看「历史」能看到每一轮的保留价变化。

---

## 配方 F：只盯某个楼盘（关键词 + 价格上限）

```
/watch Mont Kiara max=600000
/watch Bandar Utama max=800000        # 名字带空格直接写，关键词会自动拼起来
```

**点选路径：** 直接发 `Mont Kiara` 看结果 → `⚙️ 筛选` 调价格 → `✅ 查看结果` → `/watch`

```bash
bidnow active --keyword "Mont Kiara" --max-price 600000 --limit 20
```

> 关键词匹配的是房产标题（楼盘名、地址），`Selangor` 这种州名也能搜到东西，但更准的还是 `state=Selangor`。

---

## `/watch` 参数速查

| 参数 | 例子 | 说明 |
|---|---|---|
| 直接写文字 | `/watch Mont Kiara` | 关键词，等于 `kw=` |
| `kw=` / `keyword=` | `/watch kw=Mont Kiara` | 同上 |
| `state=` | `state=Selangor` | 州属，大小写不敏感，会校验 |
| `type=` | `type=Flat House` | 类型，必须是站点全名 |
| `min=` / `max=` | `max=300000` | 保留价区间，支持 `300,000`、`RM300000` |
| `sort=` | `sort=bmv-desc` | 或写中文：`BMV↓`、`价格↑`、`拍卖日期↑` |
| `kind=` | `kind=past` | `active`（默认，在售）/ `past`（已结束） |

排序可选值：`new`（最新上架）、`date-asc`（拍卖日期↑）、`date-desc`（拍卖日期↓）、
`price-asc`（价格↑）、`price-desc`（价格↓）、`bmv-desc`（BMV↓）。

组合示例：

```
/watch state=Selangor type=Link House / Townhouse / Terrace House min=200000 max=300000 sort=date-asc
```

---

## 下单前先自查

先跑 CLI，确认条件能出结果，再 `/watch`，避免关注一堆空条件：

```bash
bidnow active --state Selangor --type "Link House / Townhouse / Terrace House" --max-price 300000 --limit 3
bidnow show 295974          # 看某一场的详情 + 历史轮次
bidnow pos 295974 -o ./pos  # 下 POS 存本地
```

---

## 州属 / 类型全表（站点原值，必须一字不差）

**州属**：Johor、Kedah、Kelantan、Kuala Lumpur、Melaka、Negeri Sembilan、Pahang、
Penang、Perak、Perlis、Putrajaya、Sabah、Sarawak、Selangor、Terengganu

**类型**：

- Bungalow / Villa House / Semi-D House
- Chalet
- Condominium / SOHO House / Apartment
- Executive Suite
- Flat House
- Land
- Link House / Townhouse / Terrace House
- Office Unit / Shop Lot / Retail Space
- Penthhouse
- Petrol Station
- Resorts / Hotel & Accommodation / Clubhouse
- Service Suite
- Vegetable Stall
- Warehouse / Factory Unit
- Water Villa

随时用 `bidnow lookups` 或 `/filter` 里的按钮核对。

---
name: giga-log-query
description: 通过纯 HTTP 接口查询 GIGA 预发环境（PRE，GIGA Monitor / 阿里云 SLS，mp.oristand.com）与测试环境（UAT，Kibana / ELK，tester.elk.orsd.tech）的业务日志与网关日志。当用户要求查日志、排查报错、按 traceId/订单号/关键词检索、做 SLS SQL 统计，或直接贴出 mp.oristand.com/sls/viewLog、tester.elk.orsd.tech 链接时使用。
---

# GIGA 日志查询（UAT / PRE）

仅支持 UAT 与 PRE 环境，严禁查询生产环境（PROD）日志。

使用捆绑脚本 `<skill_dir>/scripts/query_logs.py` 直接走接口查日志（仅依赖 Python 3 标准库，无需额外安装依赖）：

- **PRE（预发）**：`https://mp.oristand.com`（经 IT研效通纯 HTTP 登录自动换取 `X-Access-Token` 与阿里云 `slsAccessToken`，固定查询 `env=pre`）
- **UAT（测试）**：`http://tester.elk.orsd.tech`（Kibana 7.17，HTTP Basic Auth 直连 `/internal/search/es`）

## 前置护栏

1. **环境明确再动手**：用户未贴页面链接且未说明环境时，先问清查 **UAT** 还是 **PRE**（贴了 `tester.elk.orsd.tech` 自动判定 UAT，贴了 `mp.oristand.com` 自动判定 PRE）。
2. **项目/目标明确再动手**：用户未贴页面链接且未提供项目、服务或日志库/索引名称时，**必须先问用户要查哪个项目或服务**，不能只凭业务关键字盲目扫库。
3. **多候选必须让用户确认**：按项目名或关键字检索目录后，若脚本返回 `status: "AMBIGUOUS_TARGET"`（匹配到多个 PRE 日志库或 UAT 索引模式），把返回的 `candidates` 清单整理列给用户选择，选定后再发起查询。
4. **不读不泄露凭证**：严禁读取、打印或把用户密码写进回复与代码；配置缺失时只把脚本返回的 `.env` 绝对路径发给用户，由用户自行填写。

## 跨平台凭证与缓存

- 凭证 `.env` 和 Token/目录缓存 `cache.json` 存放在用户独立配置目录（位于 Skill 目录之外，不进 git，更新 Skill 时不会被覆盖）：
  - **macOS / Linux**：`~/.config/giga-log-query/.env`
  - **Windows**：`%APPDATA%\giga-log-query\.env`
- 首次使用或当前目标环境凭证为空时，脚本会自动创建带注释的 `.env` 模板并返回 `status: "NEEDS_CONFIG"` 与 `env_path`。看到该状态后立即停止，把 `env_path` 发给用户提醒填写对应环境账号密码（PRE 与 UAT 凭证独立，只填哪套就能用哪套）。
- **PRE 双密码交替机制**：支持配置 `PRE_GIGA_PASSWORD1` 和 `PRE_GIGA_PASSWORD2`，至少填写其中 1 个，空值自动跳过；登录时按 `1 -> 2` 顺序尝试。若接口返回密码已过期提示（`Your password has expired. Please reset your password by clicking "Forgot password"`），脚本会立即停止尝试备用密码并报错，此时应直接提醒用户前往研效通重置密码。

## 默认时间范围与递进规则

1. **用户未指定时间**：不传 `--range` / `--from` / `--to`，脚本自动按以下三档依次检索，任一档命中日志即停止返回：
   1. 最近 1 小时（`last_1h`）
   2. 今天（今日 `00:00` 至今，`today`）
   3. 昨天 + 今天（昨日 `00:00` 至今，`yesterday_and_today`）
2. **三档均无结果**：脚本返回 `status: "EMPTY_NEED_TIME_RANGE"`。此时停止继续扩大范围，告知用户已查至昨天+今天仍无命中，请用户指定具体时间范围或核对关键字。
3. **用户已指定时间**：通过 `--range`（如 `15m`、`6h`、`24h`）或 `--from` / `--to` 传入，脚本严格按指定区间单次查询，不自动扩窗。

## 执行步骤

以下示例使用 `python3`（Windows 如无 `python3` 可改用 `python` 或 `py -3`；若所在环境有自定义 Python 解释器约定则按约定执行）。脚本仅使用 Python 3 标准库，无需 `pip install`。

### 1. 检查或初始化配置（可选）

```bash
python3 <skill_dir>/scripts/query_logs.py init
```

### 2. 搜索项目对应的日志库 / 索引目录

当用户给了项目名或服务关键词，先查目录确认具体目标：

```bash
# PRE：按项目名或关键字搜日志库
python3 <skill_dir>/scripts/query_logs.py catalog --env pre --project "alb-k8s-ingress"
python3 <skill_dir>/scripts/query_logs.py catalog --env pre --keyword "ingress-hk"

# UAT：按项目/服务关键字搜 Kibana 索引模式
python3 <skill_dir>/scripts/query_logs.py catalog --env uat --keyword "osjweb"
```

### 3. 查询日志

```bash
# 方式 A：直接用页面链接（自动识别 UAT / PRE 与目标库）
python3 <skill_dir>/scripts/query_logs.py query \
  --url "https://mp.oristand.com/sls/viewLog?logstore=xxx&logstoreId=123456" \
  --query "status: 500"

python3 <skill_dir>/scripts/query_logs.py query \
  --url "http://tester.elk.orsd.tech/app/discover?#/?...index:'88a543d0-5cba-11f0-8a3b-93e419ea0322'..." \
  --query "NullPointerException" --level ERROR

# 方式 B：按已确认的环境 + 日志库 / 索引查询（不传时间则走 1h -> 今天 -> 昨天+今天）
python3 <skill_dir>/scripts/query_logs.py query \
  --env pre --logstore-id "2120111298279583751" \
  --query "status: 500 or status: 502" --size 20

python3 <skill_dir>/scripts/query_logs.py query \
  --env uat --index "pif_uat_osjweb-*" \
  --query "traceId: abc123" --fields "@timestamp,level,traceId,ext_url,message"

# 方式 C：PRE 支持完整阿里云 SLS SQL 统计分析
python3 <skill_dir>/scripts/query_logs.py query \
  --env pre --logstore-id "2120111298279583751" \
  --query "* | select status, count(*) as cnt group by status order by cnt desc limit 10" \
  --range 1h
```

## 常用参数速查

| 参数 | 说明 |
| :--- | :--- |
| `--env` | `uat` 或 `pre`（传 `--url` 时可省略并自动识别） |
| `--url` | `mp.oristand.com/sls/viewLog?...` 或 `tester.elk.orsd.tech/app/discover?...`（仅提取环境与目标库/索引 ID，不继承页面自带时间范围或查询条件） |
| `--project` / `--logstore` / `--logstore-id` | PRE 目标定位参数 |
| `--index` / `--index-id` | UAT 目标定位参数 |
| `--query` | 关键字、SLS 语法/SQL 或 Kibana/Lucene 查询；省略默认 `*` |
| `--level` | UAT 快捷日志级别过滤（如 `ERROR`、`WARN`） |
| `--range` / `--from` / `--to` | 显式时间范围（示例 `--range 30m`、`--from "2026-12-11 08:00:00"`）；省略则自动三档递进 |
| `--size` / `--page` / `--asc` | 条数（默认 20，最大 100）、页码（默认 1）、正序（默认倒序最新在前） |
| `--fields` | 逗号分隔的保留字段列表，长日志排障时用于精简输出 |
| `--refresh-catalog` | 强制刷新目录缓存（默认缓存 10 分钟） |

## 常见返回状态与退出码处理

| `status` | 退出码 | 含义与处理方式 |
| :--- | :--- | :--- |
| `OK` | `0` | 查询成功；汇报命中条数、实际使用的 `time_window_used`（若已自动扩窗需说明）及关键日志摘要 |
| `EMPTY_NEED_TIME_RANGE` | `0` | 最近 1h、今天、昨天+今天均 0 条命中；停止扩大范围，告知用户并询问具体时间范围或核对关键字 |
| `ERROR` | `1` | 网络、登录鉴权或接口查询报错；如实向用户反馈报错原文，必要时核对 `.env` 凭证或网络连通性 |
| `NEEDS_CONFIG` | `2` | `.env` 刚创建或缺少当前环境凭证；把 `env_path` 发给用户提醒填写后重试 |
| `ENV_FORBIDDEN` / `ENV_NOT_PRE` / `NOT_FOUND` | `3` | 目标不在允许范围或目录中不存在；明确告知原因，不可绕过 |
| `ENV_REQUIRED` / `TARGET_REQUIRED` / `AMBIGUOUS_TARGET` | `4` | 缺少环境/项目或匹配到多个目标；直接追问用户或把 `candidates` 列给用户选择 |

## 推荐提问示例

当用户询问“怎么用”“有哪些用法”或首次上手时，直接给出下面示例引导：

- **直接贴链接（最省事）**：“帮我查这个页面最近 30 分钟的 500 报错 `<页面链接>`”
  - PRE 需点开具体日志库再复制地址栏链接，确保链接中带有 `logstoreId=`（如 `https://mp.oristand.com/sls/viewLog?logstore=xxx&logstoreId=123456`），不要只贴首页链接。
  - UAT 需在 Kibana Discover 选中具体索引后再复制地址栏链接，确保链接中带有 `index:'<索引UUID>'`（如 `http://tester.elk.orsd.tech/app/discover?#/?...index:'88a543d0-...'...`）。
- **按环境 + 服务查报错**：“查 UAT 的 `osjweb` 服务，找包含 `traceId: xxx` 的 ERROR 日志”
- **按关键字定位相关日志**：“帮我查一下 PRE 环境 `order` 项目，根据关键字 `ORD20261211001` 定位一下相关日志”

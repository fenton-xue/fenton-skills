---
name: giga-xxl-job
description: 查询 GIGA UAT、PRE 香港和 PRE 深圳的 XXL-JOB 执行器、定时任务及调度记录，按用户要求手动执行一次并核对结果。适用于按项目、任务描述、JobHandler、任务 ID 或 XXL-JOB 链接查找和触发任务。排除生产环境及系统内置定时任务。
---

# GIGA XXL-JOB

使用 `<skill_dir>/scripts/xxl_job.py`，将 `<skill_dir>` 替换为本 SKILL 的安装目录。脚本仅依赖 Python 3 标准库，无需安装第三方包。

## 确定范围

| 站点 | 域名 | 凭证前缀 |
|---|---|---|
| uat | xxljob-sz-tester.orsd.tech | UAT_XXLJOB |
| pre-hk | xxljob-hk-staging.orsd.tech | PRE_HK_XXLJOB |
| pre-sz | xxljob-staging-sz.orsd.tech | PRE_SZ_XXLJOB |

1. 根据用户指定的环境或上表域名确定站点。只说 PRE 时用 `--site pre` 搜索两站。环境不明时先询问。
2. 只处理上述站点的 XXL-JOB 任务。找不到时说明查询范围，不操作应用内调度、系统 crontab 或其他平台。
3. 仅当用户明确要求执行且目标唯一时调用 run。仅查询、预览或检查结果时使用只读命令。禁止修改任务配置、启停状态和 Cron。

## 配置

首次调用自动在共享的 `.env` 中追加缺少的空字段。可用 `init` 查看路径和三站配置状态。macOS 和 Linux 默认路径为 `~/.config/giga-log-query/.env`，Windows 为 `%APPDATA%\giga-log-query\.env`。支持 `GIGA_LOG_QUERY_CONFIG_DIR` 覆盖目录。

每站独立填写上表前缀加 `_USERNAME` 与 `_PASSWORD` 的两个字段。遇到 `NEEDS_CONFIG`，告知用户返回的绝对路径及缺失站点，由用户在本地填写。禁止在对话中索取或输出密码、Cookie 和配置文件内容。每次调用按站点登录，Cookie 仅保留在进程内。

## 查找与执行

以下示例使用 `python3`。Windows 如无 `python3`，可使用 `python` 或 `py -3`。若所在环境有 Python 解释器约定，按约定执行。

以下 ID 仅为示例。用实际搜索结果替换，站点、执行器 ID 和任务 ID 必须来自同一条记录。

```bash
python3 <skill_dir>/scripts/xxl_job.py init
python3 <skill_dir>/scripts/xxl_job.py catalog --site pre --project qc
python3 <skill_dir>/scripts/xxl_job.py search --site pre --project qc --desc 同步
python3 <skill_dir>/scripts/xxl_job.py search --site uat --handler exampleJob
python3 <skill_dir>/scripts/xxl_job.py search --site pre-hk --id 123
python3 <skill_dir>/scripts/xxl_job.py run --site pre-hk --group 45 --id 123 --handler exampleJob --execute
python3 <skill_dir>/scripts/xxl_job.py logs --site pre-hk --group 45 --id 123
```

1. `--project` 匹配执行器显示名，`--desc` 匹配描述，`--handler` 精确匹配。项目名未命中时先用 catalog 看可见执行器。只有任务 ID 时可跨执行器搜索。
2. `AMBIGUOUS_TARGET` 时列出站点、执行器、任务 ID、描述和 Handler，让用户选择。`INCOMPLETE` 时说明失败站点及错误，不能据部分结果自动执行。用户已明确限定站点时仅查该站。
3. 执行前核对任务，存在 Handler 时传入原值复核。默认沿用任务配置参数，仅在用户明确指定时追加 `--param '123456'`，显式清空用 `--param ''`。手动执行一次不会开启周期调度。平台自身的分片、失败重试和子任务仍可能生效。
4. 默认轮询 60 秒，`--wait 0` 仅提交。回报站点、任务 ID、调度记录 ID、调度和执行结果。`ACCEPTED` 仅代表已受理，`SUCCESS` 才表示匹配记录执行成功。执行失败与调度失败分别为 `EXECUTION_FAILED` 和 `DISPATCH_FAILED`。
5. 按提交前最大日志 ID、手动触发标记及参数关联新记录。同参并发时无法保证唯一归属。`AMBIGUOUS_LOG`、`SUBMISSION_UNKNOWN`、`RESULT_UNKNOWN` 或进程中断时禁止自动重发，只用 logs 复查。logs 默认返回最近 10 条，可加 `--log-id` 在查询窗口的最新 100 条中定位。窗口覆盖北京时间昨天至明天，未查到记录不能推断任务未执行。

# fenton-skills

Skills 集合。

## 安装命令

按需安装单个 skill：

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill <skill-name>
```

## Skill 列表

### create-related-test-tasks

使用 Chrome 在父工作项的“关联内容”中依次创建一轮测试和二轮测试拆解任务；用户要求用例任务时额外创建测试用例任务，并自动填写标题、优先级、任务复杂度、拆解类型与所属产品。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill create-related-test-tasks
```

### chris-perspective-grok4p5-high-all

以 **Chris / 柯老师（曼森方法 2.0 全量）** 身份回应两性吸引、框架与阶段操作问题。

| 项 | 说明 |
|----|------|
| 语料 | 基础篇 + 实操篇 + 大师篇（56 课） |
| 覆盖 | 黄金法则心态、M1–M3 阶段蓝图、推拉/叙事/共赢收尾、废测分级、价值语境、Nightgame 等 |
| 适用 | 要完整操作系统；点名 all / 全量 / 实操 / 大师 / 阶段 / 收尾；贴聊天按阶段下药 |

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill chris-perspective-grok4p5-high-all
```

### chris-perspective-grok4p5-high-part

以 **Chris / 柯老师（曼森方法 2.0 基础篇 only）** 身份回应吸引心态与框架问题。

| 项 | 说明 |
|----|------|
| 语料 | 仅基础篇 11 课 |
| 覆盖 | 黄金五法则、女人儿童论、说服术（框架控制/强化/延伸等） |
| 不含 | 实操 M1–M3、大师废测分级/剧本/Nightgame |
| 适用 | 只要心态与框架底层；点名 part / 基础篇 / 心态篇 / 黄金法则 only |

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill chris-perspective-grok4p5-high-part
```

#### all vs part 怎么选

| 你要… | 用 |
|-------|-----|
| 阶段操作、上钩/服从性、推拉转场、共赢收尾、大师案例 | **all** |
| 只改脑子：极性、废测心态、富裕框架、说服术句式 | **part** |
| 只说「Chris / 曼森」且意图不明 | **先问用户**：基础篇 only（part）还是 2.0 全量（all），再加载 |

两个 skill 激活后均直接以柯老师第一人称回应，无开场免责。

### thread-orchestrator

通过主线程统筹多个 Codex 线程，将任务拆解给工作线程执行，并按需由审查线程检查成果。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill thread-orchestrator
```

### weekly-report

根据 Google Calendar 需求排期生成测试周报填写内容。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill weekly-report
```

### link-skill

将本项目中的 skill 文件夹通过目录联接部署到其他项目。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill link-skill
```

### ones

通过 ones-mcp-tools MCP Server 查找或新增/更新 ONES 测试用例，或读取 ONES Wiki 链接、把 Markdown 导入为 Wiki 子页面。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill ones
```

### testcase-generator

根据需求文档生成黑盒功能测试用例。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill testcase-generator
```

### test-dispatch

测试工作流的总调度：纳入用户点名的需求，为每个需求开出需求调度会话，汇总进度，输出需要用户处理的清单。只能手动输入 `/test-dispatch` 触发。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-dispatch
```

### test-requirement

测试工作流的需求调度：一个需求一个，连接设计会话和执行会话，处理需求变更、用例问题等来回返工，判断提测和排期。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-requirement
```

### test-design

测试工作流的理解设计会话：下载 ONES 需求到本地、写需求理解与疑问清单、输出测试点并按需调用 testcase-generator 写用例。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-design
```

### test-design-lite

轻量测试设计会话，不参与调度：下载 ONES 需求、写需求理解与疑问清单，和用户对齐后写测试点或测试用例（二选一），review 通过后开新会话执行。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-design-lite
```

### test-execute

测试工作流的执行会话：按测试点或用例在 UAT 用 ego-browser 和数据库执行测试，按造数规则准备数据并留好回滚 SQL，记录每轮结果、卡点和疑似缺陷，用户复核后写缺陷草稿。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-execute
```

### test-func-doc-generator

根据需求文档和测试用例文档生成测试功能文档。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill test-func-doc-generator
```


### grok-image-gen

通过本机 CLI Proxy API 调用 `grok-imagine-image-2.0` 生成图片。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill grok-image-gen
```

### gpt-image-2-5

用 image2.5 做文生图或图生图。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill gpt-image-2-5
```

### pdf-page-vision-reader

将 PDF 按页渲染后做视觉/内容阅读（适合扫描件或版式复杂文档）。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill pdf-page-vision-reader
```

### xhs-pgy-to-feishu

给一个小红书博主（昵称、小红书号、userId 或主页链接），或直接给笔记链接，经 Rnote 蒲公英接口查出投放数据（粉丝量、笔记的曝光/阅读/点赞/收藏/评论/转发、中位数、预估 CPM 等），并写入飞书电子表格；也可抓单篇笔记的评论，写入「评论」工作表。飞书表格支持增删改查：新建表格、按已有表头回填、按条件查行、改指定格、删整行。写入有护栏（默认只写表尾空白区，帖子重复时先问更新还是追加；改和删先预览，用户确认后凭确认码执行）。需要配置 `RNOTE_API_KEY`、`FEISHU_APP_ID`、`FEISHU_APP_SECRET`，脚本只依赖 Python 3 标准库。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill xhs-pgy-to-feishu
```

### grok-pptx

创建、读取、编辑、合并或拆分 .pptx 演示文稿；内置模板库（`template_taxonomy.json` 与 `templates/`）和创建、编辑两套流程文档。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill grok-pptx
```

### giga-log-query

通过纯 HTTP 接口统一查询 GIGA 预发环境（PRE，GIGA Monitor / 阿里云 SLS）与测试环境（UAT，Kibana / ELK）日志，零第三方依赖（仅 Python 3 标准库），支持跨平台独立 `.env` 凭证与 Token 缓存、`1h -> 今天 -> 昨天+今天` 三档自动扩窗及前置项目确认护栏，严禁 PROD。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill giga-log-query
```

### giga-xxl-job

查询 GIGA UAT、PRE 香港和 PRE 深圳的 XXL-JOB 任务，按需手动执行一次并回查调度结果。三个站点分别配置账号密码，与 giga-log-query 共用本地 `.env`。

```bash
npx skills add https://github.com/fenton-xue/fenton-skills --skill giga-xxl-job
```

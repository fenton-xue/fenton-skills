# 用 ego-browser 下载 ONES 需求

阶段 1 下载需求、需求变更时重新下载，都按本文件操作。只读页面，不点会改数据的按钮。

## 1. 登录态

1. ego 里的 ONES 登录态会过期。打开需求链接后先判断是否需要登录，有两种表现：
   - URL 为 `/auth/login`。
   - URL 不变，页面弹出“登录提示”对话框（“当前会话已失效，请重新登录”）。等“描述”标题超时时，先看是不是这个对话框。
2. 需要登录时由 agent 自己登录。账号密码在 ones-page 的配置文件 `/Users/fenton/Documents/Workspace/TypescriptCode/ones-page/.env`，取 `ONES_LOGIN_EMAIL`、`ONES_LOGIN_PASSWORD`。
3. 在 ego 脚本里用 `await import("node:fs/promises")` 读这个文件并解析出这两项，直接填进登录表单。密码不打印到输出、不写进任何文件或 `状态.md`。
4. 是“登录提示”对话框时，先点对话框里的“重新登录”按钮进入登录页。登录页的邮箱框是 `#email`、密码框是 `#password`，提交按钮是 `button[type=submit]`。
5. 浏览器的自动填充会在 `fill()` 之后追加内容，导致邮箱重复、提示“请输入正确的邮箱”。所以填之前对两个框各做一次 `focus` → `ControlOrMeta+a` → `Backspace` 清空，再 `fill`；提交前核对两个框的值长度与配置一致（只比长度，不打印值）。点登录，等 URL 离开 `/auth/login` 后重新打开需求链接。
6. 只有以下情况才 `task.handOff()` 交给用户：读不到 `.env` 或其中没有这两项、登录后仍停在登录页（如密码错误）、出现验证码或二次验证。交给用户时把 `状态.md` 的等待改为“Fenton”，下一步写“在 ego 登录 ONES 后告诉设计会话继续”；用户回复后，用 `takeOverTaskSpace` 接回同一个空间继续。

ones-page 的接口不提供需求描述和 Wiki 正文，`ones_page.py` 也拿不到，下载需求只能走 ego。

## 2. 提取需求描述正文

1. 在 `page.evaluate` 里定位“描述”标题，正文在它往上第 3 层祖先元素里；取标题的父元素只会拿到标题本身。不要用 snapshot 取正文，长段落会被截断成“...”。
2. 把这个祖先元素克隆后再处理，判断样式时看原节点。
3. ONES 编辑器按块组织，不是普通 HTML 段落：
   - 顶层块是 `[data-type="editor-block"]`，类型看 `data-block-type`：`text` / `list` / `table` / `embed`。
   - 标题级别看 `data-style-heading`。
   - 列表看 `data-list-type`、`data-list-level`。
   - `embed` 再看 `data-embed-type`：`image` / `office` / `hr`。
4. 删除线：按原节点的计算样式判断（`text-decoration-line` 含 `line-through`），以及 `s` / `del` / `strike` 标签；在克隆上删掉这些内容。
5. 表格单元格内也是 editor-block；转 Markdown 表格时按 `rowspan` / `colspan` 展开。
6. 图片用 `page.fetch(src, { saveAs })` 下载到工单目录的 `images/`。

## 3. 下载描述里的附件

1. 必须停在“详情”页签操作。点过“文件”或“关联内容”页签后，详情正文会被卸载，附件卡片的下载按钮就匹配不到了。
2. 先切回“详情”页签，等附件块（`[data-embed-type="office"]`）出现。
3. 先挂 `page.waitForEvent("download")`，再点块内的 `button.download`，用 `download.saveAs()` 存到工单目录的 `附件/`。
4. “文件”页签只用来核对附件清单；描述里的图片也会列在这里，不要重复下载。

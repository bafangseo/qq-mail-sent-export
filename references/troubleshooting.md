# 失败模式与修复

按「症状 → 原因 → 处理」组织，都是实测踩过的。

## 1. 附件一直下载同一个文件（最坑的一个）

**症状**

- 循环里给 `<a>` 换 `href` 后点下载，下回来的永远是第一份（不同目标文件 MD5 完全相同）；
- 落盘文件大小和接口给的 `size` 对不上；
- 加了重试之后更糟：每次失败再点一次，浏览器下载列表里堆一串同名文件，
  看起来就是「不停下载、反复删重复文件」。

**原因**

`bsk download --selector` 是「点一次目标元素 + 捕获下载事件」。在同一个锚点上反复改 `href` 再点，
元素引用与下载事件会错位，重复落同一份响应。做「一个循环下 N 个文件」超出了它的设计场景。

**处理**

改成 `fetch → base64 → 分块回传`（`scripts/fetch_attachments.py`）：
页面里取 `arrayBuffer()`，`btoa` 之后按块取回，本地 `base64.b64decode` 写盘。
校验两道：字节数等于接口 `size`，文件头匹配（doc `D0CF11E0`、pdf `%PDF`、zip/apk `PK\x03\x04`、
jpg `FFD8`、png `89504E47`、php `<?php`）。

**旁证**：多个同名同大小的附件可能是真实重复（同一份简历发给不同收件人），
MD5 相同不代表下载出错 —— 但**大小和接口对不上就一定是错的**。

## 2. `head.ret = -20003`

**原因**：请求太快触发软限流（连续快速请求 181 封时，首轮会有 40% 左右失败）。

**处理**：每封之间 ≥200ms，失败按 `800ms × 尝试次数` 退避重试。仍然失败的，**重跑同一个脚本**
（它只处理 `mail === null` 的条目）。别把 `-20003` 当「邮件不存在」跳过。

## 3. `permission_denied: requires an unused strict observation from cooperate sync`

**原因**：严格观察模式下，每次 `evaluate` 都要一个全新的观察 ID，且用一次即失效；
邮箱页面 DOM 持续变化，观察经常在你用之前就过期了。

**处理**：脚本类操作统一用 `--unverified`（脚本自查前置条件）。
只有真正要点按钮时才回到严格观察，并在 `evaluate` 前立刻 `cooperate sync` 取**顶层**
`observation_id`（不是 `observation.observation_id`）。

## 4. `permission_denied: User activity revoked this action`

**原因**：用户正在同一个标签页上操作，浏览器把控制权收回了。

**处理**：`bsk cooperate wait --session <sid>` 等交回，再 `bsk cooperate sync` 重新对齐，然后继续。
不要重放「结果未知」的动作。

## 5. `mutating action blocked: prior tool.evaluate … uncertain side effect`

**原因**：上一次动作被中断（用户取消 / 宿主回收），WAL 里留了悬空记录。

**处理**：跑一次 `bsk sync --session <sid>`（注意是 `bsk sync`，不是 `cooperate sync`）把悬空记录结掉。

## 6. navigate 到 `/home/index` 跳到 `login_jump.html`

**原因**：URL 少了 `sid`。这不是掉登录，只是缺参数。

**处理**：从用户当前邮箱标签页的 URL 里取 `sid`：

```bash
bsk tab list --session <sid> --json     # 看 "QQ邮箱" 那条的 url
```

## 7. 附件清单为空，但邮件明显带附件

**原因**：附件清单的位置不固定，有的账号放在列表接口的 `list[].normal_attach`，
有的放在正文接口的 `readmail.normal_attach`。

**处理**：两处都读，取非空的（`03-build-files.js` 已实现）。判断「有没有附件」不能只看一处。

## 8. 正文转 Markdown 爆栈

**症状**：`RangeError: Maximum call stack size exceeded`。

**原因**：两个典型错误——

1. 在 `a` / `b` / `li` 等分支里又对**同一个节点**调自身递归函数（相当于无限递归）；
2. 邮件 HTML 嵌套几百层。

**处理**：所有递归只走 `childNodes`；再加深度上限（60 层），超出就退化为 `textContent`。

## 9. 导出文件里带 `sid`

**原因**：把页面里的 URL 原样落了盘（正文里的 `<img src>`、附件 `download_url` 都带 `sid`）。

**处理**：落盘前统一清洗：

```python
re.sub(r"([?&])sid=[A-Za-z0-9_\-]+", r"\1", text)
```
再收拾残留的 `?&` / `&&` / 结尾的 `?`。

## 10. 时间整体差 8 小时

**原因**：`tdate` 是秒级时间戳，直接当本地时间格式化会错。

**处理**：`UTC+8` 换算（`references/internals.md` §7）。

## 11. 中文内容变问号

**原因**：写文件没指定编码。

**处理**：一律 `open(..., encoding="utf-8", newline="\n")`；
从浏览器取回的字符串本身已经是 JS 的 UTF-16，落盘只需 UTF-8。

## 12. `evaluate` 报 `not enough arguments for format string`

**原因**：用 Python `%` 格式化拼 JS 模板时，模板里的 `%d` 个数和参数个数对不上
（例如 `window.__B64[%d]` 出现 3 次却只传了 2 个参数），或者 JS 里本来就有 `%`。

**处理**：别用 `%` 拼 JS，改用字符串拼接 / `str.replace` 占位符替换，
或者用 `json.dumps(...)` 注入值。

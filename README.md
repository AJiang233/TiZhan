# 题栈 · OCS 本地题库

单进程 Python 服务，SQLite 文件缓存，浏览器管理页。只监听 `127.0.0.1`，无前端构建、数据库守护进程或内置 Python 运行时。默认缓存优先，默认关闭搜索和代码工具。模型由你指定，可使用本机推理服务或云端接口。

## Windows 快速开始

1. 使用 Python 3.11 或更高版本。双击 `启动题库.cmd`，缺少 aiohttp 或 pywin32 时脚本会通过 pip 安装。保持终端运行。也可以用下面的命令手动启动。
2. 打开 [服务设置](http://127.0.0.1:17860/#settings)，选择提供商，填写实际模型 ID 和对应 API Key，保存。无需认证的本机模型可以留空密钥。
3. 在搜题工作台点「填入示例」和「开始搜题」。示例的正确结果是 `2#5`。缓存优先模式下再搜一次，应显示「缓存」。不用模型时，可先在「本地题库」手工录入。
4. 点「复制题库配置」，粘贴到 [OCS 题库配置](https://docs.ocsjs.com/docs/work)并保存。配置含本机服务令牌，不含模型或搜索密钥。请勿转发。OCS 和服务需在同一台电脑上。若脚本管理器提示权限，仅允许访问 `127.0.0.1`。必要时按[官方开发文档](https://docs.ocsjs.com/docs/other/api)添加 `@connect 127.0.0.1`。
5. 端口修改后，先在设置页底部点「停止服务」或在终端按 Ctrl+C，再启动并重新复制配置。其他设置保存后对新请求生效。系统没有设置开机自启。

```powershell
python -m pip install -r requirements.txt
python app.py --open
# 端口被占用时，可临时覆盖后再从设置页保存新端口
python app.py --port 17861
```

## 模型与工具

- 使用 OpenAI 兼容的 Chat Completions 接口。预设 OpenAI、DeepSeek、Ollama 和 LM Studio，也支持自定义。请填写 Base URL（包括提供商要求的版本路径），后端追加 /chat/completions。仅允许 HTTPS 或本机 HTTP。切换地址或更换搜索服务商时须重新输入相应密钥，关闭搜索也会清除搜索密钥。
- 本地部署需自行启动已装好模型的推理服务，如 [Ollama](https://docs.ollama.com/api/openai-compatibility)。本项目不会自动下载模型。若使用云端，未命中时题目和选项会发给模型提供商。每次调用模型模式下所有题目都会发送。
- 采样温度、Top P 和 Max tokens 留空时不发送。更多参数填写 JSON 对象，如 `{"max_completion_tokens":2048}`，使用时将 Max tokens 留空。参数取决于模型支持情况。可补充系统提示词，请保留约定的 JSON 输出结构。默认整题 50 秒，包含等待、搜索和计算。请让 OCS 端的超时长于本地设置。
- 工具使用 [Chat Completions 工具调用](https://developers.openai.com/api/docs/guides/function-calling/)，由模型决定是否调用。每道题最多 3 轮、共 4 次工具调用，最多 4 个同时进行的模型任务。若接口拒绝 tools 请先关掉两种工具。工具结果会发送给模型。
- 搜索支持 [Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search)、[Brave Search](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started) 和 [SearXNG](https://docs.searxng.org/dev/search_api.html)。前两项需要各自的 API Key，后者须填写完整 /search 地址并允许 JSON 格式。搜索服务会收到模型生成的查询词，可能包含题目内容，云服务可能计费。
- Python 工具只在调用时创建系统 Python 子进程。使用隔离启动选项、精简环境、临时目录、语法白名单和资源限制。允许 math、函数、循环、推导式与部分内置函数。用 print 输出，不支持文件、网络、对象方法或第三方库。Windows 下用 Job Object 限制为一个进程和 128 MiB，超时 3 秒，限制输出 4096 字符。隔离初始化失败就拒绝执行。语法检查和资源限制无法提供虚拟机级隔离。只在信任模型和输入时启用，处理不可信内容时保持关闭。

## 缓存与隐私

| 策略 | 请求行为 |
| --- | --- |
| 缓存优先 | 按题型、题干、选项顺序精确查找，未命中才请求模型。并发相同题目排队复查。 |
| 每次调用模型 | 不读缓存，成功时更新记录，包括手动答案。失败时不覆盖旧记录。 |
| 仅查缓存 | 未命中直接返回无结果，不调用任何外部服务。 |

- 在「本地题库」按题干或答案搜索，可新增、修正或删除。多选和多空用 # 分隔。选项逐行填写，优先填写选项原文。连续 A.、B. 等标签会统一剥离，选项顺序变化按新题处理，以避免「A 和 B 都对」等题目错配。
- 仅处理文字，不下载图片。模型回答可能出错；空答案、无效 JSON、选项不匹配和超时不入库。最近 10 次请求摘要仅保存在内存中，点击刷新查看。
- 题目和答案以明文保存在 `data/cache.sqlite3`。关停后复制该文件即可备份。配置在 `data/settings.json`。Windows 上用当前用户的 DPAPI 保护密钥和 OCS 令牌。其他系统使用本机文件权限，密钥为明文。请勿共享 data 目录。若需更换令牌，关停后将 settings.json 移至安全位置再启动，重新配置服务并复制新配置。
- 管理页面向可信的单用户电脑，校验 Host、Origin 和自定义请求头。它不能隔离同机的其他程序或账号。不要通过反向代理把管理端暴露到公网。
- 接口遵循 [AnswererWrapper](https://docs.ocsjs.com/docs/other/api)，使用 GM_xmlhttpRequest 发 JSON POST 到 /search，带 X-OCS-Token 请求头。字段为 title、type、options。成功返回 code=1、question、answer、source、tools，业务失败返回 code=0 和 msg。支持 single、multiple、judgement、completion 及其他文本题。请遵守课程对自动化工具的使用规定。

## 实现与验证

复用 [aiohttp](https://github.com/aio-libs/aiohttp) 作为 HTTP 客户端与服务端、[pywin32](https://github.com/mhammond/pywin32) 访问 Windows DPAPI 和 Job Object，缓存使用 Python 标准库 sqlite3。调研了 [OCS_LocalAI](https://github.com/FairyBand/OCS_LocalAI)、[API_OCS](https://github.com/Unicornawa/API_OCS) 和 [OCSLLMAnswerer](https://github.com/Zephyr-Lyu/OCSLLMAnswerer)，按 [OCS 官方解析器](https://github.com/ocsjs/ocsjs/blob/46d2f31ef7a2d7164b9df4fd62295f72f59273f9/packages/core/src/core/answer-wrapper/answer.wrapper.handler.ts) 编写适配逻辑，未复制这些题库项目的源码。

执行 `python -m unittest -v`。测试使用临时数据库、本机模拟模型和搜索响应，无需真实密钥。前端语法可用 `node --check web/app.js` 检查，正常运行无需 Node.js。

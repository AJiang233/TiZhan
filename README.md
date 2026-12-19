# 题栈 · OCS 本地题库

单进程 Python 服务，SQLite 文件缓存，浏览器管理页。只监听 `127.0.0.1`，无前端构建、数据库守护进程或内置 Python 运行时。默认缓存优先，默认关闭搜索和代码工具。模型由你指定，可使用本机推理服务或云端接口。

## Windows 快速开始

1. 使用 Python 3.11 或更高版本。双击 `启动题库.cmd`，缺少 aiohttp 或 pywin32 时脚本会通过 pip 安装。启动后自动打开管理页并在 Windows 托盘常驻。无需保持终端打开。
2. 打开 [服务设置](http://127.0.0.1:17860/#settings)，选择提供商和协议，填写模型 ID 和密钥，保存。无需认证的本机模型可留空密钥。
3. 在搜题工作台点「填入示例」和「开始搜题」。示例正确结果是 `2#5`。缓存优先模式下再搜一次，应显示「缓存」。不用模型时可在「本地题库」手工录入。
4. 点「复制题库配置」，粘贴到 [OCS 题库配置](https://docs.ocsjs.com/docs/work)并保存。配置含本机服务令牌，不含模型或搜索密钥，请勿转发。OCS 和服务需在同一台电脑上。若脚本管理器提示权限，仅允许访问 `127.0.0.1`。必要时按[官方开发文档](https://docs.ocsjs.com/docs/other/api)添加 `@connect 127.0.0.1`。
5. 双击托盘图标打开工作台。右键可打开设置、看板或本地题库，以及暂停、恢复、重启或退出。暂停只阻止新的搜题请求，已开始的请求会继续。修改端口后先保存再重启，重新复制 OCS 配置。其他设置对新请求生效。没有设置开机自启。

需要查看启动错误时，可在项目目录用终端运行。

```powershell
python -m pip install -r requirements.txt
python app.py --open
# 临时覆盖端口并关闭托盘，命令行端口在服务内重启时仍优先
python app.py --port 17861 --no-tray
```

## 模型与思考设置

| 场景 | 设置建议 |
| --- | --- |
| DeepSeek | 选 DeepSeek 自动填入 `deepseek-flash`，可修改模型 ID。三种协议均可调用，官方地址自动切换路径。[思考强度](https://api-docs.deepseek.com/guides/thinking_mode/)可选 low、high、max。思考时省略温度和惩罚参数，Flash 的 Top P 最低 0.95。 |
| GPT | 可选 Chat Completions 或 Responses。按协议适配输出上限、[推理强度](https://developers.openai.com/api/docs/guides/reasoning/)和回答详略。需要推理摘要时选 Responses 并勾选「请求提供商返回推理摘要」。部分模型不支持关闭推理或特定强度。 |
| Claude | 选 Anthropic 使用 Messages API，自动附加 /v1/messages。开启思考后默认使用[自适应思考](https://platform.claude.com/docs/en/build-with-claude/adaptive-thinking)，可指定强度。旧模型可改填手动预算，至少 1024 且小于 Max tokens，默认输出上限 8192。 |
| 其他 | 自定义地址需包含提供商要求的版本路径。预设 Ollama 和 LM Studio 需自行启动已安装模型的服务。只允许 HTTPS 或本机 HTTP。切换地址需重新输入密钥。 |

默认使用模型自身的思考策略。强度和采样参数按模型支持情况设置，推理模式下会省略不兼容的字段。频率和存在惩罚适用于 Chat Completions。额外参数填写 JSON 对象，避免与面板字段重复。补充提示词时保留 JSON 答案格式。默认单题总超时 50 秒，包含排队、工具与模型时间。开启高强度思考时请同时检查 OCS 超时。

## 图片题

默认关闭。开启「图片题」后可填写单独的视觉模型 ID，留空沿用主模型。两者共用提供商、协议和密钥。需使用支持图像输入的模型，如 [deepseek-flash](https://api-docs.deepseek.com/guides/vision/)。可先从工作台上传图片测试。

每次切换图片题开关后都要重新复制配置到 OCS，使用图片时还需在 OCS 中启用图片题优化。[OCS 图片字段](https://github.com/ocsjs/ocsjs/blob/46d2f31ef7a2d7164b9df4fd62295f72f59273f9/packages/scripts/src/utils/answerer-env.ts)按顺序传输带编号的题干、选项和图片数组。服务只接收内嵌图片，不主动抓取链接。支持 PNG、JPEG、GIF、WebP，最多 8 张，每张最多 4 MiB，整个 JSON 请求限 12 MiB。原图不入库，以图片内容摘要和顺序区分缓存。若 OCS 无法获取图片，只能按实际收到的文本处理。

## 搜索与 Python

三种协议均支持两类工具。由模型决定何时调用，每题最多 3 轮、共 4 次，最多并行 4 个模型任务。工具结果会发送给模型。云端模型会收到所请求的题目、选项和启用的图片。搜索服务会收到模型生成的查询词，可能包含题目内容。外部服务可能计费。

- [DeepSeek Search](https://api-docs.deepseek.com/guides/search/) 使用独立的 `POST /v1/tools/search`，可以搭配任何支持工具的模型。默认使用单独的搜索密钥，仅 DeepSeek 官方地址可勾选复用模型密钥。另支持 [Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search)、[Brave Search](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started) 和启用了 JSON 的 [SearXNG](https://docs.searxng.org/dev/search_api.html)。切换搜索服务或关闭搜索会清除旧搜索密钥。
- Python 仅在调用时创建系统 Python 子进程。默认只开放 math，设置页可查看完整函数清单。白名单按逗号或空格分隔，支持模块、子模块或函数，例如 `math, statistics.mean, numpy.linalg, scipy.integrate.quad`。只允许 [libraries.py](libraries.py) 列出的数值功能，不直接暴露模块对象。NumPy、SciPy 为可选依赖，需要时在同一 Python 环境执行 `python -m pip install numpy scipy`。
- 使用 print 输出。支持推导式、函数、循环、lambda 和导入别名。禁止对象方法、文件及网络操作。Windows 下用 Job Object 限制为一个子进程。默认 128 MiB、3 秒，白名单包含 NumPy 或 SciPy 时为 512 MiB、8 秒。最多输出 4096 字符。资源限制和语法检查没有虚拟机级隔离，请仅在信任输入和模型时启用。

## 详细看板

[详细看板](http://127.0.0.1:17860/#dashboard)默认关闭。开启后最多在本机内存保留 20 次请求，页面可见时每 3.5 秒刷新。按轮展示模型响应文本、提供商明确返回的思考内容或摘要、用量、工具参数与结果、耗时及最终答案。没有返回的推理无法查看。单个事件字段超过 16000 字符时截断。不保存请求头、密钥、签名和图片附件，注意题干、输出和工具参数本身可能包含敏感内容。可手动清空，关闭记录或重启服务也会清空。

## 缓存与隐私

| 策略 | 请求行为 |
| --- | --- |
| 缓存优先 | 按题型、题干、选项顺序精确查找，未命中才请求模型。并发相同题目排队复查。 |
| 每次调用模型 | 不读缓存，成功时更新记录，包括手动答案。失败时不覆盖旧记录。 |
| 仅查缓存 | 未命中直接返回无结果，不调用任何外部服务。 |

- 在「本地题库」按题干或答案搜索，可新增、修正或删除。多选和多空用 # 分隔。选项逐行填写，优先填写选项原文。连续 A.、B. 等标签会统一剥离，选项顺序变化按新题处理，以避免「A 和 B 都对」等题目错配。
- 模型回答可能出错。空答案、无效 JSON、选项不匹配和超时不入库。工作台保留最近 10 次请求的简短摘要，独立于详细看板，仅存于内存。
- 题目和答案以明文保存在 `data/cache.sqlite3`。关停后复制该文件即可备份。配置在 `data/settings.json`。Windows 上用当前用户的 DPAPI 保护密钥和 OCS 令牌。其他系统使用本机文件权限，密钥为明文。请勿共享 data 目录。若需更换令牌，关停后将 settings.json 移至安全位置再启动，重新配置服务并复制新配置。
- 管理页面向可信的单用户电脑，校验 Host、Origin 和自定义请求头。它不能隔离同机的其他程序或账号。不要通过反向代理把管理端暴露到公网。
- 接口遵循 [AnswererWrapper](https://docs.ocsjs.com/docs/other/api)，使用 GM_xmlhttpRequest 发 JSON POST 到 /search，带 X-OCS-Token 请求头。字段为 title、type、options。成功返回 code=1、question、answer、source、tools，业务失败返回 code=0 和 msg。支持 single、multiple、judgement、completion 及其他文本题。请遵守课程对自动化工具的使用规定。

## 实现与验证

复用 [aiohttp](https://github.com/aio-libs/aiohttp) 作为 HTTP 客户端与服务端、[pywin32](https://github.com/mhammond/pywin32) 访问 Windows DPAPI 和 Job Object，缓存使用 Python 标准库 sqlite3。调研了 [OCS_LocalAI](https://github.com/FairyBand/OCS_LocalAI)、[API_OCS](https://github.com/Unicornawa/API_OCS) 和 [OCSLLMAnswerer](https://github.com/Zephyr-Lyu/OCSLLMAnswerer)，按 [OCS 官方解析器](https://github.com/ocsjs/ocsjs/blob/46d2f31ef7a2d7164b9df4fd62295f72f59273f9/packages/core/src/core/answer-wrapper/answer.wrapper.handler.ts) 编写适配逻辑，未复制这些题库项目的源码。

执行 `python -m unittest -v`。测试使用临时数据库、本机模拟模型和搜索响应，无需真实密钥。前端语法可用 `node --check web/app.js` 检查，正常运行无需 Node.js。

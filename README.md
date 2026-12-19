# 题栈 · OCS 本地题库

单进程 Python 服务，SQLite 文件缓存，浏览器管理页。只监听 `127.0.0.1`，无前端构建、数据库守护进程或内置 Python 运行时。默认缓存优先，默认关闭搜索和代码工具。模型由你指定，可使用本机推理服务或云端接口。

[下载最新版](https://github.com/AJiang233/TiZhan/releases/latest) · [首次启动](#windows-快速开始) · [答题策略](#答题策略与缓存) · [二次复核](#模型二次复核) · [费用统计](#费用统计) · [排查问题](#常见问题)

## 下载与升级

**首次使用**请下载 Release 附件中的 `TiZhan-v1.0.1-Windows.zip`，完整解压到有写入权限的目录。压缩包是带启动脚本的 Python 源码包，需另装 Python 3.11 或更高版本。请勿在压缩包预览窗口内直接运行。首次安装依赖需要网络，日常使用本地缓存不需要网络。

在 PowerShell 中可先确认 Python 和 pip 能用。下载包的 SHA256 可与 Release 页面列出的值核对。

```powershell
python --version
python -m pip --version
Get-FileHash -Algorithm SHA256 -LiteralPath .\TiZhan-v1.0.1-Windows.zip
```

**已有用户**按以下顺序升级，原来的文字题缓存可直接参与乱序匹配。

1. 右键托盘图标选择「退出题栈」。替换源码前请完全退出，仅点「重启服务」不会重新加载 Python 源文件。
2. 把整个 `data` 文件夹备份到私人目录。它包含密钥、访问令牌和题库，请勿发到 GitHub。
3. 将新版解压到新目录，再将旧版 `data` 文件夹复制到新版 `app.py` 旁边。使用 Git 的用户也可在工作区干净时执行 `git pull --ff-only`。
4. 重新启动，检查设置与题数。新增设置按默认值补齐。沿用原端口、令牌和图片开关时，原 OCS 配置可继续用。
5. 换电脑或 Windows 账号时，只迁移 `cache.sqlite3`，重新填写密钥并复制 OCS 配置。旧账号的 DPAPI 密文可能无法在新环境解开。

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

### 无密钥自测

1. 到「服务设置」选择「仅查缓存」，勾选「选项乱序缓存匹配」，保存。
2. 到「本地题库 → 新增题目」选「多选题」，题干填 `下列哪些数是质数？`，选项按下表原顺序分行填写，答案填 `2#5`。已有同题时请换一个测试题干，避免覆盖原记录。
3. 在「搜题工作台」选择同一题型并填入同一题干，分别按下面两种顺序搜题。

| 输入 | 每行一个选项 | 预期返回 |
| --- | --- | --- |
| 原顺序 | A. 2<br>B. 4<br>C. 5<br>D. 9 | 缓存 · 2#5 |
| 调换顺序 | A. 9<br>B. 5<br>C. 4<br>D. 2 | 乱序缓存 · 5#2 |

两次查询都不会调用模型。测试结束后可以删除测试记录，再切回「缓存优先」。

## 答题策略与缓存

| 策略 | 读缓存 | 调用模型 | 写入规则 |
| --- | --- | --- | --- |
| 缓存优先（默认） | 先查原顺序，按开关尝试乱序 | 未命中才调用 | 成功后保存 |
| 每次调用模型 | 跳过 | 每题调用 | 成功时覆盖相同原顺序的记录，包括手动答案 |
| 仅查缓存 | 和缓存优先相同 | 不调用模型、复核或工具 | 只更新命中次数 |

**乱序缓存匹配默认开启。** 题型和题干须相同，单选或多选的选项原文也必须完全一致，只允许排列不同。系统剥离连续的 A.、B. 等标签，以选项文字保存答案。多选按当前题目的顺序返回，命中次数计入原记录，不会再存一份副本。可匹配的并发请求排队后再次查库。

以下情况只按原顺序命中。未命中时，行为由上表决定。

- 有图片、重复选项、单字母选项、选项含分隔符 `#`，或选项不足两个。
- 题干或选项出现可识别的位置指代，例如「以上皆是」「A 和 B 都对」「第一项」。规则无法理解所有语义，遇到位置依赖较多的课程可关闭乱序匹配。
- 同一道题已有多个排列且答案相互冲突。可在「本地题库」搜索题干，逐条修正或删除错误答案。原顺序精确命中仍优先。

## 模型二次复核

在「服务设置 → 答题与服务」开启「模型二次复核」。为避免额外费用，默认关闭。开启后，只有模型生成了有效的初答才会再请求一次模型。缓存命中、仅查缓存、初答格式错误时都不会发起复核。

| 配置或结果 | 含义 |
| --- | --- |
| 复核模型 ID 留空 | 沿用初答模型，图片题沿用实际使用的视觉模型 |
| 填写另一个模型 ID | 使用相同的 Base URL、协议、密钥及生成参数。需要该接口支持此模型，图片题还需要图像输入能力 |
| 复核一致 | 保留初答。多选答案只有顺序不同也视为一致 |
| 复核修正 | 使用通过题型与选项校验的复核答案，仅将最终结果写入题库 |
| 复核失败或超时 | 返回无结果，初答不入库，已有缓存保留 |

复核请求使用新对话，包含原题、选项、候选答案和本题图片。不会重放初答的推理内容、工具历史，也不会再次调用搜索或 Python。两阶段共享单题超时，图片可能发送两次。复核仍可能出错，重要答案请核对。需要查看两次响应时，先打开「详细看板」记录，再用「每次调用模型」试答。试完可切回「缓存优先」。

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

## 费用统计

在管理页左侧或 Windows 托盘菜单打开[费用统计](http://127.0.0.1:17860/#costs)。此功能需要包含 `billing.py` 的新版源码。旧版 v1.0.1 的安装包没有该模块。更新源码后请退出题栈再启动。

- 默认汇总近 7 天，可切换今天、近 30 天或全部。今日金额和最近 7 天的趋势固定展示。页面可见时每 3.5 秒刷新，展开单题可逐轮核对输入、输出、思考和搜索。初答、工具回传后的继续作答与复核合并成一题。
- 每题按开始日期归档，按每轮请求开始时的北京时间估价。参考 [DeepSeek 官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，工作日高峰时段为 09:00–12:00、14:00–18:00，周末及节假日按闲时计算。已内置 [2026 年](https://www.gov.cn/zhengce/zhengceku/202511/content_7047091.htm) 和 [2027 年](https://www.gov.cn/zhengce/content/202611/content_7085101.htm) 放假安排，其他年份仅按星期和时段估算。历史金额按当时的费率保存。
- 每百万 Token 闲时单价如下。高峰价为表中价格的两倍。思考已包含在输出量里，不重复扣费。未返回思考明细时全部输出归入「其他输出」，未返回缓存明细时按未命中估算。

| DeepSeek 官方接口 | 缓存命中输入 | 未命中输入 | 输出 |
| --- | ---: | ---: | ---: |
| Flash | ¥0.02 | ¥1 | ¥4 |
| V4 Pro | ¥0.15 | ¥4.5 | ¥13.5 |

题栈独立调用 [DeepSeek Search](https://api-docs.deepseek.com/zh-cn/guides/search/)，成功且有结果按每次 ¥0.005 计。结果回传产生的 Token 包含在下一轮输入。Python 在本机运行，不收 API 费。其他模型、代理地址、第三方搜索和缺少用量的响应会标为未计价。失败请求仍保留已知费用。存在未完整计价的请求时隐藏均价与千题推算。所有金额为估算，以提供商账单为准。

均价按所选时段费用除以成功题数，包含本地命中的题。命中本地缓存时费用为零，节省金额参考命中记录最近一次模型答题的完整费用，乱序匹配沿用同一记录。没有参考价的命中只计次数。

费用独立于详细看板，关闭详细记录后仍统计，重启后保留。数据在 `data/cache.sqlite3` 的 `bills` 表中，保存时间、题库记录编号、用量、费用和计费状态，不另存题干、答案、密钥、思考原文、图片或搜索结果。删除缓存后保留费用，明细不再显示该题题干。不会从旧缓存推测历史调用量。工作台试答和 OCS 搜题都计入，连接检测不计入。

## 数据与隐私

- 在「本地题库」按题干或答案搜索，可新增、修正或删除。多选和多空用 # 分隔。选项逐行填写，优先填写选项原文。修正图片题时会保留原图片摘要。
- 模型回答可能出错。空答案、无效 JSON、选项不匹配和超时不入库。工作台保留最近 10 次请求的简短摘要，独立于详细看板，仅存于内存。
- 题目和答案以明文保存在 `data/cache.sqlite3`。关停后复制该文件即可备份。配置在 `data/settings.json`。Windows 上用当前用户的 DPAPI 保护密钥和 OCS 令牌。其他系统使用本机文件权限，密钥为明文。请勿共享 data 目录。若需更换令牌，关停后将 settings.json 移至安全位置再启动，重新配置服务并复制新配置。
- 管理页面向可信的单用户电脑，校验 Host、Origin 和自定义请求头。它不能隔离同机的其他程序或账号。不要通过反向代理把管理端暴露到公网。
- 接口遵循 [AnswererWrapper](https://docs.ocsjs.com/docs/other/api)，使用 GM_xmlhttpRequest 发 JSON POST 到 /search，带 X-OCS-Token 请求头。字段为 title、type、options。成功返回 code=1、question、answer、source、tools，业务失败返回 code=0 和 msg。支持 single、multiple、judgement、completion 及其他文本题。请遵守课程对自动化工具的使用规定。

### 接口示例

OCS 使用管理页生成的配置即可。连接检测会向 `/search` 发送不带令牌的 HEAD 或 GET，服务仅返回 HTTP 200，GET 的正文为 `OK`。检测不会查询缓存或调用模型。显示连接成功只说明本地服务可达，不能验证搜题令牌和模型密钥。

其他本机客户端可请求 `POST http://127.0.0.1:17860/search`，设置 `Content-Type: application/json` 和 `X-OCS-Token`。令牌来自本机生成的配置，不要把提供商密钥作为令牌。以下示例展示乱序命中的请求与结果。

```json
{"type":"multiple","title":"下列哪些数是质数？","options":["9","5","4","2"]}
```

```json
{"code":1,"question":"下列哪些数是质数？","answer":"5#2","source":"cache","match":"shuffle","tools":[]}
```

`options` 也可以是逐行文本。精确命中时 `match` 为 `exact`。模型答题时 `source` 为 `model`，复核开启且成功时另有 `review` 字段，值为 `confirmed` 或 `corrected`。OCS 只需读取题干与最终答案。业务错误以 HTTP 200 和 `code: 0` 返回，令牌错误返回 HTTP 403。

## 常见问题

| 现象 | 建议检查 |
| --- | --- |
| 双击后没有页面 | 检查右下角隐藏图标，或从终端运行 `python app.py --open` 查看错误。端口被占用可用 `--port 17861` 临时启动 |
| 工作台正常，OCS 没有请求记录 | 确认浏览器与题栈运行在同一台电脑，脚本已获 127.0.0.1 权限，重新复制当前配置。不要把管理页地址当作题库 JSON |
| OCS 配置成功却显示连接失败（403） | 旧版 v1.0.0 会误拦连接检测。更新后从托盘彻底退出旧进程，重新启动题栈并刷新课程页。若实际 POST 搜题仍返回 403，请从当前工作台重新复制配置 |
| 401、403 或 429 | 上游 401 检查密钥，403 检查模型权限，429 检查额度与速率。本机 /search 的 403 需要重新复制 OCS 令牌 |
| 上游 400 或输出截断 | 检查模型 ID 和协议，先改回默认思考、清空额外参数并关闭工具。适当增加输出上限，再逐项开启 |
| 看不到二次复核 | 查看来源是否为缓存，确认已保存开关。若是图片题，检查复核模型是否能接收图片 |
| 复核后超时 | 降低思考强度，减少工具调用或更换更快的复核模型。同步调整题栈与 OCS 的超时，避免 OCS 提前停止等待 |
| 搜题错误一直重复 | 本地缓存可能保存了错误答案，先修正或删除该题。更换模型不会自动清理缓存 |
| Python 提示模块不可用 | 确认已添加白名单，且运行题栈的解释器已安装对应库。用 `python -m pip show numpy scipy` 检查 |
| 想提交问题反馈 | 可到 [Issues](https://github.com/AJiang233/TiZhan/issues) 提供版本、协议、错误码及脱敏复现步骤。不要上传 data 目录、完整 OCS 配置、真实密钥或未脱敏的看板截图 |

## 实现与验证

复用 [aiohttp](https://github.com/aio-libs/aiohttp) 作为 HTTP 客户端与服务端、[pywin32](https://github.com/mhammond/pywin32) 访问 Windows DPAPI 和 Job Object，缓存使用 Python 标准库 sqlite3。调研了 [OCS_LocalAI](https://github.com/FairyBand/OCS_LocalAI)、[API_OCS](https://github.com/Unicornawa/API_OCS) 和 [OCSLLMAnswerer](https://github.com/Zephyr-Lyu/OCSLLMAnswerer)，按 [OCS 官方解析器](https://github.com/ocsjs/ocsjs/blob/46d2f31ef7a2d7164b9df4fd62295f72f59273f9/packages/core/src/core/answer-wrapper/answer.wrapper.handler.ts) 编写适配逻辑，未复制这些题库项目的源码。

执行 `python -m unittest -v`。测试使用临时数据库、本机模拟模型和搜索响应，无需真实密钥。前端语法可用 `node --check web/app.js` 检查，正常运行无需 Node.js。

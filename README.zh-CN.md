# NYC 311 Service Analytics · Ollama + Qwen 本地版

## Windows 快速启动

Local v3.1 使用独立模块 nyc311/ai/nyc311_qwen.py。使用 Start.bat 启动后访问 http://localhost:8616 ，进入 Ask AI 确认显示 Local v3.1。

1. 安装 [Ollama Windows 版](https://ollama.com/download/windows) 和 Python 3.12（已安装可跳过）。
2. 完整解压 ZIP 到新文件夹，双击 Start.bat。第一次会联网安装 Python 依赖、启动本机 Ollama 并下载约 2 GB 的 qwen2.5:3b。已有该模型时直接复用。
3. 保持命令窗口打开，在浏览器进入 Ask AI，默认启用本地模型。如果下载中断，请检查网络后重新双击 Start.bat。
4. 使用完按 Ctrl+C 停止网站。模型保存在 Ollama 中，下次无需重新下载。

无需 API 密钥或按次支付模型费用。模型在运行网站的电脑上推理，需可用内存，首次加载及纯 CPU 推理可能较慢。仅通过本机 127.0.0.1:11434 的 Ollama 解析问题。查询纽约市官方数据时仍要联网，发送结构化筛选参数。不要在问题中输入敏感个人信息。

## 手动启动

请先打开 Ollama 并执行一次 `ollama pull qwen2.5:3b`。

建议使用 Python 3.12。在 Windows PowerShell 中进入解压后包含 app.py 的目录，逐行运行以下命令。

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install --upgrade pip
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -m streamlit run app.py
```

以后在同一目录只需执行最后一行。macOS / Linux 用户在项目目录运行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

打开终端显示的本地网址，默认是 http://localhost:8501 。无需 CSV 或 API 密钥。

在顶部选择行政区和日期后点击 Apply filters。Reset 恢复全市及最近 30 个完整自然日。默认显示前五名，点击 Show top 10 展开。明细区可独立选择类别，在表格内部滚动并用下方箭头翻页。页脚显示已应用的查询条件和获取时间。

## 数据与统计口径

- 数据来自 [NYC Open Data · 311 Service Requests from 2020 to Present](https://data.cityofnewyork.us/d/erm2-nwe9)，通过 [Socrata API](https://data.cityofnewyork.us/resource/erm2-nwe9.json) 按需查询。数据更新进度以官方发布为准。
- 按纽约当地创建时间 `created_date` 统计。默认从 30 天前至昨天，包含开始日零点，截止到结束日次日零点之前。全市不限制 `borough`，包含行政区未注明的记录。
- `api.category_counts(start, end, borough=None)` 接收两个 Python `date` 和可选行政区名（例如 `"Brooklyn"`）。API 按 `complaint_type` 原值分组，保留大小写差异。全部组的 `count(*)` 之和为总量，含类别缺失的请求。排名按数量降序，同量按类别升序。横条以第一名为基准，占比以全部匹配请求为分母。
- `api.details(start, end, borough=None, category=None, page=1)` 仅请求指定页的六个字段。API 按创建时间、请求 ID 降序排列，每页 25 条。类别筛选只更改明细，用表格下方的箭头翻页。
- 页面按查询参数分别缓存汇总和明细 5 分钟，页脚显示本次会话见到的最近一次成功获取时间。官方数据更新时，分别查询的汇总和明细可能短暂不同步。

## 第三版 · 对比、趋势与结案耗时

在 Ask AI 输入下列任意问题。点击 Monthly counts 查看逐月精确值。

- Compare noise complaints in Brooklyn and Queens over the past 6 months. Which borough has more complaints, and what is the trend?
- 对比过去 6 个月 Brooklyn 和 Queens 的噪音类 311 请求。哪个区更多？每月趋势怎样？
- 比较 Brooklyn 在 2026 年 10 月和 11 月的住宅噪音请求量
- What was the average time to close Noise - Residential requests in Queens last month?
- Brooklyn 过去 6 个月的住宅噪音每月趋势怎样？
- 2026-10-31 Brooklyn 住宅噪音平均结案耗时是多少？

### 口径

过去 6 个月是纽约当地当前月份之前的 6 个完整自然月。支持多区多类别月度对比和双时段统计。月份按创建日期归属。先按日期和官方类别过滤，API 按区及月份聚合，Python 补齐成功查询的空月份并求和。查询失败不补零。相差数量取绝对值，并指出领先方，不使用百分比差。明细下拉框仅影响 Overview 明细。

nyc311/data/categories.json 是 2026-12-23 从官方 API 按 complaint_type 分组取得的 277 个名称，保留原文和大小写。类别名录用于识别，不含请求记录。噪音组包含所有名称含 Noise 的 9 类，含历史类别 Collection Truck Noise。使用带引号的 "Noise" 可仅查同名类别。住宅噪音只对应 Noise - Residential。官方改名后需更新名称表。类别不明时选择官方名称再按 Apply category。

Time to close / 结案耗时用官方浮动时间的本地钟面差，按创建时间选取记录，结案允许晚于查询截止日。排除时间缺失及结案早于创建的记录，零时长保留。API 按创建月及结案月分别分组，汇总日和时分秒的差值，Python 加上两个自然月月初之间的天数再除以有效记录数，单位小时。跨夏令时按官方无偏移量的钟面时间计算。

Qwen 从问题及已识别的候选项中提取参数。Python 验证地区、日期、粒度和类别，并以明确给出的地区及时段数区分双区和双时段。模型无法提供查询语句。双区总结用受约束的语言生成方式，模型从 Python 根据统计结果编写的逐句候选中选择措辞。生成失败时仍显示图表和计算摘要。关闭 Use local AI 可直接使用内置句式和计算摘要。

## 测试

```bash
python -m unittest -v
LIVE=1 python -m unittest -v
```

第一条离线运行，第二条还会访问官方 API，使用 Streamlit AppTest 核对 Brooklyn 2025-01-01 至 2025-01-02 的总量、前十名、类别筛选和分页，并查询未来日期验证空结果。

## Ask AI · 基础查询

默认打开 Overview。切换到 Ask AI 后，可点击五张示例卡直接查询，或输入中英文问题并点击 Ask。支持请求总数和按数量排名的请求类别（前 1–10 类，模型默认 5 类）。没有指定地区时，提交问题时读取 Overview 已应用的地区。已显示的回答保留当时的范围，切换地区后请重新提问。

### 免费查询

无需注册、密钥或充值。默认由本地 Qwen 提取中英文问题的查询参数。关闭 Use local AI 可切换为有限的本地句式匹配。纽约市官方数据查询仍需联网，网站只向 NYC Open Data 发送数据查询参数。

可以直接试以下问题。

- 上个月皇后区有多少条311请求？
- 过去30天布鲁克林请求类别前五名
- 全市上个月请求总数
- 2025-01-01至2025-01-02请求总数
- How many 311 requests were created in Queens last month?
- What were the top three 311 request categories in Brooklyn over the last 30 days?

“上个月”指上一个完整自然月，“过去 30 天”截至纽约时间昨天。基础查询中 Qwen 只提取参数，Python 校验后调用与 Overview 相同的 API 和缓存。模型可能误解问题，请核对显示的行政区和日期。关闭本地模型后，仅支持有限句式。

### 故障排查

- Ollama 无法连接时，请打开 Ollama 后执行 `ollama list`，确认列表中有 qwen2.5:3b。模型缺失时可执行 `ollama pull qwen2.5:3b`。
- 电脑资源不足时，可在 Ask AI 中关闭 Use local AI，重新提交示例。Overview 始终可独立运行。

### 验证

tests/test_v3.py 覆盖第三版离线逻辑、API 异常及总结失败。tests/test_v3_live.py 用独立的名称过滤、月份提取、ID 计数和逐条时间相减验证真实数据。tests/test_ai.py 包含 18 道可重复运行的问题，另有模拟本地模型及异常处理测试。按前面测试章节运行。Windows 上可在 PowerShell 中执行以下命令进行联网数据核对。

```powershell
$env:LIVE = "1"
.\.venv312\Scripts\python.exe -m unittest -v
```

在已装好模型的电脑上，PowerShell 再设置 `$env:LIVE_QWEN = "1"` 后运行同一测试命令，可加入本地模型题库和真实模型跨页对照。

### 主导航 · Overview / Trends & Comparisons / Service Performance / Ask AI

Overview 默认显示截至纽约昨天的 30 个完整自然日。点击 Apply filters 应用首页条件。切换主导航时，同一会话会保留各页已提交的筛选与问答结果。

Trends & Comparisons 默认使用 Last 6 complete months，按月显示最近六个完整自然月。Weekly 使用纽约最近一个完整周一至周日，按日绘图。Previous 和 Next 每次移动 7 天，到最近完整周时 Next 禁用。切换间隔时恢复相应默认日期。选择 Custom dates 后编辑起止日期并点击 Apply 才会更新趋势图和热力图。自定义周视图仍按日绘制，月视图按月汇总，首尾只统计实际选中日期。展开 Period dates and exact counts 可逐期核对。

趋势图可独立筛选类别，Compare boroughs 只替换图内地区范围。日汇总在纽约市 API 完成，周视图直接显示每天的数量，月汇总由 API 直接完成。Ask AI 和趋势页共用统计和 5 分钟缓存。仅在查询成功后为缺失时段补零。

热力图始终覆盖五区。先按日期获取全市各区各类别计数，选取全市前十名，每格占比的分母为该区所有类别的请求量。无分母显示 N/A。窄屏可横向滑动表格。查询较长时期时首次加载可能需要一分钟以上。

tests/test_home.py 提供离线交互与边界测试。设置 LIVE=1 后运行 python -m unittest -v tests.test_home_live，可独立核对 2026 年 6 至 11 月 Brooklyn 和 Queens 的 Noise - Residential 月度数据及五区热力图。

### Service Performance · 案件处理

四个主入口依次为 Overview、Trends & Comparisons、Service Performance 和 Ask AI。各页筛选在当前浏览器会话内独立保留。Service Performance 默认全市、纽约昨天结束的最近 90 个完整自然日。修改地区和日期后点击 Apply filters。Reset 恢复本页默认值。

- 指标是按创建日期筛选的请求在数据源中的**当前状态**，不是历史日期当天的存量。Closed 按状态计数。未结案包括 Open、In Progress、Assigned、Pending、Started，匹配时忽略大小写。空值、Unspecified 和其他未识别状态单列。
- 平均结案耗时以小时计，仅纳入状态为 Closed 且结案时间不早于创建时间的记录。无有效样本显示 N/A。使用官方纽约当地浮动时间戳，沿用原有结案耗时的本地时钟差口径。
- Open age 以表上方所示的纽约查询时点减创建时间，取完整天数。仅在实际经过的本地时间严格超过阈值时标记。时间异常分为 Closed before created（早于创建）、Missing closed date（Closed 缺失结案时间）和 Unparseable timestamp（原始值无法解析）。左表 Created (NY) 和 Closed (NY) 按纽约当地日期和时间显示，缺失值显示 —。官方接口使用有类型的日期列，筛选及平均值在服务器完成，解析失败标签用于客户端收到无法读取的值时。同一请求有两个标记时只列一行。明细按创建时间和 ID 升序排列，每页 25 条。阈值和异常类型只影响左侧表格。
- 部门按全部匹配记录中的 agency 分组，计入所有状态，按总量降序。每个部门展示全部非空类别，按该部门的请求量降序，同量按名称升序。页面使用五分钟缓存。首次查询全市长区间可能需要较长时间，遇到超时可点 Retry 重试。

本地测试运行 python -m unittest -v tests.test_cases。设置 LIVE=1 会额外使用官方 API，逐条核对 2026 年 11 月 21 日 Brooklyn 的记录，异常年龄基准时间固定为纽约时间 2026 年 12 月 23 日中午。

### 案件类别和直接跳页

Service Performance 的 Request category 支持搜索，默认 All categories。点击 Apply filters 后，类别筛选会更新三项指标和异常明细，并将明细重置到第一页。右侧部门统计始终使用已应用的地区及日期，涵盖所有类别。Reset 恢复全市、最近 90 个完整自然日和全部类别。

Overview 的 Request details 和 Service Performance 的 Flagged requests 分别记住页码。多页时在 Go to page 输入目标页码并点击 Go，系统只请求目标页。空值、小数和越界页码会提示错误并保留当前页。运行 python -m unittest -v tests.test_pagination 可离线测试跳页和类别筛选。

## Ask AI · 社区跟进与会议准备

启动后进入 Ask AI。五张示例卡可直接提交，English examples 提供英文问题。既有的总量、排名、趋势、单区与多区多类别月度比较仍可在同一输入框使用。例如「比较过去 6 个完整月 Brooklyn、Queens 和 Manhattan 的住宅噪音、街道噪音和非法停车请求。哪个月变化最大？」。两种趋势视图和月份选择共用同一次汇总结果。

- **Follow-up List** 默认按纽约时间查询最近 90 个完整自然日创建、未结案满 30 天的最早 10 条。明确要求「超过」时使用严格大于，要求「满」「至少」或使用默认值时包含等于。支持 1–3650 天和 1–1000 条。未写类别时查询全部。创建时间相同按请求 ID 排序。
- **Review Priorities** 默认比较最近两个完整自然月。对比期创建、查询时仍处于 Open、In Progress、Assigned、Pending、Started 的记录才可能计入长期未结案数量。先按这个数量降序，再按两期净增加量降序，最后按类别名称排序。只列出两项都大于零的类别。下拉选择类别并点击 View follow-up list 可在下方复用相同条件和计算时点，默认显示最早的 10 条。
- **Community Brief** 默认使用上个完整自然月，与再前一个完整月比较。可以在中文问题中指定英文简报，反之亦可。展开复制区域或下载 UTF-8 文本，来源、日期和纽约查询时间会一并保留。模型失败时显示规则简报，可重试。没有可用事实时不生成简报。

支持单个行政区或全市，省略时使用 Overview 当前已应用的区域。日期按请求创建时间、纽约当地时间、首尾两日均包含。可指定月份或 ISO 日期范围，例如「Queens 2026 年 8 月和 10 月优先核查清单，未结案满 60 天」。只给对比期时，默认基期为对比期开始前的一个完整自然月。期间创建的请求可以只在一部分日期达到时长门槛，结果并非整个城市的历史积压量。

本地 Qwen 按受约束的字段解析任务、条件和语言。Python 校验、统计并渲染数字，Qwen 为简报安排重点和组织问题。模型不生成数据库查询。使用官方 API，类别总数缓存 5 分钟。切换标签保留当次结果，重新提交刷新计算时点。

本地测试运行 `python -m unittest -v`。在 PowerShell 中可另行使用官方记录核对 Queens 的 Building/Use 分类及跟进清单。

    $env:LIVE="1"
    python -m unittest -v tests.test_civic.Audit
    Remove-Item Env:LIVE

## Ask AI · 处理进度与低量长期未结案

这两张卡使用本机 Ollama 和 qwen2.5:3b。没有付费接口。请在每个问题中写明行政区或全市，新分析不沿用上一题或 Overview 的筛选。可用中文、英文输入，也可指定回答语言。关闭本地 AI 后，原来的免费查询和清单仍可用。

- Is handling keeping up? 可问「比较 Brooklyn、Queens 和 Staten Island 过去六个月住宅噪音、街道噪音和非法停车的处理进度有没有跟上」。按行政区与官方类别分别比较相邻月，明确列出的两个月可不相邻。总量包括所有匹配请求。默认按创建后 30 天内结案统计，恰好 30 天计为按期。分母要求已满 30 天，且状态为 Closed 有有效结案时间，或明确未结案且无矛盾结案时间。排除时间缺失或无效的已结案请求、状态未知、信息矛盾和观察不足的请求。按纽约本地时间计算。整月尚未成熟时只列示已有样本，不据此判断。优先显示总量增加且结案率下降的组合，按百分点降幅、净增量排序。折叠区可查其他组合。微小差异不能直接说明部门表现发生实质变化。
- Low volume, long waits 可问「Queens 和 Brooklyn 最近 6 个月哪些类别量少但拖很久？未结案满 45 天，最小样本量 60，每区 3 个」。默认每区返回最多两类。先汇总所选月份的总请求量、合格样本和未结案数量，再算比例。合格样本须满阈值且当前状态明确。未结案沿用 Service Performance 的 Open、In Progress、Assigned、Pending 和 Started。按每区至少 30 个有效样本的类别总量升序取前一半，奇数向下取整，同量按官方名称排序。排除长期未结案数为零的类别，按比例、有效样本数降序，再按名称排序。不跨区补位。

默认最近 6 个完整自然月，支持明确月份和 ISO 起止日期。按创建日期筛选，首尾均含。查询时间反映当前状态，不重建历史月末的状态。官方 API 按区、类别和月分组，同一批覆盖全部所选行政区和类别，按月份分批控制查询大小。模型从受限字段中解析任务与条件，Python 校验和统计，模型只在符合实际数据的表述中生成追问或摘要。处理进度分析默认追问 1 条，可指定 1 至 10 条，例如“三件事”或“three follow-up questions”。优先选不同的行政区和类别组合，数据不足时仅展示可比较的结果。API 批次失败不会填成零。

本地测试运行 `python -m unittest -v tests.test_handling_analysis`。可在 PowerShell 运行真实核对，按原始记录重算 Queens 2026 年 10 月 Illegal Parking 的两项指标。

    $env:LIVE="1"
    python -m unittest -v tests.test_handling_analysis.Audit
    Remove-Item Env:LIVE

### 会议发言稿与双语导出

在 Ask AI 打开 Use local AI，输入“给我一份 Brooklyn 11 月的中英双语社区简报，面向居民，重点是长期未结案，开场约 30 秒”。也可使用英文，例如 “Prepare a bilingual community brief for Brooklyn in November. Focus on long-open requests and include one question for the meeting.”

- 默认跟随问题语言，可指定中文、英文或双语。开场按短、标准和扩展篇幅组织，实际时长取决于语速。
- Qwen 根据查询结果和会议目的选择重点、听众、开场方式及提问方向。Python 用同一组措辞选项和统计数值生成对应的中英文，未查询的维度仅用于提问。官方类别保留原名。
- 展开 Copy brief 可复制全部内容，Download brief 下载相同的 UTF-8 文本。关闭模型或生成失败时保留模板和查询口径。重试简报沿用同一查询时点。

## 项目目录

- `app.py` 是 Streamlit 入口，Windows 上可用 `Start.bat` 启动。
- `nyc311/` 按数据查询、分析、Qwen 和页面展示组织代码。
- `assets/`、`scripts/`、`tests/`、`docs/` 分别存放样式与图标、启动辅助脚本、测试和截图。

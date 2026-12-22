# NBA Alpha

[English](README.md) | 简体中文

独立运行的 NBA 赛前研究工具。默认只读扫描美东当天尚未开赛的比赛，显示两队在 Polymarket 全场胜负盘上的报价。可选用兼容 OpenAI Chat Completions 的模型服务分析伤病、首发和球队数据，在本地模拟交易并跟踪结果。

## Windows 快速开始

使用 Python 3.11 或更新版本。在项目根目录执行，已有虚拟环境可跳过第一行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

下表中的命令假设已激活虚拟环境。也可用 `python -m nba_alpha` 替代 `python main.py`。

| 命令 | 行为 | 需要模型密钥 |
| --- | --- | --- |
| `python main.py books` | 只读查看双方盘口、最优档深度及每 100 份的参考手续费，不写账本 | 否 |
| `python main.py scan` | 默认操作。只查询公开赛程和报价，不写数据库 | 否 |
| `python main.py check` | 检查模型配置、OpenRouter 鉴权与额度、盘口和逐场情报，不推理、不写账本 | 远程服务需要 |
| `python main.py check --probe` | 在预检通过的前提下，向模型发送首场合格比赛的资料，最多请求一次，不写账本 | 远程服务需要 |
| `python main.py run` | 生成或复用独立胜率预测，再按最新报价评估交易 | 远程服务需要 |
| `python main.py reprice` | 重新检查情报和价格，只用有效的已有预测模拟交易 | 否 |
| `python main.py report` | 离线汇总策略决策、执行结果和已结算模拟收益率 | 否 |
| `python main.py status` | 离线显示可用余额、占用金额、已实现盈亏和待结算数量 | 否 |
| `python main.py settle` | 按市场 ID 查已关闭市场，更新模拟盈亏 | 否 |
| `python main.py schedule` | 前台常驻，美东 14 点运行 run，之后每 15 分钟复评至午夜，凌晨 2 点运行 settle | 远程服务需要 |

按 Ctrl+C 退出。调度器从下一个时间点开始，停机期间错过的任务可手动运行。春季跳过凌晨 2 点时，结算顺延到 3 点。不要同时运行多个调度器，以免重复消耗模型额度。单次任务异常返回非零退出码。

## 独立胜率预测

模型只接收双方球队、开赛时间、伤病、预计首发和可用的篮球统计，返回胜率、置信度、资料质量、不确定因素、关键因素及简短说明。模型请求中不包含盘口、赔率、费用、资金、持仓和交易门槛。首次查询 Gamma 用于筛选可交易比赛。预测保存后，程序重新查询价格并计算两个方向的优势。

要单独统计新方法的收益，可按以下方式统一指定一个新账本。已有账本仍可正常结算。

```bash
python main.py run --db data/trial.db
python main.py reprice --db data/trial.db
python main.py report --db data/trial.db
python main.py settle --db data/trial.db
```

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `PREDICTION_TTL_MINUTES` | 240 | 从推理前开始计算，最晚开赛时失效，复评不延长有效期 |
| `REPRICE_INTERVAL_MINUTES` | 15 | 美东 14 点后的定时复评间隔。设为 0 关闭定时复评 |
| `PREDICTION_AUTO_REFRESH` | false | 开启后定时复评使用 `run`，预测缺失或失效时可再次调用模型，产生推理费 |

`run` 会检查比赛信息、市场 ID、篮球情报、提示词版本及模型配置。伤病、首发等资料变化时旧预测失效，仅价格变化时可复用。`reprice` 无需模型密钥，使用最后保存的模型结果，遇到预测缺失、情报改变或过期时跳过。此时可运行 `run` 更新预测。预测数据库不存在时 `reprice` 返回退出码 2。

## 执行架构

```mermaid
flowchart TD
    A[Eligible fixtures] --> B[Basketball data]
    B --> C[Independent prediction]
    C --> P[(predictions.db)]
    P --> D[Python strategy]
    Q[Fresh Gamma prices] --> D
    D --> E[(signals.db)]
    E -->|BUY| F[Dispatcher]
    F --> K[RealisticExecutor]
    K --> L[Fresh CLOB book and fees]
    L --> M[Depth and exposure limits]
    M --> N[(realistic.db)]
    N --> J
    K -->|Execution outcome| E
    F --> G[PaperExecutor]
    G --> H[PaperRisk]
    H --> I[(simulation.db)]
    G -->|Execution outcome| E
    E --> J[Report]
    I --> J
```

每次价格评估产生一条独立信号，通过 `prediction_id` 关联预测。程序在执行前保存信号 ID、双方报价、选择的球队、模型名称、响应和策略决策。无效响应记为错误，不开仓。

分发器依次向已启用的执行器传递同一个不可变买入信号。执行器各自管理账户和风控，一个执行器失败时仍会尝试其余执行器。目前提供理想模拟盘和订单簿模拟盘，均不使用钱包。

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `PAPER_ENABLED` | `true` | 启用按 Gamma 参考价成交的理想盘 |
| `REALISTIC_ENABLED` | 未配置时跟随 `PAPER_ENABLED` | 启用独立的订单簿模拟盘。两个模拟开关都关闭时只保存信号 |
| `LIVE_ENABLED` | `false` | 设为 `true` 会在模型调用前拒绝执行 |
| `PAPER_INITIAL_BALANCE` | `1000` | 只在创建新账户时生效，不重置已有余额 |
| `PAPER_POSITION_RATIO` | `0.10` | 每笔可用资金比例，大于 0 且不超过 1 |
| `PAPER_MAX_ORDER_SIZE` | `50` | 单笔模拟投入上限 |
| `PAPER_MIN_ORDER_SIZE` | `2` | 低于此金额时放弃开仓 |

默认命令仍为只读扫描。纯分析模式下也需使用 `run` 才能保存信号。只要有一个启用的账户尚未成交，再次运行就可能重新调用模型并产生推理费用。已成交的账户会跳过该场比赛的新信号。修改配置后请重启调度器。

## 订单簿模拟盘

更新服务器后，先在虚拟环境执行 `python -m pip install -r requirements.txt --index-url https://pypi.org/simple` 安装官方 SDK，再用 `python main.py books` 验证公开盘口。已有配置若启用了模拟盘且未指定新开关，将同时启用双盘。若只想保留理想盘，设置 `REALISTIC_ENABLED=false`。

模型返回后重新检查市场和球队对应的资产，按价格从低到高消耗卖盘。盘口过期、单边、交叉、比赛已开始、市场规则不匹配或费率未知时不模拟成交。份额按 0.01 向下取整，并校验市场最低份额和最低货款。有效快照、风控参数、成交档位和拒绝原因存入 `data/realistic.db`，自定义路径为 `<账本路径>.realistic.db`。

每次读取[市场费用参数](https://docs.polymarket.com/market-data/market-details)，只有明确免手续费时才使用零费率。指数为 1 的吃单费用按[官方公式](https://docs.polymarket.com/trading/fees)逐档计算，按四舍五入保留五位小数。价格 0.40、费率参数 0.05、成交 100 份时，手续费为 1.20，未加固定成本的总额为 41.20，盈亏平衡胜率为 41.2%。不预扣返佣，价差和滑点已体现在成交均价中，不重复扣费。

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `BOOK_PARTICIPATION` | 0.05 | 分别限制合格卖盘的货款占比和附近买盘的退出份额占比，不保证能退出 |
| `BOOK_MAX_SLIPPAGE` | 0.01 | 买入上限为参考价加此值，退出深度取买一价减此值以内 |
| `BOOK_MAX_SPREAD` | 0.02 | 买卖一档最大绝对价差 |
| `BOOK_MIN_NET_EDGE` | 0.05 | 原始策略通过后，每档再检查扣费后优势，最终以含全部成本的每份价格复核 |
| `BOOK_MAX_AGE_SECONDS` | 15 | 计算仓位时盘口允许的最大秒数，需校准服务器时钟 |
| `BOOK_MAX_OPEN_RATIO` | 0.30 | 未结算总成本占初始资金的上限 |
| `BOOK_DAILY_LOSS_RATIO` | 0.15 | 未结算总成本加美东当日已结算亏损的上限，盈利不抵扣 |
| `BOOK_FIXED_COST` | 0 | 每笔成交附加成本。未自动计入 Gas、兑付、跨链或模型费用 |

参数为模拟假设。订单簿账本以百万分之一为单位，预算和冻结资金包含货款、吃单费和固定成本。净盈亏等于兑付金额减总成本。盘口快照不能完全还原撤单、排队及逐笔撮合的舍入差异。

`report` 对已结算仓位分列毛盈亏、手续费、固定成本和净盈亏。`Matched signals` 包含两个账户用同一信号 ID 成交的所有仓位，包括未结算仓位。以订单簿模拟盘的成交份额为准，分别按参考价和模拟成交价计算货款差额，再加上手续费和固定成本，避免把仓位或场次的差异算成交易成本。

## 配置与存储

- 在项目根目录的 `.env` 配置 [模型参数](.env.example)。`LLM_BASE_URL` 默认指向 OpenRouter 的 `https://openrouter.ai/api/v1`，程序自动追加 `/chat/completions`。自定义远程服务使用 HTTPS，必须单独填写 `LLM_API_KEY`。本机回环地址允许 HTTP 和空密钥。
- `LLM_MODEL` 指定模型，需支持 JSON 对象输出。`LLM_TIMEOUT` 是请求超时秒数，默认 60。`LLM_TEMPERATURE` 默认为 0.2。`LLM_MAX_TOKENS` 留空时使用服务端默认值。切换服务时请同步更换通用密钥。
- 首次部署先运行 `check`。OpenRouter 的只读检查不会消耗推理额度，若密钥无权查看余额将发出警告。自定义端点只校验本地配置。检查返回 1 表示存在错误，2 表示无合格比赛可验证。随后用 `check --probe` 确认实际推理成功，再运行 `run` 和 `schedule`。这三种推理操作会向已配置的模型服务发送比赛资料，可能产生费用。免费模型也可能限流。定时任务不会自动切换模型。
- `CTG_SESSION_ID` 用于可选的 Cleaning the Glass 数据。缺少高级统计时记录警告并省略空表。看到受限提示时检查会话与订阅。
- 模拟交易不会加载钱包、授权资金或提交真实订单。
- 预测存入 `data/predictions.db` 或 `<账本路径>.predictions.db`，保留输入快照、模型配置（不含密钥）、提示词版本、响应和时间戳。信号存入 `data/signals.db` 或 `<账本路径>.signals.db`，通过 `signal_id` 关联模拟仓位。旧信号不补造预测 ID，已有仓位保留原始资金和结算方式。
- `settle` 也会为未成交的比赛记录已确认赛果。`report` 对每场比赛和市场的首份预测计算主队二元 Brier 分数和对数损失，两项指标越低表示预测误差越小。多次复评不增加样本数。
- 报告按分析次数统计决策，模拟 ROI 为已实现盈亏除以已结算投入总额。订单簿模拟盘的投入总额包含手续费和固定成本。
- `status` 和 `report` 只读打开已有数据库。`report` 按信号 ID 对照各启用账户的仓位和日志中的 `FILLED` 记录。任一侧缺失时列出对应 ID，返回退出码 1，不自动修复。没有信号 ID 的历史仓位不参与对账。各数据库独立提交，若检查时正在执行交易，请在执行完成后复查。

## 数据与模拟规则

1. ESPN 提供赛程。根据美东比赛日、客队和主队查询 Gamma，仅接受双方均匹配、允许下单且尚未关闭的全场胜负盘。没有对应市场时跳过。报价为市场快照，可能无法按该价格成交。
2. 每轮按需抓取一次 CBS 伤病和 FantasyData 预计首发。球员状态缺失或伤病表结构异常时视为未知，首发需有 5 个不同的名字。缺少任意一队伤病数据且两队首发不完整时跳过。网站改版或访问限制会影响覆盖率。
3. Python 校验双方胜率，资料质量为 LOW 时跳过，置信度仅记录供分析。比较两队胜率减去对应报价的差值，选择差值较大的一方，至少达到 5 个百分点才允许模拟。订单簿模拟盘还需通过扣除执行成本后的净优势检查。
4. 默认初始模拟资金 1,000，单笔使用可用余额的 10%，上限 50，低于 2 跳过。理想盘以分存储，未结算金额占用余额。比赛 ID 和市场 ID 分别唯一，重复运行无法重复记账。
5. 只在同一市场关闭、双方一致且结果为 1 和 0 时结算。胜方每份兑付一个单位，减去总开仓成本得到净收益。负方损失全部开仓成本。只有理想盘忽略手续费、滑点和市场深度。撤销、平分或尚未确认的结果保持待结算。

## 维护

入口为 `main.py` 或 `python -m nba_alpha`。`nba_alpha/` 下的 `cli.py` 组装服务，`config.py` 读取执行配置，`scheduler.py` 计算调度时间，`pipeline.py` 串联分析与结算流程。

| 目录 | 职责 |
| --- | --- |
| `domain/` | 比赛、市场、预测、信号及模拟订单的数据结构 |
| `providers/` | ESPN、CBS、FantasyData、Cleaning the Glass 及球队名称映射 |
| `providers/polymarket/` | Gamma 报价和赛果、CLOB 快照及可选的公开 WebSocket 订阅 |
| `intelligence/` | 收集每日快照，筛选比赛资料并验证覆盖度 |
| `prediction/` | 模型配置、提示词、推理及部署检查 |
| `strategy/` | 验证预测、判断优势、估算成交及手续费 |
| `risk/` | 单笔仓位、风险敞口、每日亏损上限和盘口限制 |
| `execution/` | 分发共享信号，运行两个独立模拟账户 |
| `storage/` | 信号、订单及仓位的 SQLite 事务 |
| `reporting/` | 收益、同信号成本比较及对账 |
| `wallet/` | 预留签名器和密钥库接口 |

可选的 `market_events` 接收 SDK 的 `AsyncPublicClient` 和资产 ID，退出时关闭订阅。定时模拟仍在每笔合格买入前重新拉取 CLOB 快照。`execution/live.py` 在推理前拒绝实盘模式，当前没有接入签名或真实下单。

```powershell
python -m unittest discover -s tests -v
python -m pip install ruff
ruff check nba_alpha tests main.py
ruff format --check nba_alpha tests main.py
```

测试使用固定响应、临时数据库和内存数据库，不读取钱包、不消耗模型额度。

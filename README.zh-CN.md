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
| `python main.py scan` | 默认操作。只查询公开赛程和报价，不写数据库 | 否 |
| `python main.py check` | 检查模型配置、OpenRouter 鉴权与额度、盘口和逐场情报，不推理、不写账本 | 远程服务需要 |
| `python main.py check --probe` | 在预检通过的前提下，向模型发送首场合格比赛的资料，最多请求一次，不写账本 | 远程服务需要 |
| `python main.py run` | 保存分析信号，将合格的买入信号分发给已启用的执行器 | 远程服务需要 |
| `python main.py report` | 离线汇总策略决策、执行结果和已结算模拟收益率 | 否 |
| `python main.py status` | 离线显示可用余额、占用金额、已实现盈亏和待结算数量 | 否 |
| `python main.py settle` | 按市场 ID 查已关闭市场，更新模拟盈亏 | 否 |
| `python main.py schedule` | 前台常驻，美东 14 点运行 run，次日凌晨 2 点运行 settle | 远程服务需要 |

按 Ctrl+C 退出。调度器从下一个时间点开始，停机期间错过的任务可手动运行。春季跳过凌晨 2 点时，结算顺延到 3 点。不要同时运行多个调度器，以免重复消耗模型额度。单次任务异常返回非零退出码。

## 执行架构

```mermaid
flowchart TD
    A[Schedule and market prices] --> B[Game intelligence]
    B --> C[Model analysis]
    C --> D[Strategy and validation]
    D --> E[(signals.db)]
    E -->|BUY| F[Dispatcher]
    F --> G[PaperExecutor]
    G --> H[PaperRisk]
    H --> I[(simulation.db)]
    G -->|Execution outcome| E
    E --> J[Report]
    I --> J
```

每轮对每场合格比赛最多分析一次。程序先保存信号 ID、双方报价、模型名称、响应和策略决策，包括模型跳过、风险未通过及概率差不足的情况。无效响应记为错误。

分发器依次向已启用的执行器传递同一个不可变买入信号。执行器各自管理账户和风控，一个执行器失败时仍会尝试其余执行器。目前仅实现模拟盘。

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `PAPER_ENABLED` | `true` | 设为 `false` 时只保存信号，不开仓、不结算 |
| `LIVE_ENABLED` | `false` | 设为 `true` 会在模型调用前拒绝执行 |
| `PAPER_INITIAL_BALANCE` | `1000` | 只在创建新账户时生效，不重置已有余额 |
| `PAPER_POSITION_RATIO` | `0.10` | 每笔可用资金比例，大于 0 且不超过 1 |
| `PAPER_MAX_ORDER_SIZE` | `50` | 单笔模拟投入上限 |
| `PAPER_MIN_ORDER_SIZE` | `2` | 低于此金额时放弃开仓 |

默认命令仍为只读扫描。纯分析模式下也需使用 `run` 才能保存信号。再次运行时可重新分析未成交的比赛，所有已启用执行器都已记账的比赛会跳过。修改配置后请重启调度器。

## 配置与存储

- 在项目根目录的 `.env` 配置 [模型参数](.env.example)。`LLM_BASE_URL` 默认指向 OpenRouter 的 `https://openrouter.ai/api/v1`，程序自动追加 `/chat/completions`。自定义远程服务使用 HTTPS，必须单独填写 `LLM_API_KEY`。本机回环地址允许 HTTP 和空密钥。
- `LLM_MODEL` 指定模型，需支持 JSON 对象输出。`LLM_TIMEOUT` 是请求超时秒数，默认 60。`LLM_TEMPERATURE` 默认为 0.2。`LLM_MAX_TOKENS` 留空时使用服务端默认值。切换服务时请同步更换通用密钥。
- 首次部署先运行 `check`。OpenRouter 的只读检查不会消耗推理额度，若密钥无权查看余额将发出警告。自定义端点只校验本地配置。检查返回 1 表示存在错误，2 表示无合格比赛可验证。随后用 `check --probe` 确认实际推理成功，再运行 `run` 和 `schedule`。这三种推理操作会向已配置的模型服务发送比赛资料，可能产生费用。免费模型也可能限流。定时任务不会自动切换模型。
- `CTG_SESSION_ID` 用于可选的 Cleaning the Glass 数据。缺少高级统计时记录警告并省略空表。看到受限提示时检查会话与订阅。
- 模拟交易不会加载钱包、授权资金或提交真实订单。
- 信号存入 `data/signals.db`，模拟仓位存入 `data/simulation.db`，用 `signal_id` 关联。已有仓位保留原始资金记录，历史信号 ID 为空。独立实验可在 `run`、`report`、`status`、`settle` 和 `schedule` 中统一加上 `--db data/experiment.db`，对应信号库为 `data/experiment.db.signals.db`。
- 报告按分析次数统计决策，模拟 ROI 为已实现盈亏除以已结算投入总额。两个数据库分别提交，若成交后进程在执行结果写入前中断，可用信号 ID 对照模拟账本核查。

## 数据与模拟规则

1. ESPN 提供赛程。根据美东比赛日、客队和主队查询 Gamma，仅接受双方均匹配、允许下单且尚未关闭的全场胜负盘。没有对应市场时跳过。报价为市场快照，可能无法按该价格成交。
2. 每轮按需抓取一次 CBS 伤病和 FantasyData 预计首发。球员状态缺失或伤病表结构异常时视为未知，首发需有 5 个不同的名字。缺少任意一队伤病数据且两队首发不完整时跳过。网站改版或访问限制会影响覆盖率。
3. 模型给出风险判断和胜率。程序验证双方概率范围、概率和、目标球队和风险状态。所选球队的模型胜率至少比对应报价高 5 个百分点才允许模拟。模型估计未经校准，不代表可靠收益。
4. 默认初始模拟资金 1,000，单笔使用可用余额的 10%，上限 50，低于 2 跳过。金额以分存储，未结算金额占用余额。比赛 ID 和市场 ID 分别唯一，重复运行无法重复记账。
5. 只在同一市场关闭、双方一致且结果为 1 和 0 时结算。胜方净收益为投入金额除以买入价再减去本金，负方损失本金。不计手续费、滑点或市场深度。撤销、平分或尚未确认的结果保持待结算。

## 维护

`nba_alpha/cli.py` 负责命令和定时调度，`pipeline.py` 串联流程。数据源位于 `feeds.py`、`teams.py` 和 `intelligence.py`。模型参数和请求在 `llm.py`，提示词与比赛输入在 `analyzer.py`，部署检查在 `preflight.py`，决策规则在 `domain.py`，分发和模拟风控在 `execution.py`，信号库与账本分别在 `signals.py` 和 `ledger.py`。

```powershell
python -m unittest discover -s tests -v
python -m pip install ruff
ruff check nba_alpha tests main.py
ruff format --check nba_alpha tests main.py
```

测试使用固定响应、临时数据库和内存数据库，不读取钱包、不消耗模型额度。

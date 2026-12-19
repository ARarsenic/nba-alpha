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
| `python main.py paper` | 获取情报、调用模型、检查决策、记录模拟仓位 | 远程服务需要 |
| `python main.py status` | 离线显示可用余额、占用金额、已实现盈亏和待结算数量 | 否 |
| `python main.py settle` | 按市场 ID 查已关闭市场，更新模拟盈亏 | 否 |
| `python main.py schedule` | 前台常驻，美东 14 点运行 paper，次日凌晨 2 点运行 settle | 远程服务需要 |

`python scheduler.py` 保留为定时入口。按 Ctrl+C 退出。调度器从下一个时间点开始，停机期间错过的任务可手动运行。春季跳过凌晨 2 点时，结算顺延到 3 点。不要同时运行多个调度器，以免重复消耗模型额度。单次任务异常返回非零退出码。

## 配置与迁移

- 在项目根目录的 `.env` 配置 [模型参数](.env.example)。`LLM_BASE_URL` 默认指向 OpenRouter 的 `https://openrouter.ai/api/v1`，程序自动追加 `/chat/completions`。自定义远程服务使用 HTTPS，必须单独填写 `LLM_API_KEY`。本机回环地址允许 HTTP 和空密钥。
- `LLM_MODEL` 指定模型，需支持 JSON 对象输出。`LLM_TIMEOUT` 是请求超时秒数，默认 60。`LLM_TEMPERATURE` 默认为 0.2。`LLM_MAX_TOKENS` 留空时使用服务端默认值。旧的 `MODEL_NAME` 仍可用。仅默认 OpenRouter 地址兼容 `OPENROUTER_API_KEY` 和旧 `DASHSCOPE_API_KEY` 中以 `sk-or-` 开头的密钥。切换服务时请同步更换通用密钥。
- 首次部署先运行 `check`。OpenRouter 的只读检查不会消耗推理额度，若密钥无权查看余额将发出警告。自定义端点只校验本地配置。检查返回 1 表示存在错误，2 表示无合格比赛可验证。随后用 `check --probe` 确认实际推理成功，再运行 `paper` 和 `schedule`。这三种推理操作会向已配置的模型服务发送比赛资料，可能产生费用。免费模型也可能限流。定时任务不会自动切换模型。
- `CTG_SESSION_ID` 用于可选的 Cleaning the Glass 数据。缺少高级统计时记录警告并省略空表。看到受限提示时检查会话与订阅。
- 已移除 Clawdbot/OpenClaw 技能入口、钱包解锁、链上授权和真实下单。旧实现保留在 Git 提交 `74dba21`，可用 `git show 74dba21:main.py` 查看。已有的旧定时任务若调用 `main.py` 将只读扫描。
- 默认独立使用 `data/simulation.db`，首次访问自动创建，不迁移旧账本或密钥。除 scan 和 check 外，各命令可加 `--db data/experiment.db`，同一实验应使用相同路径。旧的 `live_ledger.db`、`paper_ledger.db` 与 `keystore.json` 均无需提供。

## 数据与模拟规则

1. ESPN 提供赛程。根据美东比赛日、客队和主队查询 Gamma，仅接受双方均匹配、允许下单且尚未关闭的全场胜负盘。没有对应市场时跳过。报价为市场快照，可能无法按该价格成交。
2. 每轮按需抓取一次 CBS 伤病和 FantasyData 预计首发。球员状态缺失或伤病表结构异常时视为未知，首发需有 5 个不同的名字。缺少任意一队伤病数据且两队首发不完整时跳过。网站改版或访问限制会影响覆盖率。
3. 模型给出风险判断和胜率。程序验证双方概率范围、概率和、目标球队和风险状态。所选球队的模型胜率至少比对应报价高 5 个百分点才允许模拟。模型估计未经校准，不代表可靠收益。
4. 初始模拟资金 1,000，单笔使用可用余额的 10%，上限 50，低于 2 跳过。金额以分存储，未结算金额占用余额。比赛 ID 和市场 ID 分别唯一，重复运行无法重复记账。
5. 只在同一市场关闭、双方一致且结果为 1 和 0 时结算。胜方净收益为投入金额除以买入价再减去本金，负方损失本金。不计手续费、滑点或市场深度。撤销、平分或尚未确认的结果保持待结算。

## 维护

`nba_alpha/cli.py` 负责命令和定时调度，`pipeline.py` 串联流程。数据源位于 `feeds.py`、`teams.py` 和 `intelligence.py`。模型参数和请求在 `llm.py`，提示词与比赛输入在 `analyzer.py`，部署检查在 `preflight.py`，决策规则在 `domain.py`，SQLite 事务在 `ledger.py`。

```powershell
python -m unittest discover -s tests -v
python -m pip install ruff
ruff check nba_alpha tests main.py scheduler.py
ruff format --check nba_alpha tests main.py scheduler.py
```

测试使用固定响应和内存数据库，不读取钱包、不消耗模型额度。旧的本地 `test/` 目录是个人调试脚本，不参与测试。

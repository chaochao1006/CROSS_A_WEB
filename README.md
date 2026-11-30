# Supertrend 股票网页监控

网页包含日线 Supertrend、SMC、SMC-选、Supertrend-选和短线风险。两个 Supertrend 模块使用 ATR(10) × 3。

新增 `st-板` 页面预览：计划以信号计算日 T 的上一交易日收盘封板名单为动态股票池，仅保留沪深主板，排除科创板、创业板、北交所。规则沿用日线 Supertrend ATR(10) × 3，收盘确认、下一交易日开盘执行。页面展示当日触发、持有、观望及每日封板股票池与延续跟踪，日期和统计值均明确标记待接入，未使用模拟数据。股票退出每日封板名单后继续跟踪5个交易日：首次不在名单的交易日为第1天，第6个交易日移出，周末及休市日不计数。期间重新入池则清除离池计时，下次退出重新计时；去重展示。页面增加跟踪状态、退出名单日、剩余跟踪交易日（包含当前交易日）和跟踪到期日，到期不产生强制卖出信号。当前尚未接入封板数据、计算或定时任务。

`st-板` 另设“当日名单：往前3个交易日买入信号”：仅针对当日封板名单，以信号计算日 T 为基准检查 T−1、T−2、T−3（不含当天，跳过周末和休市日）是否出现 Supertrend 买入事件。展示历史触发日、距今交易日数、原计划执行日、当前方向及买入后是否卖出；完整池拟标记有/无/数据不足，纯延续跟踪股票显示不适用。该回看不补发买入指令，不改变当日触发或交易规则。目前仍为页面字段预览，实际检查待接入。

短线风险使用独立的 `short_risk_pool.json`：000977 浪潮信息、002015 协鑫能科、600483 福能股份、000921 海信家电、600619 海立股份、000543 皖能电力、001339 智微智能（共7只）。沿用美股短线风险模块的反弹过滤与过热评分；至少4项反弹条件成立后计算风险，风险分严格大于6分才触发。使用A股已收盘复权日线，至少60日有效数据，18个月指标窗口；过期或失败行情不触发。网页展示当日触发、风险排名、指标状态与历史记录，不自动下单。输出在 `data/short-risk/`，运行 `python run_short_risk.py` 可单独更新，云端工作流会定时执行。

SMC 和 Supertrend 共用 `stock_pool.json` 及同一批已收盘复权日线。SMC 使用 Swing 长度 50，监控绿色 Swing BOS 和 CHoCH，页面显示当日触发、股票池状态和历史触发。SMC 快照与历史分别保存为 `data/smc/latest.json` 和 `data/smc/history.json`。

SMC-选和 Supertrend-选共用 `smc_selected_pool.json` 中的 194 只 A 股。2026-11-18 按手动删减后的 `行业排序A股估值筛选_100至1000亿_2026-11-09_东方财富行业排序.xlsx` 更新，保留表中股票顺序，替换原621只名单。定时任务对选股池拉取一批日线，再分别按 SMC 和 Supertrend 的规则计算。结果保存在 `data/smc-selected/` 和 `data/super-trend-selected/`。本地可用 `python run_smc_selected.py` 更新这两个模块。

页面依次显示：当日买入/卖出触发、当前持有、当前观望；历史触发和异常取数放在折叠区。
买入/卖出只在收盘趋势翻转当天出现，订单规则为下一可交易日开盘执行。当前持有/观望是策略方向，不是实际账户仓位。

## 股票池

编辑 `stock_pool.json` 的 `tickers` 列表即可调整股票池；`names` 是中文名称映射。
普通股票池共84只（80只A股、4只港股）。代码必须用引号保留前导零，港股格式如 `02476.HK`。

## 本地运行

```powershell
cd "C:\Users\81975\Desktop\每日报告\A\CROSS_A_WEB"
python -m pip install -r requirements.txt
python run_monitor.py
python -m streamlit run streamlit_app.py
```

## 自动更新

GitHub Actions 的 **Supertrend Monitor** 每个工作日北京时间18:17运行，A股和港股均已收盘；支持 `Run workflow` 手动刷新。
推送代码后，手动运行一次该工作流，网页读取新的 `data/latest.json` 和 `data/history.json`。
网页的刷新按钮只重新读取快照，不能替代后台行情更新。

## 部署

保持现有Streamlit Community Cloud仓库及入口 `streamlit_app.py` 即可，无需新建网页。
本地修改需要提交并推送到部署使用的GitHub分支，云端才会更新。

## 数据与规则

- 从2016年或最早可用数据计算；前9根只用于初始化ATR。
- A股按交易日历和北京时间15:15后确认收盘；港股按XHKG日历，计入最多10分钟收市竞价后再等待15分钟，支持半日市。
- 拒绝周/月/季线数据和不合法OHLC；股票数据过期或取数失败时单独显示，不伪装成观望或新触发。
- 默认东方财富前复权，早期含非正价格时改用后复权并归一至最新报价；网页披露该口径。港股另有经过日线周期校验的Yahoo备用源。
- 本模块仅计算信号，不训练模型、不调用LLM、不连接券商，也不自动交易。
- 重复运行按股票、信号日和买卖方向去重；历史最多保存1000条。
- 港股交易时段依据：[港交所证券市场交易时间](https://www.hkex.com.hk/Services/Trading-hours-and-Severe-Weather-Arrangements/Trading-Hours/Securities-Market?sc_lang=en)。

## 检查

```powershell
python -m unittest discover -s tests -v
```

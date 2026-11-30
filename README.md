# Supertrend 股票网页监控

## st-板：涨停封板股票的买入监控

涨停池缓存及新响应均检查股票代码唯一性、记录数与接口总数一致性；重复或缺漏时跳过缓存并加时间戳重试，不再直接去重后当作完整名单。买入触发表同时显示最近涨停封板日、剩余跟踪交易日与到期日；“当日买入”是当日新出现ST买入，不要求当日也涨停，延续跟踪中的股票也可触发。

使用最近一个已收盘交易日 T 的涨停封板名单和截至 T 日收盘的日线，选股日与信号计算日一致。仅保留沪深主板，排除科创板、创业板、北交所、跌停封板及收盘开板。东方财富涨停池本身不含ST股票和未中断连续一字涨停的新股，页面明确提示这一覆盖范围。

沿用日线 Wilder ATR(10) × 3，仅监控买入。T 日新买入信号计划在下一交易日开盘执行；当日名单另行检查 T−1、T−2、T−3 的历史买入，不补发指令。离池后继续跟踪5个交易日：退出首日为第1天，第6天移除；再次入池重置计时，周末和休市日不计数。历史期重建使用包含T日的最近6个交易日名单，保证5日跟踪完整。

`python st_limit_monitor.py` 自动选择已完成收盘且预留15分钟数据落地时间的A股交易日。与其他模块同属 `Supertrend Monitor` 工作流，每个工作日北京时间18:17启动。周末和休市日沿用最近交易日；同日重跑按股票和信号日期去重。结果输出 `data/st-limit/latest.json`、`history.json`，云端统一提交，网页展示行情日期及生成时间。正常行情覆盖不足90%会报告失败，异常股票不显示正常买入信号。

`python st_limit_monitor.py --as-of 2026-11-26` 可按相同的新规则历史试跑，输出 `trial-日期.json` 和 `trial.json`，不覆盖每日结果。网页优先读取每日结果，仅在没有有效每日结果时显示新版历史试跑；旧版错位日期结果不再显示。复用2016年起或上市起的日线算法，并截断至指定日期。历史入池逐条与不复权收盘价及最高价核验；原始返回和价格缓存放在被Git忽略的 `data/st-limit/audit-日期/`。

网页同时包含 Supertrend、SMC、SMC-选、Supertrend-选和短线风险，其他模块规则不变。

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

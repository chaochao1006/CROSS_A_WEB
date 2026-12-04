"""Daily Supertrend and SMC dashboard."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT=Path(__file__).resolve().parent
DATA_DIR=Path(os.environ.get('SUPER_TREND_DATA_DIR',ROOT/'data'))


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):
        return {}


def table(records,events=False):
    rows=[]
    for item in records:
        row={'代码':item['ticker'],'名称':item.get('company_name',''),'市场':item.get('market',''),
             '行情日期':item.get('data_date',''),'收盘价':item.get('close'),'Supertrend线':item.get('supertrend')}
        if events:
            row['触发信号']=item.get('signal',item.get('event',''))
            if item.get('execution_date'):
                row['计划执行日']=item['execution_date']
        else:
            row.update({'当前信号':item.get('state'),'最近触发日':item.get('last_event_date',''),'最近触发':item.get('last_event','')})
        rows.append(row)
    return pd.DataFrame(rows)


def render_smc(module, title):
    st.title(f'{title} 股票监控')
    folder = DATA_DIR / module
    latest = load_json(folder/'latest.json')
    if latest.get('module') != module or latest.get('schema_version') != 1 or latest.get('data_interval') != '1d':
        st.info(f'等待首次 {title} 数据更新。可运行 GitHub Actions 中的 Supertrend Monitor。')
        return
    st.caption(f"日线 Swing 长度 {latest['swing_length']} · 收盘确认绿色 Swing BOS 或 CHoCH")
    dates = ' ｜ '.join(f"{'A股' if market == 'A' else '港股'} {day}" for market, day in latest['market_dates'].items())
    st.caption(f"快照交易日 {dates} ｜ 北京时间更新于 {latest['run_time_cn']}")
    records = latest['records']
    fresh = sum(row['health'] == '正常' for row in records)
    st.caption(f"股票池 {len(records)} 只 ｜ 正常 {fresh} 只 ｜ 行情异常或不足 {len(records) - fresh} 只")
    labels = {'ticker':'代码','company_name':'名称','market':'市场','data_date':'行情日期',
              'signal':'触发信号','close':'复权收盘价','level':'突破结构价位','health':'数据状态',
              'last_event':'最近触发','last_event_date':'最近触发日','error':'原因'}
    event_columns = ['ticker','company_name','market','data_date','signal','close','level']
    st.subheader('当日触发记录')
    if latest['triggers']:
        st.dataframe(pd.DataFrame(latest['triggers']).reindex(columns=event_columns).rename(columns=labels),
                     width='stretch',hide_index=True)
    elif fresh:
        st.info('行情正常的股票中，快照交易日无绿色 Swing BOS 或 CHoCH。')
    else:
        st.warning('本次没有可确认的日线行情。')
    with st.expander('股票池与数据状态'):
        columns = ['ticker','company_name','market','data_date','health','last_event','last_event_date','error']
        st.dataframe(pd.DataFrame(records).reindex(columns=columns).rename(columns=labels),
                     width='stretch',hide_index=True)
    with st.expander('历史触发'):
        history = load_json(folder/'history.json')
        if history.get('module') == module and history.get('records'):
            st.dataframe(pd.DataFrame(history['records']).reindex(columns=event_columns).rename(columns=labels),
                         width='stretch',hide_index=True)
        else:
            st.info('暂无历史触发。')


def render_short_risk():
    st.title('短线风险监控')
    folder = DATA_DIR / 'short-risk'
    latest = load_json(folder / 'latest.json')
    st.caption('日线反弹过滤与过热评分；风险分至少7分触发提醒，不是自动卖出指令。')
    if latest.get('module') != 'short-risk' or latest.get('schema_version') != 1 or latest.get('data_interval') != '1d':
        st.info('等待首次短线风险数据更新。请运行 GitHub Actions 中的 Supertrend Monitor。')
        return
    records = latest.get('records', [])
    st.caption(f"最新完整交易日：{latest.get('market_dates', {}).get('A', '')} ｜ "
               f"股票池 {len(records)} 只 ｜ 正常 {latest.get('success_count', 0)} 只 ｜ "
               f"更新于北京时间 {latest.get('run_time_cn', '')}")
    labels = {'ticker':'代码', 'company_name':'名称', 'data_date':'行情日期', 'close':'复权收盘价',
              'rebound_state':'反弹状态', 'rebound_score':'反弹分', 'short_risk_score':'风险分',
              'risk_level':'风险等级', 'risk_sources':'主要风险', 'rsi6':'RSI6', 'rsi12':'RSI12',
              'deviation20':'偏离MA20(%)', 'return5':'近5日涨幅(%)', 'volume_ratio':'量比',
              'health':'数据状态', 'error':'原因', 'data_warning':'数据提示'}
    columns = ['ticker', 'company_name', 'data_date', 'close', 'rebound_state', 'rebound_score',
               'short_risk_score', 'risk_level', 'risk_sources']

    def show(rows, cols):
        data = pd.DataFrame(rows).reindex(columns=cols)
        if 'risk_sources' in data:
            data['risk_sources'] = data['risk_sources'].map(lambda value: '；'.join(value) if isinstance(value, list) else value)
        st.dataframe(data.rename(columns=labels), width='stretch', hide_index=True)

    st.subheader('当日触发记录')
    if latest.get('triggers'):
        show(latest['triggers'], columns)
    elif latest.get('success_count', 0):
        st.info('最新完整交易日暂无风险分达到7分的股票。')
    else:
        st.warning('本次没有可确认的日线行情，不能据此判断风险。')
    st.subheader('股票池风险排名')
    fresh = [row for row in records if row.get('health') == '正常']
    if fresh:
        show(fresh, columns)
    st.caption('未形成反弹时风险分为0，不代表股票安全。连续多日达标可逐日记录，同日重复运行不重复追加。')
    with st.expander('指标明细与数据状态'):
        show(records, ['ticker', 'company_name', 'data_date', 'rsi6', 'rsi12', 'deviation20',
                       'return5', 'volume_ratio', 'health', 'error', 'data_warning'])
    with st.expander('历史风险触发'):
        history = load_json(folder / 'history.json')
        if history.get('module') == 'short-risk' and history.get('records'):
            show(history['records'], columns)
        else:
            st.info('暂无历史风险触发。')
    with st.expander('评分规则'):
        st.write('收盘价高于MA5/10/20、MA5高于MA10、RSI12大于50、近5日和10日涨幅为正：每项1分，至少4分才计算风险。')
        st.write('风险加分：偏离MA20超过8%/15%为1/2分；RSI6超过75/85为1/2分；RSI12超过65/75为1/2分；K和D均大于80为1分；J大于100为2分；近5日涨幅超过15%/25%为1/2分；近5日曾量比至少1.8且当天量比下降为1分；收盘跌破MA5为1分；RSI6下降为1分；KDJ高位死叉为2分。同一项目取较高档。')
        st.write('0—3分：反弹正常；4—5分：偏热；6—7分：过热；8分及以上：衰竭风险。触发门槛严格大于6分。行情过期、失败或不足60日不触发。')


def render_trend_selection(snapshot):
    st.subheader('趋势优选')
    ranking = snapshot.get('trend_selection') or {}
    if ranking.get('version') != 2 or ranking.get('score_max') != 20 or ranking.get('as_of') != snapshot['as_of']:
        st.info('等待与当前行情日期一致的趋势评分，请运行日更任务更新评分数据。')
        return
    benchmark = ranking.get('benchmark', {})
    st.caption(f"按 {snapshot['as_of']} 收盘数据评分 · 比较基准：沪深300 · 总分0–20分，保留1位小数 · 总分越高越靠前。")
    columns = st.columns(3)
    columns[0].metric('候选股票', ranking['candidate_count'])
    columns[1].metric('已完成评分', ranking['ranked_count'])
    columns[2].metric('评分数据不足', ranking['unavailable_count'])
    scope = st.selectbox('查看候选范围', ['全部', '当日名单', '延续跟踪'], key='trend_selection_scope')
    rows = [r for r in ranking['records'] if scope=='全部' or r['tracking_state']==scope]
    labels = {'rank':'优选排名','priority':'优先级','ticker':'代码','company_name':'名称',
              'tracking_state':'跟踪状态','total_score':'总评分（0–20）',
              'volume_multiple20':'前20日均量倍数','volume_label':'放量级别',
              'trend_score':'均线趋势分（0–8）','relative_score':'相对强度分（0–6）',
              'anti_chase_score':'防追高分（0–6）','excess_return20':'20日超额收益（百分点）',
              'distance_ma20_pct':'偏离MA20（%）','pe_ttm':'入池日PE-TTM','buy_date':'买入信号日期',
              'ma20':'MA20','ma60':'MA60','ma60_previous5':'5根日线前MA60',
              'stock_return20':'个股20日收益（%）','benchmark_return20':'沪深300同期收益（%）',
              'error':'评分数据提示'}
    fields = list(labels)
    table = pd.DataFrame(rows).reindex(columns=fields).rename(columns=labels)
    st.dataframe(table, width='stretch', hide_index=True,
                 column_config={**{labels[key]:st.column_config.NumberColumn(format='%.1f')
                                  for key in ['total_score','relative_score','anti_chase_score']},
                                **{labels[key]:st.column_config.NumberColumn(format='%.2f')
                                for key in ['excess_return20','distance_ma20_pct','pe_ttm','ma20','ma60',
                                            'ma60_previous5','stock_return20','benchmark_return20']}})
    if ranking['unavailable_count']:
        st.warning('评分所需历史日线或基准数据不足的股票放在末尾，不以0分代替缺失值。')
    if benchmark.get('status') != '正常':
        st.warning('沪深300基准数据异常：'+str(benchmark.get('error','等待数据')))
    with st.expander('三维评分与排序规则'):
        st.markdown('| 维度 | 加分条件 | 分值 |\n|---|---|---|\n'
                    '| 均线趋势 | 收盘价高于MA20得2分；MA20高于MA60得3分；MA60高于5根日线前得3分 | 0–8 |\n'
                    '| 相对强度 | 同一20交易日区间，每跑赢沪深300一个百分点得0.4分；不跑赢为0分，15个百分点及以上满分 | 0–6 |\n'
                    '| 防追高 | 股价不低于MA20时，从6分起，每偏离MA20一个百分点扣0.4分；偏离15%及以上或低于MA20为0分 | 0–6 |')
        st.caption('相对强度分和防追高分按实际指标细分，保留1位小数；总分为三个分项之和，保留1位小数。')
        st.write('按总分降序；同分依次比较均线分、相对强度分，再按距离MA20由近到远、超额收益由高到低排列。切换范围保留全局排名。')
        st.write('16分及以上：优先观察；12到不足16分：次级观察；不足12分：低优先级。' +
                 ('仅对当天PE合格涨停封板、当天ST新买入、前20日均量倍数至少2倍的股票排序。'
                  if snapshot.get('volume_filter') else '旧版候选含当日新买入及此前3日买入，等待放量筛选更新。'))
        st.caption(f"共同收益比较区间：{benchmark.get('baseline_date','—')} 至 {snapshot['as_of']}。评分是观察顺序，不是上涨概率；规则尚未通过收益有效性回测。历史买入不补发当日交易指令。")


def render_st_limit_trial(snapshot):
    strict_volume = bool(snapshot.get('volume_filter'))
    if strict_volume:
        st.caption('合格触发：当天PE合格涨停封板＋当天ST新买入＋当天成交量≥此前20个交易日均量的2倍（不含当天）。'
                   '2至不足3倍：明显放量；3至不足4倍：大幅放量；4至不足5倍：爆量；5倍及以上：极端爆量。')
    else:
        st.warning('当前快照尚未应用新增放量筛选，请运行每日更新任务；以下是旧规则结果。')
    render_trend_selection(snapshot)
    if snapshot['mode'] == 'historical-trial':
        st.info(f"历史试跑 · 信号计算日 {snapshot['as_of']} · 涨停封板选股日 {snapshot['pool_date']}。本页显示指定日期结果，不代表最新行情。")
    else:
        st.info(f"每日监控 · 信号计算日 {snapshot['as_of']} · 涨停封板选股日 {snapshot['pool_date']} · 只提醒买入信号。")
    st.caption(f"北京时间更新于 {snapshot.get('generated_at_cn', '—')}；与其他模块共用工作日18:17启动的云端更新任务。")
    st.caption('往前3个交易日：' + '、'.join(snapshot['lookback_dates']) + '（不包含信号计算日当天）。')
    st.caption(snapshot['coverage_note'])
    if snapshot.get('pe_filter'):
        summary = next((s for s in snapshot.get('pool_sources', []) if s['requested_date']==snapshot['pool_date']), {})
        st.caption(f"PE-TTM筛选：{snapshot['pe_filter']['min']:g} ≤ PE-TTM ≤ {snapshot['pe_filter']['max']:g}（含端点，按涨停入池日）。"
                   f"当天主板涨停 {snapshot.get('raw_current_pool_count', '—')} 只 → 合格 {snapshot['current_pool_count']} 只；"
                   f"超范围 {summary.get('pe_excluded_count', '—')} 只，PE缺失或日期价格不匹配 {summary.get('pe_missing_count', '—')} 只。")
    rows = snapshot['records']
    fresh = [r for r in rows if r.get('health') == '正常']
    cols = st.columns(6)
    for col, label, value in zip(cols,
            ['当日名单', '延续跟踪', '正常计算', '数据异常', '合格买入触发' if strict_volume else '当日新买入', '此前3日买入股票'],
            [snapshot['current_pool_count'], len(rows)-snapshot['current_pool_count'], len(fresh),
             len(rows)-len(fresh), len(snapshot['triggers']), len({r['ticker'] for r in snapshot['recent_buys']})]):
        col.metric(label, value)
    labels = {'ticker':'代码', 'company_name':'名称', 'tracking_state':'跟踪状态',
        'volume_today':'当天成交量（股）', 'volume_mean20_prior':'此前20日均量（股）',
        'volume_multiple20':'前20日均量倍数', 'volume_label':'放量级别', 'volume_status':'成交量数据状态',
        'pool_date':'最近涨停封板日', 'remaining_sessions':'剩余跟踪交易日', 'expiry_date':'跟踪到期日',
        'pe_ttm':'入池日PE-TTM', 'pe_date':'PE日期',
        'exit_date':'退出名单日', 'data_date':'行情日期', 'close':'复权收盘价', 'supertrend':'Supertrend线',
        'signal':'触发信号', 'execution_date':'计划执行日', 'state':'当前信号',
        'last_event':'最近买入信号', 'last_event_date':'最近买入触发日', 'recent_buy':'往前3交易日是否买入',
        'buy_date':'历史买入触发日', 'sessions_ago':'距今交易日数',
        'original_execution_date':'原计划执行日', 'sold_since':'买入后是否触发卖出',
        'limit_close':'涨停封板日收盘价（不复权）', 'consecutive_limits':'连板数',
        'health':'数据状态', 'error':'原因'}

    def show(records, fields):
        st.dataframe(pd.DataFrame(records).reindex(columns=fields).rename(columns=labels),
                     width='stretch', hide_index=True)

    st.subheader('当日买入触发记录')
    for tracking in ['当日名单', '延续跟踪']:
        triggers = [r for r in snapshot['triggers']
                    if r.get('signal')=='买入' and r.get('tracking_state')==tracking]
        st.markdown(f'#### {tracking}（{len(triggers)}只）')
        show(triggers, ['ticker','company_name','tracking_state','pool_date','pe_ttm','pe_date',
                        'remaining_sessions','expiry_date','signal','data_date',
                        'close','supertrend','volume_today','volume_mean20_prior',
                        'volume_multiple20','volume_label','execution_date'])
        if not triggers:
            st.info(f'{tracking}中暂无当日新买入触发。')
    st.caption(('本表仅提醒当天涨停封板且ST新买入、成交量达到2倍门槛的股票；延续跟踪只供参考，不进入合格触发。'
                if strict_volume else '旧规则：当日买入不要求当天涨停，延续跟踪股票也可触发。') +
               'ST线不是成交价，计划执行日为信号后的交易日。')
    st.subheader('当日名单：往前3个交易日买入信号')
    show(snapshot['recent_buys'], ['ticker','company_name','pool_date','pe_ttm','pe_date','buy_date','sessions_ago',
                                 'original_execution_date','state'])
    st.caption('历史信号仅供参考，不进入新版合格触发及趋势优选，不补发当日买入指令；仅针对当日名单。')
    for state in ['持有', '观望']:
        records = [r for r in fresh if r['state']==state]
        st.subheader(f'股票池当前信号：{state}（{len(records)}只）')
        show(records, ['ticker','company_name','tracking_state','pe_ttm','pe_date','remaining_sessions','data_date',
                       'close','supertrend','last_event_date','last_event'])
    st.subheader('每日涨停封板股票池与延续跟踪')
    show(sorted(rows, key=lambda r:r['tracking_state']!='当日名单'),
         ['ticker','company_name','tracking_state','pool_date','pe_ttm','pe_date','exit_date','remaining_sessions',
          'expiry_date','limit_close','consecutive_limits','recent_buy',
          'volume_multiple20','volume_label','volume_status','health','error'])
    st.caption('退出每日名单后继续跟踪5个交易日，剩余天数包含本次计算日；延续跟踪不进入新版合格触发。持有/观望是策略方向，不是实际账户仓位。')
    if snapshot['failure_count']:
        st.warning('异常股票不列入正常信号；原因见股票池表，不能据此判定没有买入信号。')
    with st.expander('历史买入触发记录'):
        history = load_json(DATA_DIR / 'st-limit' / 'history.json')
        records = [r for r in history.get('records', []) if r.get('signal')=='买入'] if history.get('schema_version')==2 else []
        if snapshot.get('selection_rule'):
            records = [r for r in records if r.get('selection_rule')==snapshot['selection_rule']]
            st.caption('仅显示当前筛选规则下产生的买入记录；旧规则记录保留在原始历史文件中。')
        show(records, ['ticker','company_name','signal','data_date','pe_ttm','pe_date','execution_date'])
    st.download_button('下载本次完整结果（JSON）',
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        file_name=f"st-板_{snapshot['as_of']}.json", mime='application/json')


def render_st_limit_preview():
    st.title('st-板 股票监控')
    st.caption('日线 ATR(10) × 3 · 收盘确认 · 仅监控买入 · 下一交易日开盘计划执行')
    if st.button('刷新数据', help='重新读取云端任务已生成的结果，不在网页内拉取行情。'):
        st.rerun()
    with st.expander('监控规则'):
        st.write('选股日与信号计算日相同：使用最近一个已收盘交易日收盘仍封住涨停的沪深主板股票。排除科创板、创业板、北交所及跌停封板，盘中涨停后收盘开板也不纳入。')
        st.write('涨停入池日须满足 10 ≤ PE-TTM ≤ 100（含端点，仅保留该范围内正PE）；PE缺失、无效或日期价格不匹配不入池。延续跟踪沿用最近合格入池日的PE条件，之后PE变化不自动重置计时。')
        st.write('当日新买入与往前3个交易日的历史买入分开展示，不补发历史买入指令。延续跟踪期间也只提醒买入，不提示卖出。')
        st.write('退出名单首个交易日算第1天，跟踪至第5天，第6天移除。重新入池重置计时；周末和休市日不计数。')
        st.caption('与其他模块共用工作日北京时间18:17启动的GitHub Actions任务；结果供下一交易日开盘前查看。东方财富涨停池不覆盖ST股票及未中断连续一字涨停的新股。')
    for name in ['latest.json', 'trial.json']:
        snapshot = load_json(DATA_DIR / 'st-limit' / name)
        if (snapshot.get('module') == 'st-limit' and snapshot.get('schema_version') == 2
                and snapshot.get('only_buy') is True and snapshot.get('pool_date') == snapshot.get('as_of')
                and snapshot.get('mode') in ('daily', 'historical-trial')):
            render_st_limit_trial(snapshot)
            return
    st.info('等待首次 st-板 更新。旧版选股日与计算日不同的试跑结果不再展示，请运行 GitHub Actions 中的 Supertrend Monitor。')


st.set_page_config(page_title='股票监控',page_icon='📈',layout='wide')
module = st.sidebar.radio('监控模块', ['Supertrend', 'SMC', 'SMC-选', 'Supertrend-选', '短线风险', 'st-板'])
if module == 'st-板':
    render_st_limit_preview()
    st.stop()
if module == '短线风险':
    if st.button('刷新数据'):
        st.rerun()
    render_short_risk()
    st.stop()
if module in ('SMC', 'SMC-选'):
    if st.button('刷新数据'):
        st.rerun()
    render_smc('smc' if module == 'SMC' else 'smc-selected', module)
    st.stop()
supertrend_module = 'super-trend-selected' if module == 'Supertrend-选' else 'super-trend'
supertrend_folder = DATA_DIR / supertrend_module if module == 'Supertrend-选' else DATA_DIR
st.title(f'{module} 股票监控')
st.caption('日线 ATR(10) × 3 · 收盘确认信号 · 下一交易日开盘执行')
if st.button('刷新数据',help='重新读取已生成的监控结果；行情由GitHub Actions更新。'):
    st.rerun()
latest=load_json(supertrend_folder/'latest.json')
if latest.get('module')!=supertrend_module or latest.get('schema_version')!=1 or latest.get('data_interval')!='1d':
    st.info(f'等待首次{module}数据更新。请运行GitHub Actions中的Supertrend Monitor。')
    st.stop()
records=latest.get('records',[])
fresh=[r for r in records if r.get('health')=='正常']
holds=[r for r in fresh if r.get('state')=='持有']
waits=[r for r in fresh if r.get('state')=='观望']
problems=[r for r in records if r.get('health')!='正常']
cols=st.columns(6)
for col,(label,value) in zip(cols,[('股票池',latest.get('stock_pool_count',0)),('正常更新',len(fresh)),('当日触发',len(latest.get('triggers',[]))),('持有',len(holds)),('观望',len(waits)),('异常/过期',len(problems))]):
    col.metric(label,value)
dates='；'.join(f"{'A股' if k=='A' else '港股'}：{v}" for k,v in latest.get('market_dates',{}).items())
st.caption(f"最新完整交易日：{dates}。更新于北京时间 {latest.get('run_time_cn','')}。价格单位：A股人民币，港股港元。")
if problems:
    st.warning(f'{len(problems)}只股票更新失败或行情过期，已从持有/观望表和当日触发中排除。')
st.subheader('当日触发记录')
triggers=latest.get('triggers',[])
if module == 'Supertrend-选':
    triggers = sorted(triggers, key=lambda row: {'买入': 0, '卖出': 1}.get(row.get('signal', row.get('event', '')), 2))
if triggers:
    st.dataframe(table(triggers,True),width='stretch',hide_index=True)
else:
    st.info('最新完整交易日没有买入或卖出触发。')
st.caption('买入/卖出仅记录趋势翻转的当天；翻多当天同时归入持有，翻空当天归入观望。这里的状态代表策略方向，不是账户真实持仓。')
st.subheader(f'股票池当前信号 · 持有（{len(holds)}只）')
if holds:
    st.dataframe(table(holds),width='stretch',hide_index=True)
else:
    st.info('暂无持有信号。')
st.subheader(f'股票池当前信号 · 观望（{len(waits)}只）')
if waits:
    st.dataframe(table(waits),width='stretch',hide_index=True)
else:
    st.info('暂无观望信号。')
with st.expander('历史买卖触发记录'):
    history=load_json(supertrend_folder/'history.json')
    rows=history.get('records',[]) if history.get('module')==supertrend_module else []
    if rows:
        st.dataframe(table(rows,True),width='stretch',hide_index=True)
    else:
        st.info('暂无历史触发记录。')
with st.expander('数据状态与计算口径'):
    if problems:
        st.dataframe(pd.DataFrame([{'代码':r['ticker'],'名称':r.get('company_name'),'状态':r.get('health'),'行情日期':r.get('data_date',''),'原因':r.get('error','行情未更新，可能停牌或源数据延迟')} for r in problems]),width='stretch',hide_index=True)
    special=[{'代码':r['ticker'],'名称':r.get('company_name'),'复权口径':r.get('adjustment_note'),'数据源':r.get('data_source'),'有效日线数':r.get('daily_bar_count')} for r in fresh]
    if special:
        st.dataframe(pd.DataFrame(special),width='stretch',hide_index=True)
    st.write('从2016年或最早可用数据计算，使用SMA初始化的Wilder ATR(10)。只用已收盘日线，不以当天未收盘价格触发。新股至少需要10根完整日线；停牌/过期股票不参与当日信号。')
    st.write('信号监控不连接券商、不自动下单。买入/卖出按下一交易日开盘执行的规则解释。后复权备用序列会按最新原始报价做等比例归一化，方向不变。')

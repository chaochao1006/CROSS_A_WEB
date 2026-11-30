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


def render_st_limit_trial(snapshot):
    st.info(f"历史试跑 · 信号计算日 {snapshot['as_of']} · 涨停封板选股日 {snapshot['pool_date']}。本页不是实时监控，尚未接入每日定时更新。")
    st.caption('往前3个交易日：' + '、'.join(snapshot['lookback_dates']) + '（不包含信号计算日当天）。')
    st.caption(snapshot['coverage_note'])
    rows = snapshot['records']
    fresh = [r for r in rows if r.get('health') == '正常']
    cols = st.columns(6)
    for col, label, value in zip(cols,
            ['当日名单', '延续跟踪', '正常计算', '数据异常', '当日买入', '当日卖出'],
            [snapshot['current_pool_count'], len(rows)-snapshot['current_pool_count'], len(fresh),
             len(rows)-len(fresh), sum(r['signal']=='买入' for r in fresh), sum(r['signal']=='卖出' for r in fresh)]):
        col.metric(label, value)
    labels = {'ticker':'代码', 'company_name':'名称', 'tracking_state':'跟踪状态',
        'pool_date':'涨停封板选股日', 'remaining_sessions':'剩余跟踪交易日', 'expiry_date':'跟踪到期日',
        'exit_date':'退出名单日', 'data_date':'行情日期', 'close':'复权收盘价', 'supertrend':'Supertrend线',
        'signal':'触发信号', 'execution_date':'计划执行日', 'state':'当前信号',
        'last_event':'最近触发', 'last_event_date':'最近触发日', 'recent_buy':'往前3交易日是否买入',
        'buy_date':'历史买入触发日', 'sessions_ago':'距今交易日数',
        'original_execution_date':'原计划执行日', 'sold_since':'买入后是否触发卖出',
        'limit_close':'涨停封板日收盘价（不复权）', 'consecutive_limits':'连板数',
        'health':'数据状态', 'error':'原因'}

    def show(records, fields):
        st.dataframe(pd.DataFrame(records).reindex(columns=fields).rename(columns=labels),
                     width='stretch', hide_index=True)

    st.subheader('当日触发记录')
    show(snapshot['triggers'], ['ticker','company_name','tracking_state','signal','data_date',
                               'close','supertrend','execution_date'])
    if not snapshot['triggers']:
        st.info('正常计算的股票在本次信号计算日没有新买入或卖出触发。')
    st.caption('ST线是趋势参考线，不是成交价；表中计划执行日为信号后的交易日。')
    st.subheader('当日名单：往前3个交易日买入信号')
    show(snapshot['recent_buys'], ['ticker','company_name','pool_date','buy_date','sessions_ago',
                                 'original_execution_date','state','sold_since'])
    st.caption('历史信号不补发当日买入指令；仅针对当日名单，不含纯延续跟踪股票。')
    for state in ['持有', '观望']:
        records = [r for r in fresh if r['state']==state]
        st.subheader(f'股票池当前信号：{state}（{len(records)}只）')
        show(records, ['ticker','company_name','tracking_state','remaining_sessions','data_date',
                       'close','supertrend','last_event_date','last_event'])
    st.subheader('每日涨停封板股票池与延续跟踪')
    show(sorted(rows, key=lambda r:r['tracking_state']!='当日名单'),
         ['ticker','company_name','tracking_state','pool_date','exit_date','remaining_sessions',
          'expiry_date','limit_close','consecutive_limits','recent_buy','health','error'])
    st.caption('退出每日名单后继续跟踪5个交易日，剩余天数包含本次计算日；到期不自动产生卖出信号。持有/观望是策略方向，不是实际账户仓位。')
    if snapshot['failure_count']:
        st.warning('异常股票不列入正常信号；原因见股票池表，不能据此判定没有买入信号。')
    st.download_button('下载本次完整试跑结果（JSON）',
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        file_name=f"st-板_{snapshot['as_of']}.json", mime='application/json')


def render_st_limit_preview():
    st.title('st-板 股票监控')
    st.caption('日线 ATR(10) × 3 · 收盘确认信号 · 下一交易日开盘执行')
    trial = load_json(DATA_DIR / 'st-limit' / 'trial.json')
    if trial.get('module') == 'st-limit' and trial.get('mode') == 'historical-trial' and trial.get('schema_version') == 1:
        render_st_limit_trial(trial)
        return
    st.info('页面预览：动态涨停封板股票池、行情计算和每日自动更新尚未接入。以下表格仅展示字段，不代表没有触发信号。')
    with st.container(border=True):
        st.markdown('**股票池：上一交易日收盘涨停封板的沪深主板股票**')
        st.write('排除科创板、创业板、北交所；盘中触及涨停、收盘已开板的股票不纳入。跌停封板不纳入。涨停封板按各股票实际涨停价判断，不统一假设涨幅为10%。')
        st.caption('T 为本次已收盘的信号计算日；选股日为 T 的上一交易日。每日重新生成涨停封板名单，退出名单的股票继续跟踪5个交易日，周末和休市日不计数。')

    columns = st.columns(4)
    for column, label, value in zip(columns,
                                    ['涨停封板选股日（T−1）', '信号计算日（T）', '入池股票数', '当日买入 / 卖出'],
                                    ['待接入', '待接入', '—', '— / —']):
        column.metric(label, value)

    st.subheader('当日触发记录')
    st.caption('正式接入后按买入在前、卖出在后排列。ST线是趋势参考线，不是委托成交价；计划执行价为下一交易日开盘价。')
    st.dataframe(pd.DataFrame(columns=['代码', '名称', '触发信号', '涨停封板选股日', '行情日期',
                                       '复权收盘价', 'Supertrend线', '计划执行日']),
                 width='stretch', hide_index=True)

    st.subheader('当日名单：往前3个交易日买入信号')
    st.caption('仅检查当日涨停封板名单中的股票：以信号计算日 T 为基准，回看 T−1、T−2、T−3 三个交易日，不含 T 当天，周末与休市日跳过。这里只展示历史买入信号，不补发当日买入指令。')
    st.dataframe(pd.DataFrame(columns=['代码', '名称', '涨停封板选股日', '历史买入触发日',
                                       '距今交易日数', '原计划执行日', '当前信号', '买入后是否触发卖出']),
                 width='stretch', hide_index=True)
    st.caption('接入后，上表列出窗口内出现过买入信号的股票；完整股票池同时标记“有 / 无 / 数据不足”。历史买入后已触发卖出的情况将明确标记，不能视为当前仍可买入。')

    state_columns = ['代码', '名称', '跟踪状态', '剩余跟踪交易日', '涨停封板选股日', '行情日期', '复权收盘价',
                     'Supertrend线', '最近触发日', '最近触发']
    for title in ['股票池当前信号：持有', '股票池当前信号：观望']:
        st.subheader(title)
        st.dataframe(pd.DataFrame(columns=state_columns), width='stretch', hide_index=True)
    st.caption('持有 / 观望表示 Supertrend 当前方向，不代表账户实际仓位。入池时已经处于多头方向的股票不补发买入信号；买卖触发只在趋势翻转当日产生。')

    st.subheader('每日涨停封板股票池与延续跟踪')
    st.dataframe(pd.DataFrame(columns=['代码', '名称', '所属市场', '跟踪状态', '退出名单日',
                                       '剩余跟踪交易日', '跟踪到期日', '涨停封板选股日',
                                       '往前3交易日是否买入', '最近历史买入触发日',
                                       '涨停封板日收盘价（不复权）', '涨停价（不复权）', '连板数', '数据状态']),
                 width='stretch', hide_index=True)
    st.caption('连板数仅作为展示字段；暂无数据时保持空白。ST股暂不额外剔除。行情异常的股票将单独提示，不混入正常信号。')
    st.caption('往前3交易日买入检查仅适用于“当日名单”；仅处于延续跟踪期的股票该项显示“—”，继续正常监控当日买卖信号。')
    with st.expander('历史触发记录'):
        st.info('待接入后记录真实触发；当前没有生成历史数据。')
    with st.expander('规则与待补充内容'):
        st.write('买入：Supertrend 由空头翻为多头，收盘确认后，计划下一交易日开盘买入。')
        st.write('卖出：Supertrend 由多头翻为空头，收盘确认后，计划下一交易日开盘卖出。')
        st.write('历史买入检查：针对当日涨停封板名单，检查信号计算日之前三个交易日（T−1 / T−2 / T−3）是否发生过空头翻多头；当前处于持有方向不能代替历史买入事件。该检查只增加展示，不改变买卖规则，也不把过去信号记为今天触发。')
        st.write('延续跟踪：股票首次不在每日涨停封板名单中的交易日记为第1天，第1至第5个交易日仍正常计算买卖信号，第6个交易日移出监控。周末及交易所休市日不计数。')
        st.write('若期间重新进入每日涨停封板名单，恢复为“当日名单”，清除本轮离池计时；下次退出时重新计算5个交易日。同一股票不重复展示。')
        st.write('“剩余跟踪交易日”包含当前交易日；当日名单中的股票显示“—”。跟踪到期只代表停止监控，不自动产生卖出信号，也不代表实际账户平仓。')
        st.write('当前仅完成页面布局；涨停封板数据源、交易日历、每日计算、历史存储及云端定时任务将在接入阶段完成。')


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

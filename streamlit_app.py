"""Daily Supertrend and SMC dashboard."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from history_retention import trim_history
from monitor_overview import overview_rows

ROOT=Path(__file__).resolve().parent
DATA_DIR=Path(os.environ.get('SUPER_TREND_DATA_DIR',ROOT/'data'))


def load_json(path):
    try:
        payload = json.loads(Path(path).read_text(encoding='utf-8'))
        return trim_history(payload) if Path(path).name == 'history.json' else payload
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
    rows = ranking['records']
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


def render_st_limit_trial(snapshot):
    if snapshot['mode'] == 'historical-trial':
        st.info(f"历史试跑 · 行情日期 {snapshot['as_of']}，不代表最新行情。")
    else:
        st.caption(f"行情日期：{snapshot['as_of']} · 更新于：{snapshot.get('generated_at_cn', '—')}")
    if not snapshot.get('volume_filter'):
        st.warning('当前仍是旧规则快照，请运行每日更新以应用放量筛选。')
    render_trend_selection(snapshot)
    labels = {'ticker':'代码','company_name':'名称','signal':'触发信号',
              'data_date':'行情日期','close':'复权收盘价','supertrend':'Supertrend线',
              'pe_ttm':'PE-TTM','volume_today':'当天成交量（股）',
              'volume_mean20_prior':'此前20日均量（股）',
              'volume_multiple20':'前20日均量倍数','volume_label':'放量级别',
              'execution_date':'计划执行日'}

    def show(records, fields):
        st.dataframe(pd.DataFrame(records).reindex(columns=fields).rename(columns=labels),
                     width='stretch', hide_index=True,
                     column_config={'前20日均量倍数':st.column_config.NumberColumn(format='%.2f')})

    st.subheader('当日买入触发记录')
    triggers = [r for r in snapshot['triggers'] if r.get('signal') == '买入']
    show(triggers, ['ticker','company_name','signal','data_date','pe_ttm','close','supertrend',
                    'volume_today','volume_mean20_prior','volume_multiple20','volume_label','execution_date'])
    if not triggers:
        st.info('当日暂无符合条件的买入触发。')
    if snapshot.get('failure_count'):
        st.warning(f"{snapshot['failure_count']}只股票行情异常，未参与本次筛选。")

    st.subheader('历史买入触发记录')
    history = load_json(DATA_DIR / 'st-limit' / 'history.json')
    records = [r for r in history.get('records', []) if r.get('signal')=='买入'] if history.get('schema_version')==2 else []
    if snapshot.get('selection_rule'):
        allowed_rules = {snapshot['selection_rule']}
        minimum = snapshot.get('volume_filter', {}).get('min_multiple', 0)
        if minimum >= 2.5:
            allowed_rules.add('entry-pe-ttm-10-to100-same-day-limit-st-buy-volume20-ge2-v1')
        records = [r for r in records if r.get('selection_rule') in allowed_rules
                   and (r.get('volume_multiple20') or 0) >= minimum]
    records = sorted(records, key=lambda r:(r.get('data_date',''),r.get('ticker','')),reverse=True)
    show(records, ['ticker','company_name','signal','data_date','pe_ttm','close',
                   'volume_multiple20','volume_label','execution_date'])


def render_st_limit_preview():
    st.title('st-板 股票监控')
    st.caption('日线 ATR(10) × 3 · 收盘确认 · 仅监控买入 · 下一交易日开盘计划执行')
    if st.button('刷新数据', help='重新读取云端任务已生成的结果，不在网页内拉取行情。'):
        st.rerun()
    for name in ['latest.json', 'trial.json']:
        snapshot = load_json(DATA_DIR / 'st-limit' / name)
        if (snapshot.get('module') == 'st-limit' and snapshot.get('schema_version') == 2
                and snapshot.get('only_buy') is True and snapshot.get('pool_date') == snapshot.get('as_of')
                and snapshot.get('mode') in ('daily', 'historical-trial')):
            render_st_limit_trial(snapshot)
            return
    st.info('等待首次 st-板 更新。旧版选股日与计算日不同的试跑结果不再展示，请运行 GitHub Actions 中的 Supertrend Monitor。')


def render_bottom_volume(module='bottom-volume', title='底部爆量', require_low=True):
    st.title(f'{title} 股票监控')
    st.caption('沪深主板 · 剔除ST · −200 ≤ PE-TTM ≤ 200 · 总市值＜800亿元 · 当日成交量 ≥ 此前20日均量的3倍')
    if st.button('刷新数据', help='读取云端已生成的收盘结果；不会在网页内重新扫描。'):
        st.rerun()
    folder = DATA_DIR / module
    snapshot = load_json(folder / 'latest.json')
    if snapshot.get('module') != module or snapshot.get('schema_version') != 1:
        st.info(f'等待首次{title}扫描。')
        return
    allowed = ('放量突破', '低位放量异动')
    rows = [r for r in snapshot.get('records', []) if r.get('category') in allowed]
    counts = {category: sum(r['category'] == category for r in rows) for category in allowed}
    st.caption(f"收盘日期：{snapshot.get('data_date')} · 更新于北京时间 {snapshot.get('run_time_cn', '')}")
    cols = st.columns(4)
    for col, (label, value) in zip(cols, [
        ('PE及市值筛选后股票池', snapshot.get('stock_pool_count', 0)), ('入选合计', len(rows)),
        ('放量突破', counts.get('放量突破', 0)), ('低位放量异动', counts.get('低位放量异动', 0))]):
        col.metric(label, value)
    st.caption(f"主板{snapshot.get('master_count', 0)}只；剔除ST {snapshot.get('excluded_st_count', 0)}只；"
               f"PE不符{snapshot.get('excluded_pe_count', 0)}只；PE缺失{snapshot.get('missing_pe_count', 0)}只；"
               f"总市值不符{snapshot.get('excluded_market_cap_count', 0)}只；市值缺失{snapshot.get('missing_market_cap_count', 0)}只。")
    if snapshot.get('failure_count') or snapshot.get('missing_pe_count') or snapshot.get('missing_market_cap_count'):
        st.warning(f"数据获取失败{snapshot.get('failure_count', 0)}只，PE缺失{snapshot.get('missing_pe_count', 0)}只；"
                   f"市值缺失{snapshot.get('missing_market_cap_count', 0)}只；这些股票未参与结果，当前结果可能不完整。")
    labels = {'rank': '优先序', 'ticker': '代码', 'company_name': '名称', 'category': '信号类型',
              'data_date': '行情日期', 'close': '收盘价', 'change_pct': '当日涨跌幅(%)',
              'pe_ttm': 'PE-TTM', 'market_cap_yi': '总市值(亿元)',
              'volume_multiple20': '此前20日均量倍数', 'volume_label': '放量等级',
              'low_position_pct': '此前250日位置(%)', 'box_amplitude_pct': '此前40日振幅(%)',
              'ma20_change10_pct': 'MA20近10日变化(%)', 'box_high': '横盘上沿', 'box_low': '横盘下沿',
              'close_position_pct': '当日收盘位置(%)'}

    def show(records):
        records = [r for r in records if r.get('category') in allowed]
        if not records:
            st.info('该日期没有符合条件的股票。')
            return
        frame = pd.DataFrame(records).reindex(columns=list(labels)).rename(columns=labels)
        numeric = frame.select_dtypes(include='number').columns.difference(['优先序'])
        frame[numeric] = frame[numeric].round(2)
        st.dataframe(frame, width='stretch', hide_index=True)

    st.subheader(f'当日{title}记录')
    show(rows)
    st.caption('仅保留放量突破和低位放量异动；优先显示放量突破，同类按放量倍数降序。'
               '优先序仅为展示排序，不代表上涨概率，也不直接产生买入指令。')
    with st.expander('历史触发记录'):
        show(load_json(folder / 'history.json').get('records', []))
    with st.expander('筛选规则与数据状态'):
        if require_low:
            st.write('低位：前一交易日收盘在此前250根日线最高/最低区间的底部35%以内。')
        st.write('横盘：此前40根日线最高价/最低价−1不超过25%。'
                 'MA20走平：前一交易日MA20相对10个交易日前变化在±3.5%内。计算基线不包含信号当天。')
        st.write('当天收盘涨幅须严格超过5%。当天成交量/此前20根日线均量≥3；3至不足4倍为大幅放量，4至不足5倍为爆量，5倍及以上为极端爆量。')
        st.write('放量突破：收盘超过此前40日上沿，且收在当日振幅上方30%区域；一字K线收盘位置按100%处理。'
                 '收盘跌破横盘下沿的股票排除；其余未满足突破条件的归为低位放量异动。')
        st.write(snapshot.get('coverage_note', ''))
        st.write(snapshot.get('price_note', ''))
        source = snapshot.get('master_source', {})
        if source:
            st.caption('股票池名单来源：'+source.get('source', ''))
            if source.get('fallback'):
                st.caption('交易所名单接口不可用，已改用同日全市场估值名单；PE、市值及策略条件保持一致。')
        st.caption('每天与其他模块共用北京时间19:00的自动任务。历史记录按现有最近三个整年起点规则滚动保留；首次运行不追溯历史信号。')
        if snapshot.get('exclusion_counts'):
            st.dataframe(pd.DataFrame([{'未入选原因': key, '数量': value}
                                       for key, value in snapshot['exclusion_counts'].items()]),
                         hide_index=True, width='stretch')
        if snapshot.get('failures'):
            st.dataframe(pd.DataFrame(snapshot['failures']), hide_index=True, width='stretch')


def render_overview():
    st.title('A股监控总览')
    if st.button('刷新数据'):
        st.rerun()
    status = load_json(DATA_DIR/'last_run_status.json')
    rows = overview_rows(DATA_DIR, status)
    cols = st.columns(4)
    for col, (label, value) in zip(cols, [
        ('监控模块', len(rows)), ('本次运行成功', sum(r['本次运行']=='运行成功' for r in rows)),
        ('本次运行失败', sum(r['本次运行']=='运行失败' for r in rows)),
        ('数据异常或未更新', sum(r['数据状态']!='数据正常' for r in rows))]):
        col.metric(label, value)
    if status:
        st.caption(f"最近状态记录：{status.get('updated_at_cn', '—')} · 应更新交易日：{status.get('expected_date') or '暂无法确认'}")
    else:
        st.info('尚无云端任务状态记录。下表展示已保存数据的健康情况；下一次自动或手动任务会记录实际运行结果。')
    if status.get('calendar_error'):
        st.warning('交易日历暂不可用，无法确认数据是否为最新交易日。')
    if any(r['本次运行']=='运行失败' for r in rows):
        st.error('部分模块运行失败，旧数据仍可能保留，请查看对应模块及云端日志。')
    st.subheader('各模块运行状态')
    st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)
    if status.get('run_url', '').startswith('https://github.com/'):
        st.link_button('查看本次云端运行日志', status['run_url'])
    st.caption('运行结果与数据状态分别显示；本次未运行不等于失败。零触发是正常结果。每日自动任务计划于北京时间19:00启动。')


st.set_page_config(page_title='股票监控',page_icon='📈',layout='wide')
module = st.sidebar.radio('监控模块', ['总览', 'Supertrend', 'SMC', 'SMC-选', 'Supertrend-选', '短线风险', 'st-板', '底部爆量', '多头订单块'])
if module == '总览':
    render_overview()
    st.stop()
if module == '多头订单块':
    st.title('多头订单块')
    data = load_json(DATA_DIR/'bullish-ob'/'latest.json')
    if not data:
        st.info('等待首次多头订单块扫描')
        st.stop()
    st.caption(f"行情日期 {data['latest_date']} · 更新 {data['success_count']}/{data['pool_size']} 只")
    if data.get('failures'):
        st.warning('待更新股票 ' + '、'.join(r['ticker'] for r in data['failures']))
    columns = dict(ticker='代码', company_name='名称', data_date='触发日期', signal='信号', kind='订单块类型',
                   state='状态', ob_range='订单块区间', close='收盘价', reference='参考低点', entry='首次回踩',
                   days='跟踪天数', sweep_date='扫荡日期', confirm_date='反弹确认', structure='结构转强',
                   target='反弹目标', exit_date='退出日期', reason='退出原因', as_of='行情日期')
    for title, key in [('当日触发记录','triggers'),('扫荡状态','records'),('历史记录（近6个月）','history')]:
        st.subheader(title)
        if not data[key]:
            st.info('暂无记录')
            continue
        frame = pd.DataFrame(data[key])
        if 'stale' in frame:
            frame.loc[frame.stale == True,'state'] = '待更新'
        st.dataframe(frame[[k for k in columns if k in frame]].rename(columns=columns), hide_index=True)
    st.stop()
if module == '底部爆量':
    render_bottom_volume()
    st.stop()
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

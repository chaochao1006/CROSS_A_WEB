"""Persist workflow outcomes separately from snapshot data health."""
import json
import os
from pathlib import Path
import pandas as pd
from run_monitor import DATA_DIR, save_json

MODULES = [
    ('Supertrend', 'super-trend', 'latest.json', 'main'),
    ('SMC', 'smc', 'smc/latest.json', 'main'),
    ('SMC-选', 'smc-selected', 'smc-selected/latest.json', 'selected'),
    ('Supertrend-选', 'super-trend-selected', 'super-trend-selected/latest.json', 'selected'),
    ('短线风险', 'short-risk', 'short-risk/latest.json', 'risk'),
    ('st-板', 'st-limit', 'st-limit/latest.json', 'board'),
    ('底部爆量', 'bottom-volume', 'bottom-volume/latest.json', 'bottom'),
    ('横盘爆量', 'sideways-volume', 'sideways-volume/latest.json', 'sideways'),
]


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def overview_rows(folder, status=None):
    status = status or {}
    outcomes = status.get('outcomes', {})
    expected = status.get('expected_date')
    rows = []
    labels = {'success': '运行成功', 'failure': '运行失败', 'skipped': '本次未运行',
              'cancelled': '已取消', 'not_recorded': '未记录'}
    for title, module, file, step in MODULES:
        snapshot = read_json(Path(folder)/file)
        valid = snapshot.get('module') == module and snapshot.get('schema_version') in (1, 2)
        records = snapshot.get('records', []) if valid else []
        day = (snapshot.get('data_date') or snapshot.get('as_of') or
               snapshot.get('market_dates', {}).get('A') or '') if valid else ''
        total = snapshot.get('stock_pool_count', len(records)) if valid else 0
        failed = snapshot.get('failure_count', sum(r.get('health') not in (None, '正常') for r in records)) if valid else 0
        stale = snapshot.get('stale_count', 0) if valid else 0
        missing = snapshot.get('missing_pe_count', 0)+snapshot.get('missing_market_cap_count', 0) if valid else 0
        health = '数据正常'
        if not valid:
            health = '暂无有效数据'
        elif not day:
            health = '行情日期缺失'
        elif expected and day < expected:
            health = '行情未更新'
        elif failed or stale or missing:
            health = '数据有异常'
        outcome = outcomes.get(step, 'not_recorded')
        note = []
        if outcome == 'failure':
            note.append('本次任务失败；下列数据可能来自此前运行，请查看云端日志')
        if failed or stale or missing:
            note.append(f'失败{failed}、过期{stale}、估值缺失{missing}')
        errors = snapshot.get('failures', []) or [r for r in records if r.get('error')]
        if errors:
            note.append(str(errors[0].get('error', ''))[:180])
        triggers = snapshot.get('triggers', snapshot.get('records', []) if module in ('bottom-volume', 'sideways-volume') else [])
        rows.append({'模块': title, '本次运行': labels.get(outcome, '未记录'), '数据状态': health,
                     '行情日期': day or '—', '更新时间（北京）': snapshot.get('run_time_cn', snapshot.get('generated_at_cn', '—')) if valid else '—',
                     '股票池': total, '正常更新': snapshot.get('success_count', snapshot.get('evaluated_count', max(0, total-failed-stale))) if valid else 0,
                     '异常/过期': failed+stale+missing, '触发数量': len(triggers) if valid else 0,
                     '说明': '；'.join(note) or '—'})
    return rows


def write_status(folder=DATA_DIR):
    outcomes = json.loads(os.environ.get('MONITOR_OUTCOMES', '{}'))
    expected, calendar_error = None, None
    try:
        from super_trend_core import session_context
        expected = session_context('A')[0]
    except Exception as exc:
        calendar_error = str(exc)
    url = os.environ.get('MONITOR_RUN_URL', '')
    status = {'schema_version': 1, 'updated_at_cn': pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),
              'expected_date': expected, 'calendar_error': calendar_error,
              'run_url': url, 'outcomes': outcomes, 'scope': os.environ.get('MONITOR_SCOPE', 'all')}
    status['modules'] = overview_rows(folder, status)
    save_json(Path(folder)/'last_run_status.json', status)
    print('已记录各模块运行状态：'+str(outcomes), flush=True)


if __name__ == '__main__':
    write_status()

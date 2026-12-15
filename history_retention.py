"""Calendar-year retention for event history; price calculation is unaffected."""
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import json

HISTORY_FILES = ['history.json','smc/history.json','short-risk/history.json',
                 'super-trend-selected/history.json','smc-selected/history.json','st-limit/history.json',
                 'bottom-volume/history.json','sideways-volume/history.json']


def history_cutoff(now=None):
    now = now if now is not None else datetime.now(ZoneInfo('Asia/Shanghai'))
    if isinstance(now, datetime) and now.tzinfo is not None:
        now = now.astimezone(ZoneInfo('Asia/Shanghai'))
    return date(now.year-3,1,1).isoformat()


def keep_history(rows, now=None):
    cutoff = history_cutoff(now)
    def keep(row):
        value = str(row.get('data_date') or row.get('date') or '')[:10]
        try:
            return date.fromisoformat(value).isoformat() >= cutoff
        except ValueError:
            return False
    return [row for row in rows if keep(row)]


def trim_history(payload, now=None):
    result = dict(payload)
    result['records'] = keep_history(payload.get('records',[]), now)
    result['history_retention'] = {'calendar_years_back':3,'start_date':history_cutoff(now)}
    return result


def prune_saved_histories(data_dir, now=None):
    removed = {}
    for name in HISTORY_FILES:
        path = Path(data_dir)/name
        if not path.exists():
            continue
        original = json.loads(path.read_text(encoding='utf-8-sig'))
        updated = trim_history(original, now)
        removed[name] = len(original.get('records',[]))-len(updated['records'])
        if updated != original:
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(updated,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            temp.replace(path)
    return removed


if __name__ == '__main__':
    import os
    folder = Path(os.environ.get('SUPER_TREND_DATA_DIR',Path(__file__).resolve().parent/'data'))
    print(f'历史触发保留{history_cutoff()}起：{prune_saved_histories(folder)}')

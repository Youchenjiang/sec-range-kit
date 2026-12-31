#!/usr/bin/env python3
"""Print our rank history as JSON lines, for a "rank" source of koh_night.py.

  python3 -I ranks.py SNAPSHOT_DIR GAME [MAX_AGE_HOURS]

SNAPSHOT_DIR holds rank_*.json files that your own scoreboard scraper saves, oldest name first:
  {"captured_at": "2030-01-01T12:00:00", "GAME": {"ok": true, "ours": {"rank": 12}, "error": null}}

Exits with an error when the newest snapshot is old or failed, so the watch reports "blind" instead of
staying quiet when a login expires during the night.
"""
import datetime as dt
import glob
import json
import os
import sys


def rows(folder, game, now=None, max_age=1.5):
    now, out, last = now or dt.datetime.now(), [], None
    for p in sorted(glob.glob(os.path.join(folder, 'rank_*.json'))):  # NOSONAR  the operator names the folder
        with open(p, encoding='utf-8') as f:  # NOSONAR  # skipcq: PTC-W6004
            s = json.load(f)
        at = dt.datetime.fromisoformat(s['captured_at']).replace(tzinfo=None)
        if at > now:
            break
        g = s.get(game) or {}
        last = (at, bool(g.get('ok')), g.get('error'))
        rank = (g.get('ours') or {}).get('rank')
        if g.get('ok') and rank:
            out.append({'round': at.strftime('%d %H:%M'), 'rank': rank})
    if not last or now - last[0] > dt.timedelta(hours=max_age):
        raise RuntimeError('no recent snapshot')
    if not last[1]:
        raise RuntimeError(f'snapshot failed: {str(last[2])[:60]}')
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    for r in rows(a[0], a[1], max_age=float(a[2]) if len(a) > 2 else 1.5):
        print(json.dumps(r))

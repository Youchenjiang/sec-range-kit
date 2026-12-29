#!/usr/bin/env python3
"""Replay an earlier contest through koh_night.tick: when would this config have rung?

  python3 -I replay.py CONFIG FEED [SNAPSHOT_DIR GAME]

FEED is a text export of the announcements, one per line: "YYYY-MM-DD HH:MM text". Each "file" source with
"watch": "match" reads it as it looked at that moment. SNAPSHOT_DIR and GAME (see ranks.py) also replay the
"rank" sources. Use it to try `match`, `wake_match` and `skip` on real wording before the night.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_feed(path):
    feed = []
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d) ', line)
            if m:
                feed.append((dt.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M'), line.strip()))
    return sorted(feed, key=lambda item: item[0])


def main(argv):
    if len(argv) not in (2, 4):
        sys.exit(__doc__)
    K, R = load('koh_night'), load('ranks')
    with open(argv[0], encoding='utf-8-sig') as f:
        cfg = json.load(f)
    feed, snaps = read_feed(argv[1]), argv[2:]
    if not feed:
        sys.exit('no "YYYY-MM-DD HH:MM text" lines in ' + argv[1])
    cfg['sources'] = [s for s in cfg['sources']
                      if (s['kind'] == 'file' and s.get('watch') == 'match') or (snaps and s.get('type') == 'rank')]
    # start one step early so that the first look, which never rings, sees an empty feed
    now, end = feed[0][0] - dt.timedelta(minutes=2), feed[-1][0] + dt.timedelta(hours=1)

    def fetcher(src):
        if src.get('type') == 'rank':
            return '\n'.join(json.dumps(r) for r in R.rows(snaps[0], snaps[1], now=now))
        return '\n'.join(line for at, line in feed if at <= now)

    st = K.new_state()
    while now <= end:
        for name, level, _, detail in K.tick(cfg, st, now, fetcher):
            if level == 'rules' and K.matters(cfg, name, detail):
                night = ' (night)' if K.night_of(cfg, now) else ''
                print('%s AI JOB%s %s' % (now.strftime('%d %H:%M'), night, detail.splitlines()[0][:90]))
        for x in K.due(cfg, st, now):
            if x['rings'] == 1:
                print('%s %s %-6s %s' % (now.strftime('%d %H:%M'), 'WAKES' if K.night_of(cfg, now) else '     ',
                                         x['level'], x['head']))
                x['acked'] = 'replay'  # someone answers the first ring
        now += dt.timedelta(minutes=2)
    print('wake-ups per night:', st.get('wakes'))


if __name__ == '__main__':
    main(sys.argv[1:])

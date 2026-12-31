#!/usr/bin/env python3
"""Replay an earlier contest through koh_night.tick: what would this config have done, and when rung?

  python3 -I replay.py CONFIG FEED [SNAPSHOT_DIR GAME]

FEED is a text export of the announcements, one per line: "YYYY-MM-DD HH:MM text". Each "file" source with
"watch": "match" reads it as it looked at that moment. SNAPSHOT_DIR and GAME (see ranks.py) also replay the
"rank" sources. Use it to try `match` and the "live" words on real wording before the night.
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
    # the operator names both files on the command line
    with open(path, encoding='utf-8-sig') as f:  # NOSONAR  # skipcq: PTC-W6004
        for line in f:
            m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d) ', line)
            if m:
                feed.append((dt.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M'), line.strip()))
    return sorted(feed, key=lambda item: item[0])


def load_config(path, ranked):
    """The config with only the sources a replay can feed."""
    with open(path, encoding='utf-8-sig') as f:  # NOSONAR  # skipcq: PTC-W6004
        cfg = json.load(f)
    cfg['sources'] = [s for s in cfg['sources']
                      if (s['kind'] == 'file' and s.get('watch') == 'match') or (ranked and s.get('type') == 'rank')]
    return cfg


def step(watch, cfg, st, now, fetcher):
    """One replayed tick: print the AI jobs it would start and the alarms it would ring."""
    for name, level, _, detail in watch.tick(cfg, st, now, fetcher):
        if level == 'rules' and watch.matters(cfg, name, detail):
            night = ' (night)' if watch.is_night(cfg, now) else ''
            print(f"{now.strftime('%d %H:%M')} AI JOB{night} {detail.splitlines()[0][:90]}")
    for x in watch.due(cfg, st, now):
        if x['rings'] == 1:
            print(f"{now.strftime('%d %H:%M')} RINGS {x['level']:<6s} {x['head']}")
            x['acked'] = 'replay'  # someone answers the first ring


def main(argv):
    if len(argv) not in (2, 4):
        sys.exit(__doc__)
    K, R = load('koh_night'), load('ranks')
    snaps = argv[2:]
    cfg, feed = load_config(argv[0], bool(snaps)), read_feed(argv[1])
    if not feed:
        sys.exit('no "YYYY-MM-DD HH:MM text" lines in ' + argv[1])
    # start one step early so that the first look, which never rings, sees an empty feed
    now, end = feed[0][0] - dt.timedelta(minutes=2), feed[-1][0] + dt.timedelta(hours=1)

    def fetcher(src):
        if src.get('type') == 'rank':
            return '\n'.join(json.dumps(r) for r in R.rows(snaps[0], snaps[1], now=now))
        return '\n'.join(line for at, line in feed if at <= now)

    st = K.new_state()
    while now <= end:
        step(K, cfg, st, now, fetcher)
        now += dt.timedelta(minutes=2)


if __name__ == '__main__':
    main(sys.argv[1:])

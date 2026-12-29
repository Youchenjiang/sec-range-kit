#!/usr/bin/env python3
"""Judge a new bot against the current one, and decide whether it may be uploaded. Used by koh_night.py.

The engine is any command that plays two bot files head to head and prints JSON; see `gate` in
config.example.json. Standard library only.
"""
import concurrent.futures as cf
import datetime as dt
import glob
import hashlib
import json
import os
import random
import re
import subprocess

FMT = '%Y-%m-%d %H:%M:%S'


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


# ---------------------------------------------------------------- gate

def natural(path):
    """bot_v10 after bot_v9, r100 after r99."""
    return [int(x) if x.isdigit() else x for x in re.split(r'(\d+)', os.path.basename(path))]


def pool_files(cfg, base):
    """The newest opponents (by name), oldest first: old ones follow rules and habits that are gone."""
    g = cfg['gate']
    return sorted(glob.glob(os.path.join(base, g['pool'])), key=natural)[-g.get('pool_newest', 60):]


def play(job):
    argv, path, timeout = job
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        out = []
        for p in path:
            v = json.loads(r.stdout)
            for k in p:
                v = v[k]
            out.append(float(v))
        return out
    except Exception:
        return None


def gate(cfg, base, engine, new, old, rnd=None):
    """Both bots play the same opponents, seeds and seats. PASS needs a clear, not a lucky, improvement."""
    g = cfg['gate']
    rnd = rnd or random.Random(1)
    pool = pool_files(cfg, base)
    pool = [p for p in pool if sha(p) not in (sha(new), sha(old))]
    if len(pool) < g.get('min_pool', 5):
        raise SystemExit('gate: only %d opponents, need %d' % (len(pool), g.get('min_pool', 5)))
    seeds = [rnd.randrange(1, 10 ** 6) for _ in range(g.get('seeds', 3))]
    keys, jobs = [], []
    for who, me in (('new', new), ('old', old)):
        for o in pool:
            for s in seeds:
                for seat in (0, 1):
                    a, b = (me, o) if seat == 0 else (o, me)
                    keys.append((who, o, seat))
                    argv = [x.format(engine=engine, seed=s, a=a, b=b) for x in g['argv']]
                    jobs.append((argv, g['scores'], g.get('timeout', 60)))
    with cf.ThreadPoolExecutor(g.get('jobs', 8)) as ex:
        res = list(ex.map(play, jobs))
    pts, errors, margin = {'new': {}, 'old': {}}, {'new': 0, 'old': 0}, {'new': [], 'old': []}
    broken = set()
    for (who, o, seat), r in zip(keys, res):
        if r is None:
            errors[who] += 1
            broken.add((who, o))
            continue
        me, opp = r[seat], r[1 - seat]
        margin[who].append(me - opp)
        pts[who].setdefault(o, []).append(1.0 if me > opp else 0.5 if me == opp else 0.0)
    # an opponent the engine refuses for both sides says nothing; a failure of only one side counts against it
    skip = {o for o in pool if ('new', o) in broken and ('old', o) in broken}
    used = [o for o in pool if o not in skip]
    n = 2 * len(seeds)
    name = os.path.basename
    rate = {w: {o: sum(pts[w].get(o, [])) / n for o in used} for w in pts}
    diff = [rate['new'][o] - rate['old'][o] for o in used]
    boot = sorted(sum(rnd.choice(diff) for _ in diff) / len(diff) for _ in range(2000)) if diff else [0.0]
    low = boot[int(.05 * len(boot))]

    def mean(who):
        return sum(rate[who].values()) / len(used) if used else 0.0

    verdict = len(used) >= g.get('min_pool', 5) and mean('new') - mean('old') >= g.get('min_gain', .05) and low > 0
    # both lose (or win) everything: this pool cannot tell the two apart. Add opponents of our own level.
    flat = max(mean('new'), mean('old')) < .05 or min(mean('new'), mean('old')) > .95
    return {'verdict': 'PASS' if verdict else 'NO-SIGNAL' if flat else 'FAIL',
            'margin': {w: round(sum(v) / len(v), 2) if v else None for w, v in margin.items()},
            'new': sha(new), 'old': sha(old), 'engine': sha(engine),
            'new_rate': round(mean('new'), 3), 'old_rate': round(mean('old'), 3), 'gain_low95': round(low, 3),
            'opponents': len(used), 'skipped': len(skip), 'games_each': n * len(used),
            'errors': errors,
            'per_opponent': {name(o): [round(rate['new'][o], 2), round(rate['old'][o], 2)] for o in used}}


# ---------------------------------------------------------------- deploy

def deploy_block(engine, st, bot, report):
    """Reason why this bot must not go out, or None."""
    if not report:
        return 'no gate report for this file'
    if report['verdict'] != 'PASS':
        return 'gate says ' + report['verdict']
    if report['new'] != sha(bot):
        return 'the file changed after the gate'
    if report['engine'] != sha(engine):
        return 'the engine changed after the gate'
    if st['last_rules'] and report['at'] <= st['last_rules']:
        return 'the rules changed after the gate'
    return None


def uploads_left(cfg, st, now):
    """Uploads allowed now. Off unless the config turns it on; `pause` stops it, the daily cap stops a loop."""
    if st.get('paused') or not cfg.get('auto_upload', False) or not cfg.get('upload_cmd'):
        return 0
    day = [d for d in st['deploys']
           if d['exit'] == 0 and now - dt.datetime.strptime(d['at'], FMT) < dt.timedelta(hours=24)]
    return max(0, cfg.get('max_uploads_per_day', 12) - len(day))

"""Per-RUN group admission. Host request limits are only known when reported."""
import math,time
NS=10**9
SCHEMA="""
CREATE TABLE limits_state(id INTEGER PRIMARY KEY,cap INTEGER,until_ns INTEGER,strikes INTEGER,healthy INTEGER);
CREATE TABLE limits_events(at_ns INTEGER,groups_hit INTEGER,old_cap INTEGER,new_cap INTEGER,until_ns INTEGER);
CREATE TABLE limited_ids(group_id TEXT PRIMARY KEY);
"""


def initialize(db,opts):
    db.execute('INSERT INTO limits_state VALUES(1,?,0,0,0)',(opts.get('start_cap',opts['parallel']),))


def observe(db,opts,closed,hits,retry_after,now=None):
    if not closed:
        return
    now=time.time_ns() if now is None else now
    cap,until,strikes,healthy=db.execute('SELECT cap,until_ns,strikes,healthy FROM limits_state').fetchone()
    if hits:
        db.executemany('INSERT INTO limited_ids VALUES(?)',[(g,) for g in hits])
        # Several workers may report the same burst. Decrease at most once per cooldown.
        old=cap
        if now>=until:
            cap=max(1,cap//2)
            strikes=min(6,strikes+1)
            delay=min(300,15*2**(strikes-1))
            until=now+delay*NS
        until=max(until,now+(retry_after or 0)*NS)
        healthy=0
        db.execute('INSERT INTO limits_events VALUES(?,?,?,?,?)',(now,len(hits),old,cap,until))
    elif now>=until:
        healthy+=len(closed)
        fast=opts.get('delivery')=='async' and opts.get('adaptive_cap') and not strikes
        threshold=max(4,math.ceil(cap/3)) if fast else cap
        if healthy>=threshold:
            healthy=0
            cap=min(opts['parallel'],cap+(1 if strikes else 4 if fast and cap<=12 else 2))
            strikes=max(0,strikes-1)
    db.execute('UPDATE limits_state SET cap=?,until_ns=?,strikes=?,healthy=? WHERE id=1',(cap,until,strikes,healthy))


def budget(db,opts,active,now=None):
    now=time.time_ns() if now is None else now
    cap,until=db.execute('SELECT cap,until_ns FROM limits_state').fetchone()
    window=opts.get('launch_per_minute')
    quota=cap
    if window:
        used,first=db.execute('SELECT count(*),min(issued_ns) FROM native_groups WHERE issued_ns>?',
                              (now-60*NS,)).fetchone()
        quota=max(0,window-used)
        if not quota:
            until=max(until,first+60*NS)
    delay=max(0,math.ceil((until-now)/NS))
    return dict(adaptive_cap=cap,wait_seconds=delay,groups_per_minute=window,
                slots=0 if delay else min(quota,max(0,cap-active)))


def report(db):
    return dict(events=db.execute('SELECT count(*) FROM limits_events').fetchone()[0],
                limited_groups=db.execute('SELECT count(*) FROM limited_ids').fetchone()[0],
                current_cap=db.execute('SELECT cap FROM limits_state').fetchone()[0])

"""Read-only native VFL 0.8.0 and 0.8.1 timing and handoff analysis. Python standard library."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import math

NS = 10**9


def rows(folder, name):
    with (folder / ('native-' + name + '.jsonl')).open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def pct(n, d):
    return round(100 * n / d, 2) if d else None


def seconds(ns):
    return round(ns / NS, 3)


def distribution(ns):
    vals = sorted(ns)
    result = {'n': len(vals)}
    for p in (50, 90, 100):
        result['p' + str(p) + '_s'] = seconds(vals[math.ceil(p * len(vals) / 100) - 1]) if vals else None
    return result


def union(intervals):
    merged = []
    for a, b in sorted(intervals):
        if b < a:
            raise ValueError('Timestamps out of order')
        if not merged or a > merged[-1][1]:
            merged.append([a, b])
        else:
            merged[-1][1] = max(b, merged[-1][1])
    return merged


def memory_slots(row, slot):
    """Memory ceiling at this snapshot. Does not model subsequent usage or account limits."""
    m = row['memory']
    limits = []
    for prefix in ('', 'effective_'):
        total, free = m.get(prefix + 'total_mib'), m.get(prefix + 'available_mib')
        if not total or free is None or not 0 <= free <= total:
            return None
        limits.append(free - (total + 19) // 20)
    if m.get('cgroup_headroom_mib') is not None:
        limits.append(m['cgroup_headroom_mib'])
    n = max(0, min(row['cap'] - row['active'], min(limits) // slot - row['unstarted']))
    if m.get('pressure') == 'critical':
        return 0
    if m.get('pressure') == 'warning':
        return min(n, max(0, 1 - row['active']))
    return n


def analyze(folder):
    perf = json.loads((folder / 'native-performance.json').read_text(encoding='utf-8-sig'))
    attempts = list(rows(folder, 'attempts'))
    parts = defaultdict(list)
    for r in rows(folder, 'checkpoints'):
        parts[r['token']].append(r)
    checks = {c['token']: c for c in rows(folder, 'worker-checks')}
    groups, waves = defaultdict(list), defaultdict(list)
    if not attempts or not all(a.get('received_ns') for a in attempts):
        raise ValueError('Use a closed report with no outstanding work')
    if len(set(a['token'] for a in attempts)) != len(attempts) or set(parts) != {a['token'] for a in attempts}:
        raise ValueError('Inconsistent packet and segment files')
    for a in attempts:
        groups[a['group_id']].append(a)
    windows, observed, host, all_missing = {}, {}, [], set()
    counts = Counter()
    for gid, packets in groups.items():
        a = packets[0]
        waves[a['wave']].append(gid)
        windows[gid] = a['issued_ns'], max(x['received_ns'] for x in packets)
        if a['result'] == 'observed' and a['start_ns'] and a['end_ns'] and a['end_ns'] >= a['start_ns']:
            observed[gid] = (a['start_ns'], a['end_ns'])
        if a.get('runtime_ms') is not None:
            host.append(a['runtime_ms'] * 10**6)
        if all(p['error'] == 'missing' for x in packets for p in parts[x['token']]):
            all_missing.add(gid)
        kind = {x['attempt'] > 0 for x in packets}
        counts[a['phase'] + ('_mixed' if len(kind) > 1 else '_retry' if True in kind else '_first')] += 1
    combined = union(windows.values())
    span = combined[-1][1] - combined[0][0]
    idle = [b[0] - a[1] for a, b in zip(combined, combined[1:])]
    activity = sum(b-a for a,b in observed.values())
    timing = dict(groups_by_phase=counts, span_s=seconds(span), recorded_elapsed_s=perf.get('elapsed_s'),
                  no_outstanding_group_s=seconds(sum(idle)), gaps=distribution(idle),
                  dispatch_to_collect=distribution(b-a for a,b in windows.values()),
                  marker_to_last_write=distribution(b-a for a,b in observed.values()),
                  host_runtime=distribution(host), unknown_file_groups=len(groups)-len(observed),
                  observed_file_group_s=seconds(activity),
                  observed_file_group_s_per_wall_s=round(activity/span, 3) if span else None)
    packet_counts, missing, cause = Counter(), Counter(), defaultdict(Counter)
    phase_stats = {}
    failed_groups = set()
    for phase in ('review', 'audit'):
        work = Counter()
        for a in attempts:
            if a['phase'] != phase:
                continue
            key = a['token']
            seq = sorted(parts[key], key=lambda x:x['lo'])
            miss = [i for i,p in enumerate(seq) if p['error']=='missing']
            checked = key in checks
            packet_counts['packets'] += 1
            packet_counts['checked_packets'] += int(checked)
            work['segments'] += len(seq)
            work['missing'] += len(miss)
            if not a['attempt']:
                work['first_segments'] += len(seq)
                work['first_pass'] += sum(bool(p['accepted']) for p in seq)
                if checked:
                    work['self_checked'] += checks[key]['parts']
                    work['self_pass'] += checks[key]['parts'] - checks[key]['failed']
            else:
                c = cause[a['reason'] or 'unknown']
                c['packets'] += 1
                c['bytes'] += a['bytes']
                c['unit_attempts'] += sum(p['hi']-p['lo'] for p in seq)
            if miss:
                failed_groups.add(a['group_id'])
                shape = ('entire_packet' if len(miss)==len(seq) else
                         'suffix_only' if miss==list(range(miss[0],len(seq))) else 'other_partial')
                missing[shape + '_packets'] += 1
                missing[shape + '_segments'] += len(miss)
                missing['checked_missing_segments' if checked else 'no_check_record_missing_segments'] += len(miss)
        phase_stats[phase] = dict(work, first_collection_pass_pct=pct(work['first_pass'],work['first_segments']),
                                  self_pass_pct_for_checked_first=pct(work['self_pass'],work['self_checked']))
    missing.update(groups_with_missing=len(failed_groups), whole_groups_missing=len(all_missing))
    packet_counts['checked_pct'] = pct(packet_counts['checked_packets'], packet_counts['packets'])
    byte_total = sum(a['bytes'] for a in attempts)
    reissued = sum(x['bytes'] for x in cause.values())
    reports = []
    for wave, ids in sorted(waves.items()):
        detail = dict(wave=wave, phase=groups[ids[0]][0]['phase'], groups=len(ids),
                      file_observed=sum(k in observed for k in ids),
                      groups_with_missing=len(set(ids)&failed_groups),
                      dispatch_to_collect_span_s=seconds(max(windows[k][1] for k in ids)-min(windows[k][0] for k in ids)))
        if all(k in observed for k in ids):
            ends = sorted(observed[k][1] for k in ids)
            detail.update(last_two_write_gap_s=seconds(ends[-1]-ends[-2]) if len(ids)>1 else None,
                          after_write_until_last_group_write_slot_s=seconds(sum(ends[-1]-x for x in ends)))
        reports.append(detail)
    mem = list(rows(folder,'memory'))
    budgets = [dict(wave=r['wave'], actual_new=r['issued'], reason=r['reason'], active=r['active'],
                    used_pct=r['memory'].get('used_pct'),
                    new_memory_ceiling={str(s): memory_slots(r,s) for s in (512,256,128)}) for r in mem]
    return dict(timing=timing, phases=phase_stats, worker_checks=packet_counts, missing=missing,
                retry_by_trigger=dict(cause), retry_bytes_pct=pct(reissued,byte_total),
                memory_reasons=Counter(r['reason'] for r in mem), waves=reports, memory=budgets)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path,help='Closed 0.8.0 or 0.8.1 native report directory')
    arg=parser.parse_args()
    print(json.dumps(analyze(arg.report),ensure_ascii=False,indent=2))

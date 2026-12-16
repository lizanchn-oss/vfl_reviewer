"""Offline packet-size experiment for v0.5.30. Use a trusted extracted suite.
Synthetic workbook and synthetic Branch receipts only. No LLM or project files.
Run with Python 3 + openpyxl. Output sizes are UTF-8 bytes, never token counts.
"""
import argparse
import collections
import json
import re
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook


def stats(values):
    values = list(values)
    return dict(total=sum(values), maximum=max(values, default=0))


def compact_view(packet):
    # Only for the synthetic schema. Transport comparison, no model invocation.
    # Keep all record fields (including source_refs) losslessly using column names once.
    groups = (packet["records"], packet["context_records"])
    flat = groups[0] + groups[1]
    fields = sorted(set().union(*(r.keys() for r in flat)))
    fixed = {k: flat[0][k] for k in fields if all(k in r and r[k] == flat[0].get(k) for r in flat)}
    fields = [k for k in fields if k not in fixed]
    missing = {"missing_field": True}
    data = [[r.get(k,missing) for k in fields] for r in flat]
    view = dict(fixed=fixed, columns=fields, primary_count=len(groups[0]), rows=data)
    clone = json.loads(js(view))
    decoded = [{**clone["fixed"], **{k:v for k,v in zip(clone["columns"],row) if v!=missing}} for row in clone["rows"]]
    assert decoded == flat and decoded[:clone["primary_count"]] == groups[0]
    return view


def probe(rows, cap):
    with tempfile.TemporaryDirectory() as td:
        run = Path(td) / "run"
        source = Path(td) / "source.xlsx"
        wb = Workbook()
        s = wb.active
        s.title = "vmm_planner"
        for row in BASE:
            s.append(row)
        s.append([None, 'FL_MAIN', '接口功能'])
        for i in range(rows - 3):
            obj = f'port_{i//40:04d}'
            text = f'if cfg=0 then {obj} ' + ('accept' if i % 2 else 'reject') + ' transaction; 检查返回数据'
            s.append([None, None, None, 'FL_' + obj if i % 40 == 0 else None,
                      obj if i % 40 == 0 else None, 'TP_' + str(i), text])
        wb.save(source)
        layout = small.start(source, run)
        result = small.build(run, layout['auto_core_mapping'])
        if result['route'] != 'large':
            raise RuntimeError('Expected Large mode')
        db = connect(run)
        with db:
            profile = dict(PROFILE, input_limit=cap)
            plan(db, profile, 'auto')
            sizes, raw, counts, answers, records_plain, records_compact = [], [], [], [], [], []
            while True:
                export = claim_task(db, run, 'synthetic', kind='branch')
                if not export.get('packet'):
                    break
                p = export['packet']
                sizes.append(len(js(export).encode()))
                records_plain.append(len(js([p["records"],p["context_records"]]).encode()))
                records_compact.append(len(js(compact_view(p)).encode()))
                raw.append(sum(len(((r.get('raw_id') or '') + (r.get('text') or '')).encode()) for r in p['records']))
                counts.append(len(p['record_keys']))
                answer = receipt(export)
                answer.update(status='complete', reviewed_record_keys=p['record_keys'],
                              conclusion='Synthetic benchmark only', limitations=['No LLM review'],
                              scope_notes='Synthetic fixture', checks={k: 'done' for k in p['review_checks']},
                              relation_gaps=[])
                for item, ext in zip(p['records'], answer['object_extraction']):
                    found = re.search(r'port_\d+', item['text'])
                    ext.update(status='done' if found else 'no_object', reason='Synthetic known source object')
                    if found:
                        answer['objects'].append({'record_key': item['record_key'], 'name': found[0], 'quote': found[0]})
                answers.append(len(js(answer).encode()))
                submit(db, run, answer)
            topics(db)
            summary = review_summary(db)
            ti = get(db,'topic_index')
            by_kind = collections.defaultdict(list)
            appearances = collections.Counter()
            for kind, state, data in db.execute("SELECT kind,state,packet FROM tasks"):
                packet = json.loads(data)
                by_kind[kind].append((state, len(data.encode()), len(packet['record_keys'])))
                appearances.update(packet['record_keys'])
            result = dict(physical_rows=rows, testpoints=rows-3, input_limit_bytes=cap,
                          branch_export_bytes=stats(sizes), branch_record_arrays_bytes=stats(records_plain),
                          branch_compact_record_view_bytes=stats(records_compact), branch_primary_id_body_bytes=stats(raw),
                          branch_primary_records=stats(counts), branch_simulated_result_bytes=stats(answers),
                          branch_splits=len(summary['branch_splits']),
                          task_count=sum(map(len, by_kind.values())),
                          by_kind={k:dict(count=len(v), states=dict(collections.Counter(x[0] for x in v)),
                                          packet_bytes=stats(x[1] for x in v), primary_records=stats(x[2] for x in v)) for k,v in by_kind.items()},
                          unique_primary_records=len(appearances), total_primary_appearances=sum(appearances.values()),
                          max_appearances=max(appearances.values()), oversized_groups=len(ti['oversized_groups']),
                          candidate_pairs=get(db,'global_candidates')['statistics']['candidates'],
                          unscheduled_candidates=len(ti['global_unscheduled_candidates']),
                          retrieval_gaps=len(ti['global_retrieval_gaps']),
                          worker_md_bytes=worker.stat().st_size,
                          layout_summary_bytes=(run/'layout-summary.txt').stat().st_size,
                          full_layout_bytes=(run/'layout.txt').stat().st_size)
        db.close()
        return result


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('suite', type=Path, help='Directory containing vfl-workflow and vfl-reviewer')
    args.add_argument('--rows', type=int, nargs='+', default=[3000, 5000])
    args.add_argument('--caps', type=int, nargs='+', default=[0, 16384], help='input_limit values in bytes, 0 for default')
    opt = args.parse_args()
    worker = opt.suite.resolve() / 'vfl-reviewer/references/review-worker.md'
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(opt.suite.resolve() / 'vfl-workflow/scripts'))
    from vfl_excel import BASE
    import vfl_small as small
    from vfl_data import connect, get, js
    from vfl_jobs import claim_task, submit
    from vfl_review import plan, topics, PROFILE, review_summary
    from vfl_templates import receipt
    print(json.dumps([probe(n, cap or None) for cap in opt.caps for n in opt.rows], ensure_ascii=False, indent=2))

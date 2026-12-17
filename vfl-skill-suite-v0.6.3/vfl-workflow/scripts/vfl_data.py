"""Lossless OOXML capture and conservative, explicitly mapped VFL normalization."""
import hashlib
import json
import os
import posixpath
import re
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

VERSION = 'vfl-large/0.3'
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def js(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(js(value).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.write-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(js(value))
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def connect(run):
    p = Path(run) / 'state.sqlite3'
    if not p.is_file():
        raise ValueError('Run does not exist; ingest first')
    db = sqlite3.connect(p, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def get(db, key, default=None):
    r = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return json.loads(r[0]) if r else default


def put(db, key, value):
    db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, js(value)))


def guard(db, run):
    src = get(db, 'source')
    snapshot = Path(run) / src['snapshot']
    if file_hash(snapshot) != src['sha256']:
        raise ValueError('Immutable snapshot changed; create a new run')
    original = Path(src['original_path'])
    if original.exists() and file_hash(original) != src['sha256']:
        raise ValueError('Original source changed; ingest as a NEW run; old results are not reusable')
    return src


def cell_key(sheet, coord):
    return js([sheet, coord])


def colnum(col):
    n = 0
    for c in col:
        n = n * 26 + ord(c) - 64
    return n


def position(addr):
    m = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', addr)
    if not m:
        raise ValueError('Invalid coordinate: ' + addr)
    return int(m[2]), colnum(m[1])


def nonempty(c):
    return c['formula'] is not None or c['value'] is not None


def ingest(source, run):
    source, run = Path(source).resolve(), Path(run).resolve()
    if source.name.startswith('~$'):
        raise ValueError('Excel temporary lock file is not an input')
    if source.suffix.lower() not in ('.xlsx', '.xlsm'):
        raise ValueError('Only OOXML .xlsx/.xlsm supported; .xls/.xlsb/encrypted input requires explicit conversion')
    if run.exists() and any(p.name not in ('progress.json','progress.html') for p in run.iterdir()):
        raise ValueError('Run directory must be new or empty; never overwrite history')
    run.mkdir(parents=True, exist_ok=True)
    snapshot = 'source' + source.suffix.lower()
    shutil.copyfile(source, run / snapshot)
    db = sqlite3.connect(run / 'state.sqlite3')
    db.row_factory = sqlite3.Row
    db.executescript('''
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sheets(name TEXT PRIMARY KEY, ordinal INTEGER, data TEXT NOT NULL);
    CREATE TABLE rows(sheet TEXT, number INTEGER, data TEXT, PRIMARY KEY(sheet,number));
    CREATE TABLE cells(key TEXT PRIMARY KEY,sheet TEXT,row INTEGER,col INTEGER,data TEXT NOT NULL,relevant INTEGER);
    CREATE INDEX cell_location ON cells(sheet,row,col);
    CREATE TABLE records(key TEXT PRIMARY KEY,role TEXT,parent TEXT,data TEXT NOT NULL);
    CREATE TABLE audit(cell_key TEXT PRIMARY KEY,category TEXT NOT NULL,record_keys TEXT NOT NULL,reason TEXT NOT NULL);
    CREATE TABLE tasks(id TEXT PRIMARY KEY,epoch INTEGER,kind TEXT,state TEXT,packet TEXT,packet_hash TEXT,
      claim TEXT,worker TEXT,lease REAL,attempt INTEGER DEFAULT 0,result TEXT);
    CREATE TABLE attempts(task_id TEXT,claim TEXT,worker TEXT,started REAL,result TEXT);
    CREATE TABLE history(epoch INTEGER,records TEXT,audit TEXT,tasks TEXT,reason TEXT);
    ''')
    src = {'original_path': str(source), 'file_name': source.name, 'snapshot': snapshot,
           'sha256': file_hash(run / snapshot), 'supported_format': source.suffix.lower()}
    try:
        with zipfile.ZipFile(run / snapshot) as z:
            names = set(z.namelist())
            wb = ET.fromstring(z.read('xl/workbook.xml'))
            if not wb.tag.startswith(NS):
                raise ValueError('Strict/nonstandard OOXML namespace not supported')
            rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
            targets = {r.attrib['Id']: posixpath.normpath(posixpath.join('xl', r.attrib['Target']))
                       if not r.attrib['Target'].startswith('/') else r.attrib['Target'].lstrip('/') for r in rels}
            shared = []
            if 'xl/sharedStrings.xml' in names:
                for _, e in ET.iterparse(z.open('xl/sharedStrings.xml'), events=('end',)):
                    if e.tag == NS + 'si':
                        shared.append(''.join(t.text or '' for t in list(e.findall(NS + 't')) + list(e.findall(NS + 'r/' + NS + 't'))))
                        e.clear()
            for ordinal, s in enumerate(wb.find(NS + 'sheets')):
                sheet = s.attrib['name']
                target = targets[s.attrib[REL + 'id']]
                info = {'name': sheet, 'state': s.attrib.get('state', 'visible'), 'xml_part': target,
                        'merges': [], 'columns': [], 'max_row': 0, 'max_col': 0,
                        'read_status': 'complete', 'unsupported_semantics': []}
                with z.open(target) as f:
                    for _, e in ET.iterparse(f, events=('end',)):
                        if e.tag == NS + 'row':
                            row = int(e.attrib['r'])
                            db.execute('INSERT INTO rows VALUES(?,?,?)', (sheet, row, js(e.attrib)))
                            for c in e.findall(NS + 'c'):
                                coord = c.attrib['r']; cr, cc = position(coord)
                                typ = c.attrib.get('t', 'n'); v = c.find(NS + 'v')
                                inline = c.find(NS + 'is'); formula = c.find(NS + 'f')
                                raw = v.text if v is not None else None
                                if typ == 's' and raw is not None:
                                    value = shared[int(raw)]
                                elif inline is not None:
                                    value = ''.join(t.text or '' for t in list(inline.findall(NS + 't')) + list(inline.findall(NS + 'r/' + NS + 't')))
                                elif typ in ('str', 'inlineStr') and v is not None:
                                    value = raw or ''
                                else:
                                    value = raw
                                item = {'sheet': sheet, 'coordinate': coord, 'row': cr, 'column': cc,
                                        'value': value, 'type': typ, 'style_id': c.attrib.get('s'),
                                        'formula': None if formula is None else {'text': formula.text, 'attributes': formula.attrib},
                                        'cache_state': 'not_formula' if formula is None else
                                        ('missing' if v is None else 'present_empty' if v.text is None else 'present'),
                                        'raw_v': raw, 'raw_xml': ET.tostring(c, encoding='unicode')}
                                db.execute('INSERT INTO cells VALUES(?,?,?,?,?,?)',
                                           (cell_key(sheet, coord), sheet, cr, cc, js(item), int(nonempty(item))))
                                info['max_row'] = max(info['max_row'], cr)
                                info['max_col'] = max(info['max_col'], cc)
                            e.clear()
                        elif e.tag == NS + 'mergeCell':
                            info['merges'].append(e.attrib['ref']); e.clear()
                        elif e.tag == NS + 'col':
                            info['columns'].append(dict(e.attrib)); e.clear()
                        elif e.tag in (NS + 'drawing', NS + 'legacyDrawing', NS + 'extLst'):
                            info['unsupported_semantics'].append(e.tag.split('}')[-1])
                db.execute('INSERT INTO sheets VALUES(?,?,?)', (sheet, ordinal, js(info)))
            put(db, 'schema_version', VERSION); put(db, 'run_id', str(uuid.uuid4()))
            put(db, 'source', src); put(db, 'epoch', 0); put(db, 'record_digest', None)
            put(db, 'capture', {'status': 'complete', 'snapshot_preserves_all_package_parts': True,
                'limits': ['Cell numeric lexical text is retained, not evaluated.',
                           'Formula cached values may be stale; no formula evaluation.',
                           'Comments, shapes, charts, external links and drawing semantics are not interpreted; all original package parts retained.']})
            db.commit()
    except Exception as exc:
        db.rollback()
        put(db, 'capture', {'status': 'failed', 'error': str(exc)})
        db.commit()
        raise
    finally:
        db.close()
    return {'run': str(run), 'source': src, 'capture_status': 'complete'}


def cell(db, sheet, coord):
    r = db.execute('SELECT data FROM cells WHERE key=?', (cell_key(sheet, coord),)).fetchone()
    return json.loads(r[0]) if r else None


def inspect(db, sheet=None, start=1, end=12):
    if sheet is None:
        return {'source': get(db, 'source'), 'capture': get(db, 'capture'),
                'sheets': [json.loads(r[0]) for r in db.execute('SELECT data FROM sheets ORDER BY ordinal')]}
    if not db.execute('SELECT 1 FROM sheets WHERE name=?', (sheet,)).fetchone():
        raise ValueError('Unknown sheet')
    if end < start or end-start > 1000:
        raise ValueError('Use a bounded window of at most 1001 rows')
    return {'sheet': sheet, 'rows': [json.loads(r[0]) for r in db.execute(
        'SELECT data FROM rows WHERE sheet=? AND number BETWEEN ? AND ? ORDER BY number', (sheet, start, end))],
        'cells': [json.loads(r[0]) for r in db.execute(
        'SELECT data FROM cells WHERE sheet=? AND row BETWEEN ? AND ? ORDER BY row,col', (sheet, start, end))]}


def load_records(db):
    return {r[0]: json.loads(r[1]) for r in db.execute('SELECT key,data FROM records ORDER BY rowid')}


def validate_corpus(db, corpus):
    if corpus.get('source_sha256') != get(db, 'source')['sha256']:
        raise ValueError('Corpus/source hash mismatch')
    records = corpus['records']; index = {}
    allowed = {'feature', 'testpoint', 'reading_group', 'unknown'}
    for r in records:
        key = r['record_key']
        if not isinstance(key, str) or not key or key in index:
            raise ValueError('Record keys must be unique nonempty strings')
        if r['role'] not in allowed or r.get('role_status') not in ('confirmed', 'candidate', 'unknown'):
            raise ValueError('Invalid role/status: ' + key)
        if not isinstance(r.get('text'), str) or not r.get('source_refs') or not r.get('basis'):
            raise ValueError('Need text, source_refs and role basis: ' + key)
        if r.get('parent_status') not in ('confirmed', 'candidate', 'unknown'):
            raise ValueError('Need parent_status')
        if r['role'] == 'feature' and (not isinstance(r.get('level'), int) or r['level'] < 1):
            raise ValueError('Feature level must be positive integer')
        for ref in r['source_refs']:
            c = cell(db, ref['sheet'], ref['coordinate'])
            if c is None:
                raise ValueError('Unknown source cell: ' + js(ref))
        # 'text' is source evidence, not a model paraphrase. Compound text needs explicit refs.
        refs = r.get('text_source_refs')
        if refs is not None:
            if any(x not in r['source_refs'] for x in refs):
                raise ValueError('Text sources must be record sources')
            expected = '\n'.join(str(cell(db,x['sheet'],x['coordinate'])['value'] or '') for x in refs)
            if r['text'] != expected:
                raise ValueError('Record text differs from cited source text')
        elif r['text'] not in [str(cell(db,x['sheet'],x['coordinate'])['value'] or '') for x in r['source_refs']]:
            raise ValueError('Compound text requires exact text_source_refs')
        index[key] = r
    for key, r in index.items():
        seen = {key}; p = r.get('parent_key')
        while p is not None:
            if p not in index or p in seen or index[p]['role'] != 'feature':
                raise ValueError('Invalid/cyclic formal parent: ' + key)
            seen.add(p); p = index[p].get('parent_key')
        if not isinstance(r.get('context_record_keys',[]),list) or any(x not in index for x in r.get('context_record_keys',[])):
            raise ValueError('Invalid explicit context record reference')
        g = r.get('reading_group_key')
        if g is not None and (g not in index or index[g]['role'] != 'reading_group' or index[g].get('parent_key') != r.get('parent_key')):
            raise ValueError('Invalid reading-group reference')
        if r.get('parent_key') and r['role'] == 'feature' and index[r['parent_key']]['level'] >= r['level']:
            raise ValueError('Child feature level must be deeper')
    audits = corpus.get('cell_audit', []); seen = set(); audit_index = {}
    for a in audits:
        ck = cell_key(a['sheet'], a['coordinate'])
        if ck in seen or cell(db, a['sheet'], a['coordinate']) is None:
            raise ValueError('Duplicate or nonexistent audit cell')
        seen.add(ck); audit_index[ck] = a
        if a['category'] not in ('record', 'auxiliary', 'unknown') or not a.get('reason'):
            raise ValueError('Audit category/reason required')
        if a['category'] == 'record' and not a.get('record_keys'):
            raise ValueError('Record audit requires references')
        for key in a.get('record_keys', []):
            if key not in index or not any(cell_key(x['sheet'], x['coordinate']) == ck for x in index[key]['source_refs']):
                raise ValueError('Audit record must cite the same cell')
    for key, r in index.items():
        for ref in r['source_refs']:
            a = audit_index.get(cell_key(ref['sheet'],ref['coordinate']))
            if not a or a['category'] != 'record' or key not in a.get('record_keys',[]):
                raise ValueError('Every record source needs a reciprocal record audit')
    return index


def import_corpus(db, corpus):
    index = validate_corpus(db, corpus)
    fingerprint = digest(corpus)
    if get(db, 'record_digest') == fingerprint:
        return {'unchanged': True, 'epoch': get(db, 'epoch')}
    with db:
        old = get(db, 'epoch')
        db.execute('INSERT INTO history VALUES(?,?,?,?,?)', (old, js(load_records(db)),
            js([dict(r) for r in db.execute('SELECT * FROM audit')]),
            js([dict(r) for r in db.execute('SELECT * FROM tasks')]), 'corpus replaced'))
        db.execute('DELETE FROM records'); db.execute('DELETE FROM audit'); db.execute('DELETE FROM tasks')
        for k, r in index.items():
            db.execute('INSERT INTO records VALUES(?,?,?,?)', (k, r['role'], r.get('parent_key'), js(r)))
        for a in corpus.get('cell_audit', []):
            db.execute('INSERT INTO audit VALUES(?,?,?,?)', (cell_key(a['sheet'], a['coordinate']), a['category'],
                js(a.get('record_keys', [])), a['reason']))
        put(db, 'record_digest', fingerprint); put(db, 'epoch', old + 1)
        put(db, 'corpus_metadata', {k:v for k,v in corpus.items() if k not in ('records', 'cell_audit')})
        put(db, 'cross_index', None); put(db, 'plan', None)
        for key in ('review_plan','review_aliases','review_sessions','topic_index'): put(db,key,None)
    return {'epoch': old + 1, 'records': len(index), 'prior_tasks_archived': True}


def normalize(db, mapping):
    """Only apply caller-confirmed two-level column mappings. Ambiguity stays unknown."""
    if mapping.get('source_sha256') != get(db, 'source')['sha256']:
        raise ValueError('Mapping/source hash mismatch')
    if mapping.get('confirmed') is not True or not mapping.get('basis'):
        raise ValueError('Layout mapping must be explicitly confirmed with evidence')
    records, audits, covered = [], {}, set()
    source_id = get(db, 'source')['sha256'][:16]
    def add(r, cells):
        r['source_refs'] = [{'sheet': c['sheet'], 'coordinate': c['coordinate']} for c in cells]
        if r['text']:
            r['text_source_refs'] = [{'sheet': c['sheet'], 'coordinate': c['coordinate']} for c in cells if str(c['value'] or '') == r['text']][:1]
        else:
            r['text_source_refs'] = []
        r.setdefault('role_status', 'confirmed'); r.setdefault('parent_status', 'confirmed' if r.get('parent_key') else 'unknown')
        r.setdefault('raw_id', None); r.setdefault('lifecycle_status', 'unknown'); r.setdefault('fields', {})
        r.setdefault('conditions', []); r.setdefault('basis', mapping['basis'])
        records.append(r)
        for c in cells:
            ck = cell_key(c['sheet'], c['coordinate'])
            a = audits.setdefault(ck, {'sheet': c['sheet'], 'coordinate': c['coordinate'], 'category': 'record', 'record_keys': [], 'reason': r['basis']})
            a['record_keys'].append(r['record_key'])
    for region in mapping['regions']:
        sheet = region['sheet']; cols = region['columns']; start, end = region['start_row'], region['end_row']
        if not db.execute('SELECT 1 FROM sheets WHERE name=?', (sheet,)).fetchone() or end < start:
            raise ValueError('Invalid region')
        if any(not re.fullmatch('[A-Z]+', v) for v in cols.values()) or len(set(cols.values())) != len(cols):
            raise ValueError('Column mapping must be unique A1 column letters')
        if set(cols) != {'l1_id','l1_text','l2_id','l2_text','tp_id','tp_text'}:
            raise ValueError('Baseline adapter requires six named columns; use import for other layouts')
        if any(not 2<=colnum(column)<=7 for column in cols.values()):
            raise ValueError('Review columns must stay within B–G; A is context-only and H+ is excluded')
        if region.get('field_columns'):
            raise ValueError('H+ metadata is excluded from VFL Review: field_columns must be empty')
        parent1 = parent2 = group = None; uncertain = False
        known = {}
        for row in range(start, end+1):
            if (sheet,row) in covered:
                raise ValueError('Overlapping regions')
            covered.add((sheet,row))
            allcells = [json.loads(x[0]) for x in db.execute('SELECT data FROM cells WHERE sheet=? AND row=?', (sheet,row))]
            if not allcells:
                continue
            bycol = {c['coordinate'].rstrip('0123456789'): c for c in allcells}
            cs = {k: bycol.get(v) for k,v in cols.items()}
            val = lambda k: cs[k]['value'] if cs[k] and cs[k]['formula'] is None else None
            has = lambda k: cs[k] is not None and nonempty(cs[k])
            ov = region.get('row_overrides', {}).get(str(row), {})
            if ov and ov.get('kind') not in ('auxiliary','reading_group','continuation','independent_testpoint'):
                raise ValueError('Unsupported row override')
            if ov and not ov.get('reason'):
                raise ValueError('Row override requires evidence/reason')
            if ov.get('kind') == 'auxiliary':
                for c in allcells:
                    if c['column']>=8:continue
                    audits[cell_key(sheet,c['coordinate'])] = {'sheet':sheet,'coordinate':c['coordinate'],'category':'auxiliary','record_keys':[],'reason':ov['reason']}
                continue
            if any(c and c['formula'] is not None for c in cs.values()):
                uncertain = True
                for c in allcells:
                    if c['column']>=8:continue
                    audits[cell_key(sheet,c['coordinate'])] = {'sheet':sheet,'coordinate':c['coordinate'],
                        'category':'unknown','record_keys':[],
                        'reason':'Formula in structural columns; requires interpretation, cache not used as source truth'}
                continue
            for level in (1,2):
                ik, tk = f'l{level}_id', f'l{level}_text'
                if has(ik):
                    key = f'{source_id}:{sheet}:{row}:feature{level}'
                    par = None if level == 1 else parent1
                    r = {'record_key':key,'role':'feature','level':level,'parent_key':par,'parent_status':'candidate' if level==2 and uncertain else 'confirmed' if par else 'unknown','raw_id':val(ik),'text':str(val(tk) or '')}
                    add(r, [c for c in (cs[ik],cs[tk]) if c]); known[key]=r
                    if level == 1:
                        parent1=key; parent2=None
                    else:
                        parent2=key
                    group=None; uncertain=(level==2 and r['parent_status']!='confirmed')
            parent = parent2 or parent1
            if ov.get('kind') == 'reading_group':
                if not parent2 or not has('l2_text') or has('l2_id'):
                    raise ValueError('Reading group requires current L2 and description-only row')
                group=f'{source_id}:{sheet}:{row}:group'
                add({'record_key':group,'role':'reading_group','parent_key':parent2,'text':str(val('l2_text') or ''),'basis':ov['reason']},[cs['l2_text']])
                uncertain=known[parent2]['parent_status']!='confirmed'
            # Standalone C/E descriptions are commonly user-defined navigation notes.
            # Keep them for user confirmation without inventing a Feature, changing the
            # current parent, or contaminating later Testpoint parent confidence.
            # Only an *explicitly confirmed* reading_group override creates a group.
            if ov.get('kind') == 'continuation':
                target = known.get(ov.get('target_record_key'))
                if not target or target['role'] != 'testpoint' or not has('tp_text') or has('tp_id'):
                    raise ValueError('Continuation requires prior explicit Testpoint and G-only content')
                target['text'] += ('\n' if target['text'] else '') + str(val('tp_text'))
                target['source_refs'].append({'sheet':sheet,'coordinate':cs['tp_text']['coordinate']})
                target['text_source_refs'].append({'sheet':sheet,'coordinate':cs['tp_text']['coordinate']})
                audits[cell_key(sheet,cs['tp_text']['coordinate'])]={'sheet':sheet,'coordinate':cs['tp_text']['coordinate'],'category':'record','record_keys':[target['record_key']],'reason':ov['reason']}
            elif has('tp_id') or has('tp_text'):
                # F identifies a Testpoint even when its optional G description is blank.
                # G-only is a nonblocking, user-confirmable description unless a
                # prior explicit override proves it is an independent no-ID TP.
                confirmed = has('tp_id') or ov.get('kind') == 'independent_testpoint'
                if confirmed:
                    key=f'{source_id}:{sheet}:{row}:testpoint'
                    r={'record_key':key,'role':'testpoint','parent_key':parent,'parent_status':'candidate' if uncertain else 'confirmed' if parent else 'unknown',
                       'raw_id':val('tp_id'),'text':str(val('tp_text') or ''),'reading_group_key':group,
                       'basis':ov.get('reason',mapping['basis']), 'fields':{}}
                    used=[c for c in (cs['tp_id'],cs['tp_text']) if c]
                    add(r,used); known[key]=r
            for c in allcells:
                ck=cell_key(sheet,c['coordinate'])
                if ck not in audits and nonempty(c):
                    # Preserve H+ only in the immutable source snapshot and the HTML source grid.
                    # H+ is neither a review issue nor a request for model interpretation.
                    if c['column'] >= 8:
                        continue
                    # In the confirmed baseline layout A is supplementary, not a Feature level.
                    # This never discards source content or infers a note's scope.
                    if c['coordinate'].rstrip('0123456789') == 'A' and 'A' not in cols.values() and 'A' not in region.get('field_columns',{}).values():
                        audits[ck]={'sheet':sheet,'coordinate':c['coordinate'],'category':'auxiliary','record_keys':[],
                                    'reason':'A-column supplementary content in confirmed tree layout; not a formal Feature'}
                        continue
                    col_name = c['coordinate'].rstrip('0123456789')
                    standalone_note = (col_name == cols['l1_text'] and not has('l1_id')) or (
                        col_name == cols['l2_text'] and not has('l2_id') and ov.get('kind') != 'reading_group')
                    if standalone_note:
                        audits[ck]={'sheet':sheet,'coordinate':c['coordinate'],'category':'auxiliary','record_keys':[],
                            'reason':'待用户确认：C/E 单侧内容按用户自定义备注或标志保留；不是解析错误，不生成 Feature/分组，不改变后续父级归属'}
                    elif col_name == cols['tp_text'] and not has('tp_id'):
                        # May be an ID-omitted independent Testpoint, continuation,
                        # or annotation. Do not guess, omit source, or hold up Review.
                        audits[ck]={'sheet':sheet,'coordinate':c['coordinate'],'category':'auxiliary','record_keys':[],
                            'reason':'待用户确认：G列有测试点说明但F列为空；可能是作者未填写ID的独立测试点、前条续写或附注。原文保留，本次不自动计入已确认Testpoint，也不参与模型语义Review；其他条目正常继续'}
                    else:
                        audits[ck]={'sheet':sheet,'coordinate':c['coordinate'],'category':'unknown','record_keys':[],
                            'reason':'Unclassified structural content needs evidence'}
        # Context deliberately resets at every confirmed independent region.
    corpus={'source_sha256':get(db,'source')['sha256'],'records':records,'cell_audit':list(audits.values()),
            'layout_mapping':mapping,'review_scope':{'core_columns':['B','C','D','E','F','G'],
                'excluded_columns':'H and later; no mapping, review, confirmation or error classification',
                'source_preservation':'Original Excel snapshot and HTML read-only source grid retain all columns'},
            'adapter':'confirmed-two-level/v1',
            'limits':['No invented deeper hierarchy, condition inheritance or reading-group boundary.',
                      'Any unmatched cells/rows/sheets remain explicitly unaudited or unknown.']}
    return corpus

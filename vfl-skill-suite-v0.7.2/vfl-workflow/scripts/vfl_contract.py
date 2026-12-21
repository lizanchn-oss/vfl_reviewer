"""Evidence rules shared by the dispatcher, validator, worker check and offline replay."""
TYPES={'C':'conflict','D':'duplicate','H':'historical_remnant','M':'mismatch','T':'text_anomaly'}
LEVELS={'D':'definite','S':'suspected','P':'pending_review'}
LIMIT=800
TWO={'conflict','duplicate'}
ADVICE={
 'BAD_TEXT_GROUP':'文本异常合写仅限相同理由与级别且逐项有 ! 的序号列表，关系须共享证据。不确定时改回逐条。',
 'EMPTY_EVIDENCE':'证据含空正文，重新核实。若报告意见只能用 P，不能只凭编号推断设计。',
 'MISSING_PAIR':'跨记录冲突或重复必须有至少两个不同的证据键，局部任务请补充另一条真实证据。',
 'BAD_REFS':'核实本段证据键。紧凑格式只写额外证据，直接端点自动加入。',
 'BAD_TYPE':'按 C/D/H/M/T 选择类型。','BAD_LEVEL':'等级只能用 D/S/P，历史遗留只能用 S/P。',
 'BAD_REASON':f'给出具体依据，1 到 {LIMIT} 字符。','MISSING_ISSUE':'有标记但缺少意见，请核实该单元。',
 'BAD_ISSUE':'每条意见使用 [段内序号,类型,级别,理由,可选额外证据数组]。',
 'BAD_MARKS':'标记数须与段长度一致，长段改用 ranges。','BAD_RANGES':'通过区间按升序、不重叠、段内从 1 起。',
 'MISSING':'上次未收到回执。每段立即写至指定路径。','TRUNCATED':'输出疑似截断，逐段写完，缩短理由。',
 'BAD_JSON':'只写一个合法 JSON 对象，字符串内部引号和换行要转义。','WRONG_BATCH':'照抄本段 batch，禁止使用文件包号代替其他段号。',
 'BAD_INDEX':'使用段内从 1 起的序号，不能使用原批的序号。','BAD_SCHEMA':'检查字段、段号和覆盖范围，不要混用格式。',
 'AMBIGUOUS':'回执存在相互矛盾的标记或重复字段，重新核实本段。','OVERFLOW':'缩短单次写入并逐段保存。'
}

def allowed(typ,empty):
    if empty:
        return ('P',)
    return ('S','P') if typ=='historical_remnant' else ('D','S','P')


def evidence_error(typ,status,refs,rows,targets):
    if not isinstance(typ,str) or typ not in TYPES.values():
        return 'BAD_TYPE'
    if not isinstance(refs,list) or not all(isinstance(k,str) and k in rows for k in refs):
        return 'BAD_REFS'
    if len(set(refs))!=len(refs) or not targets<=set(refs):
        return 'BAD_REFS'
    if typ in TWO and len(refs)<2:
        return 'MISSING_PAIR'
    empty=any(not rows[k][4].strip() for k in refs)
    if not isinstance(status,str) or status not in LEVELS.values():
        return 'BAD_LEVEL'
    if status not in [LEVELS[c] for c in allowed(typ,empty)]:
        return 'EMPTY_EVIDENCE' if empty else 'BAD_LEVEL'


def constraints(view):
    empty=[r[0] for r in view['records'] if not r[4].strip()]
    return dict(empty_text_keys=empty,if_any_ref_empty=list(allowed(None,True)),
                historical_levels=list(allowed('historical_remnant',False)),reason_max=LIMIT)


def instructions():
    return (ADVICE['EMPTY_EVIDENCE']+' 此规则包括自动加入的直接端点与所有附加证据。'
            +ADVICE['MISSING_PAIR']+ADVICE['BAD_REFS']+ADVICE['BAD_LEVEL']+ADVICE['BAD_REASON']+
            '必须逐项核实。没有意见也需要显式 marks 或 ranges。重派时只判断新的 units，序号重新从 1 开始。')

"""VFL 0.5.30 Whole regression probes. Pass a trusted extracted suite root.
All workbooks and run directories are synthetic and temporary. No model is used.
Exit 1 means at least one tested behavior still needs attention.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook

DECLARATION = {
    "status": "complete", "reviewed_all": True,
    "checks": dict(duplicate="done", conflict="done", historical_remnant="done"),
    "global_check": "done", "scope_notes": "Synthetic protocol check",
    "conclusion": "Synthetic test only", "limitations": []
}


def write(run, name, data):
    path = run / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(root, name):
    run = root / name
    source = root / (name + ".xlsx")
    book = Workbook()
    sheet = book.active
    sheet.title = "vmm_planner"
    for row in BASE:
        sheet.append(row)
    sheet.append([None, "FL_MAIN", "DMA", "FL_MODE", "操作模式"])
    for i in range(12):
        text = "当 MODE=1 时，DMA_CTRL " + ("允许写入" if i == 0 else "禁止写入") if i < 2 else f"检查通道 {i} 的状态"
        sheet.append([None, None, None, None, None, f"TP_{i}", text])
    book.save(source)
    layout = v.start(source, run)
    if not layout["auto_core_layout_confirmed"]:
        raise RuntimeError("Baseline header rejected")
    result = v.build(run, layout["auto_core_mapping"])
    if result["route"] != "whole":
        raise RuntimeError("Expected Whole routing")
    return run


def scan(run):
    count = v.index_status(run)["page_count"]
    rows = [row for page in range(1, count + 1) for row in v.index_page(run, page)["entries"]]
    return {row[4]: row for row in rows}


def save_ledger(run, items):
    v.save_candidate_ledger(run, write(run, "ledger.input.json", {
        "schema_version": "whole-candidate-ledger-input/1", "candidates": items}))


def finalize(run, decisions, findings, identity, updates, declaration=DECLARATION):
    v.save_candidate_decisions(run, write(run, "decisions.input.json", {
        "schema_version": "whole-candidate-decisions-input/1", "additional_candidates": [],
        "decisions": decisions, "findings": findings}))
    v.save_findings_draft(run, write(run, "identity.input.json", {
        "schema_version": "whole-findings-persist-input/1", "record_identity": identity}))
    v.plan_evidence(run)
    apply(run, updates, declaration)


def apply(run, updates, declaration):
    v.apply_answer_batch(run, write(run, "batch.input.json", {
        "updates": updates, "declaration": declaration}))


def outcome(run):
    path = run / "answer.json"
    result = v.check_answer(run, path)
    if not result["valid"]:
        return False, str(result["errors"][:1])
    done = v.finish(run, path)
    return done["declared_review_complete"], "declared_review_complete=" + str(done["declared_review_complete"])


def no_stages(run):
    # Simulate an agent writing a completion declaration before any scan.
    path = run / "answer.json"
    write(run, path.name, {**read(path), **DECLARATION})
    try:
        complete, detail = outcome(run)
    except ValueError as exc:
        return True, str(exc)
    return not complete, "index_coverage_ratio=" + str(read(run / "retrieval.metrics.json")["index_coverage_ratio"]) + ", " + detail


def repair(run):
    scan(run)
    save_ledger(run, [])
    v.show_review_hints(run)
    try:
        finalize(run, [], [], {}, [], {**DECLARATION, "scope_notes": ""})
    except ValueError as exc:
        if "scope_notes" not in str(exc):
            raise
    else:
        check = v.check_answer(run, run / "answer.json")
        if check["valid"] or "scope_notes" not in str(check["errors"]):
            return False, "unexpected first preflight: " + str(check.get("errors"))
    try:
        apply(run, [], DECLARATION)
    except ValueError as exc:
        return False, "scope_notes corrected, retry rejected: " + str(exc)
    return outcome(run)


def conflict(run, both):
    rows = scan(run)
    left, right = rows["TP_0"], rows["TP_1"]
    pair = [left[0], right[0]]
    save_ledger(run, [dict(candidate_key="C1", signal="possible_conflict", record_keys=pair,
                           trigger="MODE=1 时 DMA_CTRL 写入要求相反")])
    v.show_review_hints(run)
    keys = pair if both else pair[:1]
    identity = {r[0]: dict(raw_id=r[4], role=r[1], parent_key=r[3], source_refs=r[5])
                for r in (left, right) if r[0] in keys}
    evidence = ([dict(record_key=r[0], quote=r[6]) for r in (left, right)] if both
                else [dict(record_key=left[0], field="raw_id", quote="TP_0")])
    try:
        finalize(run, [dict(candidate_key="C1", disposition="REPORT", finding_key="F1")],
                 [dict(finding_key="F1", type="conflict", status="definite", priority="P1",
                       record_keys=keys, context_record_keys=[], reason="两条要求对同一条件下写入的定义相互冲突")],
                 identity, [dict(finding_key="F1", evidence=evidence)])
        complete, detail = outcome(run)
    except ValueError as exc:
        return not both, str(exc)
    if complete and not both:
        finding = read(run / "report" / "review.json")["findings"][0]
        detail += ", " + finding["priority"] + " evidence=" + str([e["quote"] for e in finding["evidence"]])
        return finding["status"] != "definite", detail
    return complete == both, detail


def out_of_order(run):
    v.index_status(run, page_size=5)
    v.index_page(run, 1, page_size=5)
    try:
        v.index_page(run, 3, page_size=5)
    except ValueError:
        pass  # Rejecting an unexpected page before recording it is also safe.
    v.index_page(run, 2, page_size=5)
    try:
        save_ledger(run, [])
    except ValueError:
        try:
            v.index_page(run, 3, page_size=5)
            save_ledger(run, [])
        except ValueError as exc:
            return False, str(exc)
    return True, "scan recovered"


def condition(run):
    relation = ix.relation({"text": "if mode=1, when reset=1, DMA allow write"},
                           {"text": "if mode=1, when reset=0, DMA forbid write"})
    return relation in ("exclusive", "unknown"), "opposite reset conditions classified as " + relation


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path, help="Extracted directory containing vfl-workflow")
    scripts = parser.parse_args().suite.resolve() / "vfl-workflow" / "scripts"
    if not (scripts / "vfl_small.py").is_file():
        parser.error("Cannot locate vfl-workflow/scripts/vfl_small.py")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(scripts))
    import vfl_small as v
    import vfl_index as ix
    from vfl_excel import BASE

    probes = [("valid_two_sided_control", lambda r: conflict(r, True)),
              ("reject_missing_stages", no_stages), ("recover_failed_preflight", repair),
              ("reject_one_sided_id_only", lambda r: conflict(r, False)),
              ("recover_out_of_order_pages", out_of_order), ("nested_condition", condition)]
    failures = 0
    for name, check in probes:
        with tempfile.TemporaryDirectory() as root:
            ok, message = check(prepare(Path(root), name))
            print("PASS" if ok else "FAIL", name, message)
            failures += int(not ok)
    print(f"{failures} of {len(probes)} checks failed")
    sys.exit(int(failures > 0))

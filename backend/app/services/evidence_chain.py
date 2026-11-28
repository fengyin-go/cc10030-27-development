"""事故证据链台账：日志修订版本、结案证据回执与补充证据单的共享读写逻辑。

值班员更正航海日志时，每一次更正都追加一份修订版本；调查员提交结案时，
结案证据回执把当时引用的日志版本逐字快照固定下来，之后日志再更正也不影响
回执复核。补充证据单走独立队列，由调查员复核后采纳或退回。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

ADOPT_NONE = "暂无办理采用"


def now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def accident_no_of(accident: dict[str, Any]) -> str:
    """事故的业务编号：优先取登记的事故编号，缺省按行号拼 I+id。"""
    return str(accident.get("事故编号") or f"I{accident.get('id', '')}")


def find_accident(accident_no: str) -> dict[str, Any] | None:
    """按事故编号查找事故记录，兼容编号键、行号和备注说明里的编号。"""
    no = str(accident_no).strip()
    if not no:
        return None
    for row in store.rows("accident_log"):
        if str(row.get("事故编号", "")) == no:
            return row
    digits = no.lstrip("Ii")
    if digits.isdigit():
        found = store.find("accident_log", int(digits))
        if found is not None:
            return found
    for row in store.rows("accident_log"):
        if no in str(row.get("备注说明", "")):
            return row
    return None


def find_log(log_id: str | int) -> dict[str, Any] | None:
    try:
        entry_id = int(str(log_id).strip())
    except (ValueError, TypeError):
        return None
    return store.find("voyage_log", entry_id)


def log_revisions(log_id: str | int) -> list[dict[str, Any]]:
    lid = str(log_id).strip()
    rows = [row for row in store.rows("log_revision") if str(row.get("日志编号", "")) == lid]
    return sorted(rows, key=lambda row: int(row.get("id", 0)))


def find_revision(log_id: str | int, version_no: str) -> dict[str, Any] | None:
    ver = str(version_no).strip()
    for row in log_revisions(log_id):
        if str(row.get("版本号", "")) == ver:
            return row
    return None


def find_revision_by_position(log_id: str | int, position: str) -> dict[str, Any] | None:
    """按船位经纬度找最近一份内容一致的修订版本。"""
    pos = str(position).strip()
    matches = [
        row for row in log_revisions(log_id)
        if str(row.get("船位经纬度", "")).strip() == pos
    ]
    return matches[-1] if matches else None


def next_revision_no(log_id: str | int) -> str:
    seq = 0
    for row in log_revisions(log_id):
        ver = str(row.get("版本号", ""))
        if ver.startswith("V") and ver[1:].isdigit():
            seq = max(seq, int(ver[1:]))
    return f"V{seq + 1}"


def canonical_snapshot(log_entry: dict[str, Any], revision: dict[str, Any]) -> str:
    """日志某一版本的逐字原文：结案回执照此留存，复核时逐字比对。"""
    return "｜".join([
        f"日志编号{log_entry.get('id', '')}",
        f"版本{revision.get('版本号', '')}",
        f"航次编号{log_entry.get('航次编号', '')}",
        f"记录时刻{log_entry.get('记录时刻', '')}",
        f"船位经纬度{revision.get('船位经纬度', '')}",
        f"事件描述{revision.get('事件描述', '')}",
        f"值班人员{log_entry.get('值班人员', '')}",
        f"修订人{revision.get('修订人', '')}",
    ])


def _next_code(module: str, field: str, prefix: str) -> str:
    seq = 0
    for row in store.rows(module):
        code = str(row.get(field, ""))
        if code.startswith(prefix) and code[len(prefix):].isdigit():
            seq = max(seq, int(code[len(prefix):]))
    return f"{prefix}{seq + 1:04d}"


def next_revision_code() -> str:
    return _next_code("log_revision", "修订编号", "REV-")


def next_evidence_no() -> str:
    return _next_code("supplementary_evidence", "证据单号", "SE-")


def append_revision(
    log_entry: dict[str, Any],
    *,
    position: str,
    description: str,
    operator: str,
    revised_at: str = "",
) -> dict[str, Any]:
    """追加一份日志修订版本，并把日志条目更新到最新内容。

    已被结案或补充证据采纳的旧版本保留原状态和原文，结案引用快照不动。
    """
    log_id = log_entry.get("id")
    for row in log_revisions(log_id):
        if row.get("status") == "在册":
            row["status"] = "已取代"
            row["pending"] = False
    rows = store.rows("log_revision")
    revision = {
        "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        "status": "在册",
        "pending": True,
        "abnormal": False,
        "修订编号": next_revision_code(),
        "日志编号": str(log_id),
        "版本号": next_revision_no(log_id),
        "船位经纬度": str(position).strip(),
        "事件描述": str(description).strip() or str(log_entry.get("事件描述", "")),
        "修订人": str(operator).strip(),
        "修订时间": str(revised_at).strip() or now_stamp(),
        "采纳办理": ADOPT_NONE,
    }
    revision["原文快照"] = canonical_snapshot(log_entry, revision)
    rows.append(revision)
    # 日志条目更新到最新内容；结案引用保留结案时实际引用的内容，不随更正改写
    log_entry["船位经纬度"] = revision["船位经纬度"]
    log_entry["事件描述"] = revision["事件描述"]
    return revision


def ensure_initial_revision(log_entry: dict[str, Any]) -> dict[str, Any]:
    """老日志还没有修订版本时，按当前内容补一份 V1，保证结案有版本可引。"""
    revisions = log_revisions(log_entry.get("id"))
    if revisions:
        return revisions[-1]
    return append_revision(
        log_entry,
        position=str(log_entry.get("船位经纬度", "")),
        description=str(log_entry.get("事件描述", "")),
        operator=str(log_entry.get("值班人员", "")) or "值班员",
        revised_at=str(log_entry.get("记录时刻", "")),
    )


def receipts_for_accident(accident_no: str) -> list[dict[str, Any]]:
    no = str(accident_no).strip()
    return [row for row in store.rows("closure_receipt") if str(row.get("事故编号", "")) == no]


def find_receipt(closure_no: str) -> dict[str, Any] | None:
    no = str(closure_no).strip()
    for row in store.rows("closure_receipt"):
        if str(row.get("结案号", "")) == no:
            return row
    return None


def next_closure_no(accident_no: str) -> str:
    seq = len(receipts_for_accident(accident_no)) + 1
    candidate = f"JA-{accident_no}-{seq:02d}"
    while find_receipt(candidate) is not None:
        seq += 1
        candidate = f"JA-{accident_no}-{seq:02d}"
    return candidate


def issue_closure_receipt(
    accident: dict[str, Any],
    log_entry: dict[str, Any],
    *,
    investigator: str = "",
    closure_no: str = "",
    version_no: str = "",
    submitted_at: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """为事故结案生成证据回执：把引用的日志版本逐字快照固定下来。

    同一个结案号只出一份回执、只引用同一日志的一份版本；
    同一日志的同一版本不能被两次结案重复引用。
    """
    accident_no = accident_no_of(accident)
    closure_no = str(closure_no).strip() or next_closure_no(accident_no)
    if find_receipt(closure_no) is not None:
        return None, f"结案号 {closure_no} 已存在，同一个结案只能提交同一日志的一份版本"
    if str(version_no).strip():
        revision = find_revision(log_entry.get("id"), str(version_no).strip())
        if revision is None:
            return None, f"日志 {log_entry.get('id')} 没有版本 {version_no}，结案回执引用的日志版本必须能逐字复核"
    else:
        revision = ensure_initial_revision(log_entry)
    for row in receipts_for_accident(accident_no):
        if (str(row.get("日志编号", "")) == str(log_entry.get("id"))
                and str(row.get("引用版本号", "")) == str(revision.get("版本号", ""))):
            return None, (
                f"日志 {log_entry.get('id')} 的 {revision.get('版本号')} 已被结案 {row.get('结案号')} 引用，"
                "同一个结案只能提交同一日志的一份版本"
            )
    rows = store.rows("closure_receipt")
    receipt = {
        "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        "status": "在途",
        "pending": True,
        "abnormal": False,
        "结案号": closure_no,
        "事故编号": accident_no,
        "日志编号": str(log_entry.get("id")),
        "引用版本号": str(revision.get("版本号", "")),
        "引用船位": str(revision.get("船位经纬度", "")),
        "引用原文": str(revision.get("原文快照", "")),
        "调查员": str(investigator).strip() or "调查员",
        "送出时间": str(submitted_at).strip() or now_stamp(),
    }
    rows.append(receipt)
    # 版本标记为已被本次结案采纳，调查员能辨认哪份位置已纳入该结案
    revision["status"] = "已采纳"
    revision["pending"] = False
    revision["采纳办理"] = f"结案 {closure_no}"
    # 航海日志根据结案证据回执保留本次结案实际引用的内容
    log_entry["结案引用"] = f"{closure_no}/{revision.get('版本号')}：{revision.get('船位经纬度')}"
    # 事故原申请回写结案号，方便从事故找回结案回执
    accident.setdefault("结案号", closure_no)
    return receipt, ""


def verify_receipt_verbatim(receipt: dict[str, Any]) -> tuple[bool, str]:
    """逐字复核：结案回执引用的日志版本必须与在册修订原文一字不差。"""
    revision = find_revision(receipt.get("日志编号"), receipt.get("引用版本号"))
    if revision is None:
        return False, (
            f"日志 {receipt.get('日志编号')} 的 {receipt.get('引用版本号')} 未保存，"
            "结案回执无法逐字复核"
        )
    if str(receipt.get("引用原文", "")) != str(revision.get("原文快照", "")):
        return False, "结案回执引用原文与日志版本快照不一致"
    if str(receipt.get("引用船位", "")) != str(revision.get("船位经纬度", "")):
        return False, "结案回执引用船位与日志版本不一致"
    return True, (
        f"结案号 {receipt.get('结案号')} 引用日志{receipt.get('日志编号')}"
        f"的{receipt.get('引用版本号')}，原文可逐字复核"
    )

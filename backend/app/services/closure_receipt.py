"""结案证据回执领域服务：一个结案只引用同一日志的一份版本，引用原文逐字复核。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence_chain import (
    find_accident,
    find_log,
    issue_closure_receipt,
    verify_receipt_verbatim,
)


class ClosureReceiptService(BaseModuleService):
    MODULE = "closure_receipt"
    ENTITY = "结案回执"
    OPERATION_TERM = "复核回执"
    LIST_FIELDS = ["结案号", "事故编号", "日志编号", "引用版本号", "引用船位", "引用原文", "调查员", "送出时间"]
    REQUIRED_FIELDS = ["事故编号", "日志编号", "调查员"]
    STATUS_ORDER = ["在途", "已送达", "已复核", "已归档"]
    ACTION_RULES = {"确认送达": "已送达", "复核回执": "已复核", "归档回执": "已归档"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        accident = find_accident(str(values.get("事故编号") or ""))
        if accident is None:
            return None, [f"事故 {values.get('事故编号')} 不存在，无法生成结案回执"]
        log_entry = find_log(values.get("日志编号"))
        if log_entry is None:
            return None, [f"航海日志 {values.get('日志编号')} 不存在，无法生成结案回执"]
        receipt, error = issue_closure_receipt(
            accident,
            log_entry,
            investigator=str(values.get("调查员") or ""),
            closure_no=str(values.get("结案号") or ""),
            version_no=str(values.get("引用版本号") or ""),
            submitted_at=str(values.get("送出时间") or ""),
        )
        if receipt is None:
            return None, [error]
        return receipt, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 复核回执时逐字比对引用的日志版本，对不上不允许复核通过
        if action == "复核回执":
            receipt = self.get_entry(entry_id)
            if receipt is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            ok, message = verify_receipt_verbatim(receipt)
            if not ok:
                return None, f"复核失败：{message}"
            result, msg = super().run_action(entry_id, action)
            return result, f"{msg}：{message}"
        return super().run_action(entry_id, action)

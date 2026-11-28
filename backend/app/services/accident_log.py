"""事故记录领域服务：提交结案时生成证据回执，把引用的日志版本逐字固定。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence_chain import (
    accident_no_of,
    find_log,
    issue_closure_receipt,
    receipts_for_accident,
)


class AccidentLogService(BaseModuleService):
    MODULE = "accident_log"
    ENTITY = "事故记录"
    OPERATION_TERM = "确认事故"
    LIST_FIELDS = ["发生时间", "发生海域", "涉事船舶", "事故等级", "人员伤亡", "污染情况", "上报时间", "备注说明"]
    REQUIRED_FIELDS = ["发生时间", "发生海域", "涉事船舶"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已结案"]
    ACTION_RULES = {"确认事故": "已确认", "补充证据": "待确认", "提交结案": "已结案"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action != "提交结案":
            return super().run_action(entry_id, action)
        accident = self.get_entry(entry_id)
        if accident is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        accident_no = accident_no_of(accident)
        # 幂等：同一个结案只能提交同一日志的一份版本，已送出结案不重复生成回执
        existing = receipts_for_accident(accident_no)
        if existing:
            receipt = existing[0]
            return accident, (
                f"事故 {accident_no} 已送出结案（结案号 {receipt.get('结案号')}，"
                f"引用日志{receipt.get('日志编号')}的{receipt.get('引用版本号')}：{receipt.get('引用船位')}），"
                "同一个结案只能提交同一日志的一份版本"
            )
        result, msg = super().run_action(entry_id, action)
        if result is None:
            return None, msg
        log_id = str(accident.get("关联日志编号", "")).strip()
        log_entry = find_log(log_id) if log_id else None
        if log_entry is None:
            return result, f"{msg}（未关联航海日志，未生成结案回执）"
        receipt, error = issue_closure_receipt(accident, log_entry)
        if receipt is None:
            return None, f"结案失败：{error}"
        return result, (
            f"{msg}，结案回执 {receipt['结案号']} 已生成："
            f"引用日志{receipt['日志编号']}的{receipt['引用版本号']}（{receipt['引用船位']}），回执在途"
        )

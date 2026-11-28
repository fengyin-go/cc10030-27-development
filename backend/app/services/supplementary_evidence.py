"""补充证据单领域服务：更正后的新坐标送调查员复核的独立办理队列。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence_chain import (
    ADOPT_NONE,
    accident_no_of,
    find_accident,
    find_log,
    find_receipt,
    find_revision_by_position,
    next_evidence_no,
    now_stamp,
)
from app.store import store


class SupplementaryEvidenceService(BaseModuleService):
    MODULE = "supplementary_evidence"
    ENTITY = "补充证据单"
    OPERATION_TERM = "采纳证据"
    LIST_FIELDS = ["证据单号", "事故编号", "关联结案号", "日志编号", "新船位经纬度", "提交人", "提交时间", "复核意见"]
    REQUIRED_FIELDS = ["事故编号", "关联结案号", "日志编号", "新船位经纬度", "提交人"]
    STATUS_ORDER = ["待复核", "已采纳", "已退回", "已归档"]
    ACTION_RULES = {"采纳证据": "已采纳", "退回证据": "已退回", "归档证据": "已归档"}
    NEGATIVE_ACTIONS = ["退回证据"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        accident_no = str(values.get("事故编号") or "").strip()
        accident = find_accident(accident_no)
        if accident is None:
            return None, [f"事故 {accident_no} 不存在，无法提交补充证据"]
        closure_no = str(values.get("关联结案号") or "").strip()
        receipt = find_receipt(closure_no)
        if receipt is None:
            return None, [f"结案回执 {closure_no} 不存在，请从事故原申请找回结案回执"]
        if str(receipt.get("事故编号", "")) != accident_no_of(accident):
            return None, [f"结案 {closure_no} 属于事故 {receipt.get('事故编号')}，与 {accident_no_of(accident)} 对不上"]
        log_entry = find_log(values.get("日志编号"))
        if log_entry is None:
            return None, [f"航海日志 {values.get('日志编号')} 不存在，无法提交补充证据"]
        position = str(values.get("新船位经纬度") or "").strip()
        revision = find_revision_by_position(log_entry.get("id"), position)
        if revision is None:
            return None, [f"新坐标未保存在日志 {log_entry.get('id')} 的修订版本中，请先在日志修订页完成更正"]
        if str(revision.get("采纳办理", "")).startswith("结案"):
            return None, [f"坐标 {position} 已被{revision.get('采纳办理')}采用，不能作为新坐标重复提交"]
        for row in store.rows(self.MODULE):
            if (str(row.get("关联结案号", "")) == closure_no
                    and str(row.get("日志编号", "")) == str(log_entry.get("id"))
                    and str(row.get("新船位经纬度", "")).strip() == position
                    and row.get("status") in ("待复核", "已采纳")):
                return None, [f"坐标 {position} 已随补充证据单 {row.get('证据单号')} 送复核，请勿重复提交"]
        entry, _ = super().create_entry(values)
        entry["证据单号"] = next_evidence_no()
        entry["事故编号"] = accident_no_of(accident)
        entry["日志编号"] = str(log_entry.get("id"))
        entry["提交时间"] = str(values.get("提交时间") or "").strip() or now_stamp()
        entry["复核意见"] = "待调查员复核"
        revision["采纳办理"] = f"补充证据单 {entry['证据单号']}（待复核）"
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action not in ("采纳证据", "退回证据"):
            return super().run_action(entry_id, action)
        sheet = self.get_entry(entry_id)
        if sheet is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        revision = find_revision_by_position(sheet.get("日志编号"), sheet.get("新船位经纬度"))
        result, msg = super().run_action(entry_id, action)
        if result is None:
            return None, msg
        if action == "采纳证据":
            result["复核意见"] = "调查员复核通过，新坐标已采纳"
            if revision is not None:
                revision["status"] = "已采纳"
                revision["pending"] = False
                revision["采纳办理"] = f"补充证据单 {sheet.get('证据单号')}（已采纳）"
            return result, f"{msg}，日志{sheet.get('日志编号')}的新坐标已纳入补充证据"
        result["复核意见"] = "调查员退回，新坐标未采纳"
        if revision is not None and str(revision.get("采纳办理", "")).startswith("补充证据单"):
            revision["采纳办理"] = ADOPT_NONE
        return result, msg

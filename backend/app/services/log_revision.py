"""日志修订领域服务：值班员每次更正追加一份版本，结案引用过的原文保留可回查。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence_chain import append_revision, find_log


class LogRevisionService(BaseModuleService):
    MODULE = "log_revision"
    ENTITY = "修订记录"
    OPERATION_TERM = "封存版本"
    LIST_FIELDS = ["修订编号", "日志编号", "版本号", "船位经纬度", "事件描述", "修订人", "修订时间", "采纳办理"]
    REQUIRED_FIELDS = ["日志编号", "船位经纬度", "修订人"]
    STATUS_ORDER = ["在册", "已采纳", "已取代", "已封存"]
    ACTION_RULES = {"封存版本": "已封存"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        log_entry = find_log(values.get("日志编号"))
        if log_entry is None:
            return None, [f"航海日志 {values.get('日志编号')} 不存在，无法登记修订"]
        revision = append_revision(
            log_entry,
            position=str(values.get("船位经纬度") or ""),
            description=str(values.get("事件描述") or ""),
            operator=str(values.get("修订人") or ""),
            revised_at=str(values.get("修订时间") or ""),
        )
        return revision, []

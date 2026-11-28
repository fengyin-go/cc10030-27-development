"""事故证据链台账测试：日志修订历史、结案证据回执与补充证据单。

场景主线：事故 I17 已送出结案（回执在途，引用日志4的V1：东经121.1），
值班员随后在日志修订页把东经121.1更正为121.3，调查员重新进入复核时，
原证据与原更正都要能回查，新坐标走补充证据单独立队列送复核。
"""
from __future__ import annotations

from app.services.accident_log import AccidentLogService
from app.services.closure_receipt import ClosureReceiptService
from app.services.evidence_chain import (
    ADOPT_NONE,
    find_receipt,
    find_revision,
    receipts_for_accident,
    verify_receipt_verbatim,
)
from app.services.log_revision import LogRevisionService
from app.services.supplementary_evidence import SupplementaryEvidenceService
from app.services.voyage_log import VoyageLogService
from app.store import store


def _create_log(position="北纬31.2 东经121.1", description="事故I17发生时船位记录"):
    svc = VoyageLogService()
    entry, missing = svc.create_entry({
        "航次编号": "VOYA-0001",
        "记录时刻": "2026-11-27 08:00",
        "船位经纬度": position,
        "事件描述": description,
        "值班人员": "值班员甲",
    })
    assert entry is not None, f"登记日志失败: {missing}"
    return entry


def _create_accident(log_id, accident_no):
    svc = AccidentLogService()
    entry, missing = svc.create_entry({
        "发生时间": "2026-11-27",
        "发生海域": "东海海域",
        "涉事船舶": "远洋轮1号",
    })
    assert entry is not None, f"登记事故失败: {missing}"
    entry["事故编号"] = accident_no
    entry["关联日志编号"] = str(log_id)
    return entry


class TestSeedClosureScenario:
    """种子数据：事故 I17 的结案回执在途，引用日志4的V1（东经121.1）。"""

    def test_seed_receipt_verbatim(self):
        receipt = find_receipt("JA-I17-01")
        assert receipt is not None, "事故 I17 的结案回执应已送出"
        assert receipt["status"] == "在途"
        assert "121.1" in receipt["引用船位"]
        ok, msg = verify_receipt_verbatim(receipt)
        assert ok, msg

    def test_seed_revision_adopted_by_closure(self):
        v1 = find_revision(4, "V1")
        assert v1 is not None and "121.1" in v1["船位经纬度"]
        assert v1["status"] == "已采纳"
        assert "JA-I17-01" in v1["采纳办理"]
        log = store.find("voyage_log", 4)
        assert "121.1" in log["结案引用"], "日志应保留结案实际引用的内容"


class TestRevisionKeepsClosureOriginal:
    """值班员更正日志后，结案引用过的原文仍可逐字回查。"""

    def test_correction_preserves_closed_version(self):
        # 值班员在日志修订页把东经121.1改为121.3
        svc = LogRevisionService()
        revision, err = svc.create_entry({
            "日志编号": "4",
            "船位经纬度": "北纬31.2 东经121.3",
            "事件描述": "事故I17发生时船位记录（位置更正）",
            "修订人": "值班员乙",
        })
        assert revision is not None, err
        assert revision["版本号"] == "V2"
        assert revision["status"] == "在册"
        log = store.find("voyage_log", 4)
        assert log["船位经纬度"] == "北纬31.2 东经121.3"
        # 结案回执仍引用当时的版本，可逐字复核
        receipt = find_receipt("JA-I17-01")
        assert receipt["引用版本号"] == "V1"
        assert "121.1" in receipt["引用船位"]
        ok, msg = verify_receipt_verbatim(receipt)
        assert ok, msg
        # 更正前后位置分别被哪次办理采用，都能回查
        v1 = find_revision(4, "V1")
        assert v1["status"] == "已采纳"
        assert "结案 JA-I17-01" in v1["采纳办理"]
        v2 = find_revision(4, "V2")
        assert v2["采纳办理"] == ADOPT_NONE
        # 日志保留结案实际引用内容，不随更正改写
        assert "121.1" in log["结案引用"]

    def test_revision_unknown_log_rejected(self):
        svc = LogRevisionService()
        revision, err = svc.create_entry({"日志编号": "999", "船位经纬度": "x", "修订人": "y"})
        assert revision is None
        assert err


class TestClosureReceiptRules:
    """结案规则：一个结案只提交同一日志的一份版本，回执可逐字复核。"""

    def test_close_accident_generates_receipt_once(self):
        log = _create_log()
        accident = _create_accident(log["id"], "I-T100")
        svc = AccidentLogService()
        result, msg = svc.run_action(accident["id"], "提交结案")
        assert result is not None, msg
        assert result["status"] == "已结案"
        receipts = receipts_for_accident("I-T100")
        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt["日志编号"] == str(log["id"])
        assert receipt["引用版本号"] == "V1"
        assert receipt["status"] == "在途"
        ok, _ = verify_receipt_verbatim(receipt)
        assert ok
        # 重复提交结案不生成第二份回执
        again, msg2 = svc.run_action(accident["id"], "提交结案")
        assert again is not None
        assert "同一个结案只能提交同一日志的一份版本" in msg2
        assert len(receipts_for_accident("I-T100")) == 1

    def test_same_version_cannot_close_twice(self):
        log = _create_log()
        _create_accident(log["id"], "I-T101")
        svc = ClosureReceiptService()
        receipt, err = svc.create_entry({
            "事故编号": "I-T101", "日志编号": str(log["id"]), "调查员": "调查员甲",
        })
        assert receipt is not None, err
        dup, err2 = svc.create_entry({
            "事故编号": "I-T101", "日志编号": str(log["id"]), "调查员": "调查员甲",
        })
        assert dup is None
        assert any("同一个结案只能提交同一日志的一份版本" in str(item) for item in err2)

    def test_verbatim_review_action(self):
        log = _create_log()
        _create_accident(log["id"], "I-T102")
        svc = ClosureReceiptService()
        receipt, err = svc.create_entry({
            "事故编号": "I-T102", "日志编号": str(log["id"]), "调查员": "调查员甲",
        })
        assert receipt is not None, err
        result, msg = svc.run_action(receipt["id"], "复核回执")
        assert result is not None, msg
        assert result["status"] == "已复核"

    def test_tampered_receipt_fails_review(self):
        log = _create_log()
        _create_accident(log["id"], "I-T103")
        svc = ClosureReceiptService()
        receipt, err = svc.create_entry({
            "事故编号": "I-T103", "日志编号": str(log["id"]), "调查员": "调查员甲",
        })
        assert receipt is not None, err
        receipt["引用原文"] = "被篡改的原文"
        result, msg = svc.run_action(receipt["id"], "复核回执")
        assert result is None
        assert "复核失败" in msg


class TestSupplementaryEvidence:
    """补充证据单：新坐标送调查员复核，走独立办理队列。"""

    def _prepare(self, accident_no, new_position):
        log = _create_log()
        accident = _create_accident(log["id"], accident_no)
        AccidentLogService().run_action(accident["id"], "提交结案")
        receipt = receipts_for_accident(accident_no)[0]
        LogRevisionService().create_entry({
            "日志编号": str(log["id"]),
            "船位经纬度": new_position,
            "事件描述": "位置更正",
            "修订人": "值班员乙",
        })
        return log, receipt

    def test_new_coordinate_goes_to_review_queue(self):
        log, receipt = self._prepare("I-T200", "北纬31.2 东经121.9")
        svc = SupplementaryEvidenceService()
        sheet, err = svc.create_entry({
            "事故编号": "I-T200",
            "关联结案号": receipt["结案号"],
            "日志编号": str(log["id"]),
            "新船位经纬度": "北纬31.2 东经121.9",
            "提交人": "值班员乙",
        })
        assert sheet is not None, err
        assert sheet["status"] == "待复核"
        v2 = find_revision(log["id"], "V2")
        assert sheet["证据单号"] in v2["采纳办理"]
        # 调查员采纳后，更正后位置标记被补充证据单采用
        result, msg = svc.run_action(sheet["id"], "采纳证据")
        assert result is not None, msg
        assert result["status"] == "已采纳"
        assert v2["status"] == "已采纳"
        assert "已采纳" in v2["采纳办理"]
        # 结案回执仍引用当时的121.1，不受补充证据影响
        assert "121.1" in find_receipt(receipt["结案号"])["引用船位"]

    def test_reject_evidence_restores_revision_note(self):
        log, receipt = self._prepare("I-T201", "北纬31.2 东经121.8")
        svc = SupplementaryEvidenceService()
        sheet, err = svc.create_entry({
            "事故编号": "I-T201",
            "关联结案号": receipt["结案号"],
            "日志编号": str(log["id"]),
            "新船位经纬度": "北纬31.2 东经121.8",
            "提交人": "值班员乙",
        })
        assert sheet is not None, err
        result, msg = svc.run_action(sheet["id"], "退回证据")
        assert result is not None, msg
        assert result["status"] == "已退回"
        v2 = find_revision(log["id"], "V2")
        assert v2["采纳办理"] == ADOPT_NONE

    def test_evidence_requires_saved_revision(self):
        log, receipt = self._prepare("I-T202", "北纬31.2 东经121.7")
        svc = SupplementaryEvidenceService()
        sheet, err = svc.create_entry({
            "事故编号": "I-T202",
            "关联结案号": receipt["结案号"],
            "日志编号": str(log["id"]),
            "新船位经纬度": "北纬30.0 东经120.0",
            "提交人": "值班员乙",
        })
        assert sheet is None
        assert any("日志修订" in str(item) for item in err)

    def test_evidence_requires_known_closure(self):
        log = _create_log()
        _create_accident(log["id"], "I-T203")
        svc = SupplementaryEvidenceService()
        sheet, err = svc.create_entry({
            "事故编号": "I-T203",
            "关联结案号": "JA-NONE-99",
            "日志编号": str(log["id"]),
            "新船位经纬度": "北纬31.2 东经121.1",
            "提交人": "值班员乙",
        })
        assert sheet is None
        assert any("结案回执" in str(item) for item in err)

    def test_closed_coordinate_cannot_resubmit(self):
        log = _create_log()
        accident = _create_accident(log["id"], "I-T204")
        AccidentLogService().run_action(accident["id"], "提交结案")
        receipt = receipts_for_accident("I-T204")[0]
        svc = SupplementaryEvidenceService()
        sheet, err = svc.create_entry({
            "事故编号": "I-T204",
            "关联结案号": receipt["结案号"],
            "日志编号": str(log["id"]),
            "新船位经纬度": "北纬31.2 东经121.1",
            "提交人": "值班员乙",
        })
        assert sheet is None
        assert any("已被" in str(item) for item in err)

# S11 样本谱系 / 标本领用交接 验收场景测试。
#
# 完整复刻任务脚本：
# 1. 登记两份简称同为 S19 的样本，只为其中一份登记两条标本；
# 2. 谱系按原采集号筛出两条对应标本，同名来源分开展示；
# 3. 确认清单前改正来源号，旧领件号与换号原因仍可回查；
# 4. 勾选一份后由另一人移位另一份，旧清单不会把移位标本交给新收件人；
# 5. 同次交接重复提交（模拟回包丢失后重试）只写入一笔交接记录，样本页只查到一次；
# 另覆盖：选中标本自身归属变化时整笔拒绝、不得改交另一份；签收/补报台账。
import json
from contextlib import closing

import pytest

from app.seed import SEED_ROWS
from app.store import store
from app.services.sample import SampleService
from app.services.lineage import (
    LineageConflict,
    lineage_service,
)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """把全局 store 指向临时 sqlite，并建好表与种子集合。"""
    db_path = tmp_path / "s11-lineage.sqlite3"
    monkeypatch.setattr(store, "path", db_path)
    with closing(store.connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
        db.executemany(
            "INSERT OR IGNORE INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in SEED_ROWS.items()],
        )
    yield db_path


def _register_sample(**values):
    svc = SampleService()
    entry, missing = svc.create_entry(values)
    assert entry is not None, f"样本登记失败，缺字段：{missing}"
    return entry


def test_full_s11_scenario(isolated_db):
    # ---------- 1. 两份简称相同（S19）的样本，同一箱 ----------
    sample_a = _register_sample(
        样本编号="S19-YJ-01",
        样本类型="全血样本",
        采集日期="2026-11-20",
        简称="S19",
        原采集号="CJ-S19-A-001",
        来源号="LY-S19-OLD-A",
        领件号="LJ-S19-A-001",
        箱号="BOX-S19-01",
        经办人="林经办",
        来源="江北采血点",
        保存条件="2-8℃",
        负责人="林经办",
    )
    sample_b = _register_sample(
        样本编号="S19-YJ-02",
        样本类型="血清样本",
        采集日期="2026-11-20",
        简称="S19",
        原采集号="CJ-S19-B-002",
        来源号="LY-S19-B-02",
        领件号="LJ-S19-B-002",
        箱号="BOX-S19-01",
        经办人="周经办",
        来源="江南采血点",
        保存条件="-20℃",
        负责人="周经办",
    )
    assert sample_a["id"] != sample_b["id"]
    assert sample_a["简称"] == sample_b["简称"] == "S19"

    # ---------- 只为第一份样本登记两条标本 ----------
    made = lineage_service.create_specimens_linked({
        "sample_id": sample_a["id"],
        "items": [
            {"标本编号": "SPEC-S19-A-1", "制作方法": "石蜡切片",
             "保存位置": "BOX-S19-01-A柜", "负责人": "陈制作"},
            {"标本编号": "SPEC-S19-A-2", "制作方法": "冰冻切片",
             "保存位置": "BOX-S19-01-A柜", "负责人": "陈制作"},
        ],
    })
    assert made["ok"]
    sp1, sp2 = made["specimens"]
    assert sp1["来源样本ID"] == sample_a["id"] == sp2["来源样本ID"]
    assert sp1["当时样本编号"] == "S19-YJ-01"
    assert sp2["当时样本编号"] == "S19-YJ-01"
    assert sp1["原采集号"] == "CJ-S19-A-001"

    # ---------- 2. 谱系按原采集号筛出两条对应标本 ----------
    lineage = lineage_service.get_lineage({"原采集号": "CJ-S19-A-001"})
    nos = sorted(sp["标本编号"] for sp in lineage["specimens"])
    assert nos == ["SPEC-S19-A-1", "SPEC-S19-A-2"]
    assert len(lineage["groups"]) == 1
    assert lineage["groups"][0]["id"] == sample_a["id"]
    assert lineage["groups"][0]["标本数"] == 2

    # 不过滤时同名来源必须分成两个独立组，并给出同名提示。
    full = lineage_service.get_lineage()
    group_ids = {g["id"] for g in full["groups"]}
    assert {sample_a["id"], sample_b["id"]} <= group_ids
    s19_sources = next(g for g in full["same_name_sources"] if g["简称"] == "S19")
    assert sorted(s19_sources["sample_ids"]) == sorted([sample_a["id"], sample_b["id"]])
    group_a = next(g for g in full["groups"] if g["id"] == sample_a["id"])
    group_b = next(g for g in full["groups"] if g["id"] == sample_b["id"])
    assert group_a["same_short_name"] is True and group_b["same_short_name"] is True
    assert len(group_a["specimens"]) == 2
    assert group_b["specimens"] == []  # 第二份同名样本没有标本，不被并入

    # 标本 -> 样本双向清单可回查当时使用的样本编号。
    reverse = lineage_service.list_specimen_lineage({"简称": "S19"})
    by_no = {sp["标本编号"]: sp for sp in reverse["items"]}
    assert by_no["SPEC-S19-A-1"]["当时样本编号"] == "S19-YJ-01"
    assert by_no["SPEC-S19-A-2"]["source_sample_id"] == sample_a["id"]

    # ---------- 3. 确认清单前改正来源号，旧领件号 + 换号原因仍可见 ----------
    reason_text = "来源单位更换编号规则，原领件号作废后重编（换号）"
    renumber = lineage_service.correct_sample_source(sample_a["id"], {
        "新来源号": "LY-S19-NEW-A",
        "换号原因": reason_text,
        "操作人": "林经办",
    })
    assert renumber["ok"]
    event = renumber["event"]
    assert event["旧领件号"] == "LY-S19-OLD-A"
    assert event["旧来源号"] == "LY-S19-OLD-A"
    assert event["新来源号"] == "LY-S19-NEW-A"
    assert event["换号原因"] == reason_text

    refreshed = lineage_service.get_lineage({"原采集号": "CJ-S19-A-001"})
    group_a2 = refreshed["groups"][0]
    history = group_a2["改号记录"]
    assert history and history[-1]["旧领件号"] == "LY-S19-OLD-A"
    assert history[-1]["换号原因"] == reason_text
    # 标本制作时快照的旧来源号不受改号影响。
    for sp in group_a2["specimens"]:
        assert sp["当时样本编号"] == "S19-YJ-01"
    trace1 = lineage_service.specimen_trace(sp1["id"])
    assert trace1["specimen"]["当时来源号"] == "LY-S19-OLD-A"

    # 样本档案同时更正箱号（叙事中的“更正了箱号”）。
    box = lineage_service.correct_sample_box(sample_a["id"], {
        "新箱号": "BOX-S19-02", "更正原因": "原箱号登记有误", "操作人": "档案员",
    })
    assert box["event"]["旧箱号"] == "BOX-S19-01"
    assert box["sample"]["箱号"] == "BOX-S19-02"

    # ---------- 4. 勾选 SPEC-S19-A-1；另一人把另一份 SPEC-S19-A-2 移位 ----------
    pin_rev_1 = lineage_service.specimen_trace(sp1["id"])["specimen"]["revision"]
    move = lineage_service.relocate_specimen(sp2["id"], {
        "新位置": "3F-移位柜-B",
        "新收件人": "赵收件",
        "操作人": "王库管",
        "移位原因": "同箱标本分流移位",
    })
    assert move["ok"]
    assert move["specimen"]["当前收件人"] == "赵收件"
    assert move["specimen"]["保存位置"] == "3F-移位柜-B"
    assert move["event"]["旧收件人"] == ""
    # 被勾选的那一份归属未变。
    sp1_now = lineage_service.specimen_trace(sp1["id"])["specimen"]
    assert sp1_now["revision"] == pin_rev_1
    assert sp1_now.get("当前收件人") in ("", None)

    # 旧清单提交：只带勾选的 A-1（带勾选时 revision 指纹）与同一幂等键。
    idem_key = "S19-HO-KEY-0001"
    dispatch_payload = {
        "idempotency_key": idem_key,
        "operator": "林经办",
        "recipient": "标本制作室-陈制作",
        "purpose": "标本制作",
        "items": [{"specimen_id": sp1["id"], "revision": pin_rev_1}],
    }
    first = lineage_service.create_handover(dispatch_payload)
    assert first["ok"] and first["deduped"] is False
    ho = first["handover"]
    assert ho["标本数"] == 1
    assert [it["specimen_id"] for it in ho["items"]] == [sp1["id"]]
    assert ho["sample_id"] == sample_a["id"]
    assert ho["items"][0]["当时样本编号"] == "S19-YJ-01"

    # 移位后的另一份没有被自动交给新收件人：不在任何交接单里，归属仍是赵收件。
    sp2_trace = lineage_service.specimen_trace(sp2["id"])
    assert sp2_trace["handovers"] == []
    assert sp2_trace["current_destination"]["当前收件人"] == "赵收件"
    assert sp2_trace["current_destination"]["交接状态"] == "未交接"
    assert len(sp2_trace["relocate_history"]) == 1

    # 样本页只能查到这一次对应标本交接（按样本）。
    sample_hos = lineage_service.handovers_for_sample(sample_a["id"])
    assert len(sample_hos) == 1
    assert sample_hos[0]["id"] == ho["id"]
    assert {it["标本编号"] for it in sample_hos[0]["items"]} == {"SPEC-S19-A-1"}

    # ---------- 5. 断开回包后用同一幂等键重新提交 ----------
    retry = lineage_service.create_handover(dispatch_payload)
    assert retry["ok"] and retry["deduped"] is True
    assert retry["handover"]["id"] == ho["id"]
    sample_hos_after = lineage_service.handovers_for_sample(sample_a["id"])
    assert len(sample_hos_after) == 1  # 仍然只有一笔交接记录

    events = lineage_service.list_events({"sample_id": sample_a["id"]})["items"]
    dispatch_events = [e for e in events if e.get("kind") == "handover_dispatch"]
    assert len(dispatch_events) == 1  # 台账只同步一次
    ledger = lineage_service.sample_ledger(sample_a["id"])
    dispatch_ledger = [e for e in ledger["ledger"] if e["动作"] == "下发标本领用"]
    assert len(dispatch_ledger) == 1

    # 交接回包（标本制作确认）幂等。
    ack1 = lineage_service.ack_handover(ho["id"], {"操作人": "陈制作"})
    ack2 = lineage_service.ack_handover(ho["id"], {"操作人": "陈制作"})
    assert ack1["ok"] and ack1["handover"]["回包状态"] == "已回包"
    assert ack2["deduped"] is True

    # ---------- 经办人签收原件 / 另一份同名样本补报，来源可查 ----------
    receipt = lineage_service.record_receipt(sample_a["id"], {
        "type": "签收原件", "经办人": "林经办", "备注": "原件数量与清单一致",
    })
    assert receipt["sample"]["签收状态"] == "已签收原件"
    assert receipt["receipt"]["来源快照"]["原采集号"] == "CJ-S19-A-001"
    supplement = lineage_service.record_receipt(sample_b["id"], {
        "type": "补报", "经办人": "周经办", "补报内容": "缺少采集管标签照片，补传附件说明",
    })
    assert supplement["sample"]["签收状态"] == "已补报"
    ledger_b = lineage_service.sample_ledger(sample_b["id"])
    assert any(e["动作"] == "补报" for e in ledger_b["events"])

    # 全局交接列表按标本过滤也只能命中 A-1 那一笔。
    by_sp1 = lineage_service.list_handovers({"specimen_id": str(sp1["id"])})["items"]
    by_sp2 = lineage_service.list_handovers({"specimen_id": str(sp2["id"])})["items"]
    assert len(by_sp1) == 1
    assert by_sp2 == []


def test_selected_specimen_ownership_change_blocks_whole_handover(isolated_db):
    """选中标本在提交前被他人移位（归属变化）：拒绝整笔，不得改交同样本另一份。"""
    sample = _register_sample(
        样本编号="S19-CONFLICT", 样本类型="样本", 采集日期="2026-12-01",
        简称="S19", 原采集号="CJ-CONFLICT-1", 箱号="BOX-C", 经办人="林经办",
    )
    made = lineage_service.create_specimens_linked({
        "sample_id": sample["id"],
        "items": [
            {"标本编号": "SPEC-C-1", "制作方法": "切片"},
            {"标本编号": "SPEC-C-2", "制作方法": "涂片"},
        ],
    })
    target, sibling = made["specimens"]
    pinned_rev = target["revision"]

    # 经办人勾选 target（C-1）准备提交；提交前另一人把 target 本身移位给新收件人。
    lineage_service.relocate_specimen(target["id"], {
        "新位置": "新柜位-9", "新收件人": "新收件人-钱七", "操作人": "另一人",
    })

    payload = {
        "idempotency_key": "S19-CONFLICT-KEY",
        "operator": "林经办",
        "items": [{"specimen_id": target["id"], "revision": pinned_rev}],
    }
    with pytest.raises(LineageConflict) as excinfo:
        lineage_service.create_handover(payload)
    conflict = excinfo.value
    assert conflict.code == "OWNERSHIP_CHANGED"
    assert conflict.conflicts[0]["specimen_id"] == target["id"]
    assert "不会替经办人交出另一份标本" in conflict.message

    # 没有任何交接记录产生，两份标本都保持未交接；兄弟标本没有被代交。
    assert lineage_service.list_handovers()["total"] == 0
    assert lineage_service.handovers_for_sample(sample["id"]) == []
    assert lineage_service.specimen_trace(target["id"])["specimen"]["交接状态"] == "未交接"
    assert lineage_service.specimen_trace(sibling["id"])["specimen"]["交接状态"] == "未交接"

    # 按最新清单重新勾选（新 revision）后可以正常提交，且仍只含 target。
    fresh_rev = lineage_service.specimen_trace(target["id"])["specimen"]["revision"]
    ok = lineage_service.create_handover({
        **payload, "idempotency_key": "S19-CONFLICT-KEY-2",
        "items": [{"specimen_id": target["id"], "revision": fresh_rev}],
    })
    assert ok["ok"]
    assert [it["specimen_id"] for it in ok["handover"]["items"]] == [target["id"]]


def test_idempotency_key_is_scoped_per_submission(isolated_db):
    """不同交接键各自落一笔；同键不同载荷也返回首笔（幂等重试语义）。"""
    sample = _register_sample(
        样本编号="S19-IDEM", 样本类型="样本", 采集日期="2026-12-02",
        简称="IDEM", 原采集号="CJ-IDEM-1", 经办人="林经办",
    )
    sp = lineage_service.create_specimens_linked({
        "sample_id": sample["id"],
        "items": [{"标本编号": "SPEC-IDEM-1", "制作方法": "方法"}],
    })["specimens"][0]

    p1 = {"idempotency_key": "K-1", "items": [{"specimen_id": sp["id"]}]}
    r1 = lineage_service.create_handover(p1)
    r1b = lineage_service.create_handover(p1)
    assert r1["handover"]["id"] == r1b["handover"]["id"] and r1b["deduped"]
    # 标本已在交接单中：用新键再次下发会被业务规则拦截（不能重复交接）。
    p2 = {"idempotency_key": "K-2", "items": [{"specimen_id": sp["id"]}]}
    with pytest.raises(LineageConflict):
        lineage_service.create_handover(p2)
    assert lineage_service.list_handovers()["total"] == 1


def test_keyless_identical_retry_dedupes_by_content_fingerprint(isolated_db):
    """未带幂等键时，完全相同的交接提交（断包重试）也只落一笔。"""
    sample = _register_sample(
        样本编号="S19-FP", 样本类型="样本", 采集日期="2026-12-03",
        简称="FP", 原采集号="CJ-FP-1", 经办人="林经办",
    )
    sp = lineage_service.create_specimens_linked({
        "sample_id": sample["id"],
        "items": [{"标本编号": "SPEC-FP-1", "制作方法": "方法"}],
    })["specimens"][0]
    payload = {"operator": "林经办", "recipient": "标本制作室",
               "items": [{"specimen_id": sp["id"], "revision": 1}]}
    r1 = lineage_service.create_handover(dict(payload))
    r2 = lineage_service.create_handover(dict(payload))
    assert r1["ok"] and r1["deduped"] is False
    assert r2["ok"] and r2["deduped"] is True
    assert r2["handover"]["id"] == r1["handover"]["id"]
    assert r1["handover"]["idempotency_key"].startswith("FP-")
    assert lineage_service.list_handovers()["total"] == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

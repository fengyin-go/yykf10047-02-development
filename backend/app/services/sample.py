"""样本登记领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

S11 起样本档案携带谱系字段（简称 / 原采集号 / 来源号 / 领件号 / 箱号 / 经办人 /
来源），这些字段同时进入列表过滤白名单，使 ``GET /api/sample?原采集号=...``
等通用查询也能参与谱系追溯。改号、箱号更正、签收与交接走
``app.services.lineage.LineageService`` 的显式接口；为兼容统一动作入口
``POST /api/sample/{id}/actions``，此处也把谱系动作名分派到同一领域服务。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class SampleService(BaseModuleService):
    MODULE = "sample"
    ENTITY = "样本"
    OPERATION_TERM = "样本确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "样本编号",
        "样本类型",
        "采集日期",
        "简称",
        "原采集号",
        "来源号",
        "领件号",
        "箱号",
        "保存条件",
        "经办人",
        "来源",
        "负责人",
        "附注",
    ]
    REQUIRED_FIELDS = ["样本编号", "样本类型", "采集日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"样本确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 谱系域动作名 → LineageService 方法。
    LINEAGE_ACTIONS = {
        "改正来源号": "source",
        "来源号改号": "source",
        "改正来源": "source",
        "更正箱号": "box",
        "箱号更正": "box",
        "签收原件": "receipt_original",
        "签收": "receipt_original",
        "补报": "receipt_supplement",
    }

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        action = (action or "").strip()
        kind = self.LINEAGE_ACTIONS.get(action)
        if kind is not None:
            from app.services.lineage import LineageError, lineage_service

            payload = dict(values or {})
            if remark and not payload.get("备注"):
                payload["备注"] = remark
            try:
                if kind == "source":
                    result = lineage_service.correct_sample_source(entry_id, payload)
                elif kind == "box":
                    result = lineage_service.correct_sample_box(entry_id, payload)
                elif kind == "receipt_original":
                    result = lineage_service.record_receipt(
                        entry_id, {**payload, "type": "签收原件"}
                    )
                else:
                    result = lineage_service.record_receipt(
                        entry_id, {**payload, "type": "补报"}
                    )
            except LineageError as exc:
                return None, exc.message
            return result.get("sample") or result.get("entry") or {}, result.get("message", f"{self.ENTITY}动作已完成")
        return super().run_action(entry_id, action, values, remark)

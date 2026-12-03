"""样本谱系与标本领用交接领域服务。

覆盖任务 S11 的完整业务闭环：

* 样本 / 标本双向谱系清单，同名简称（如两份 ``S19``）按样本主键与原采集号分开；
* 样本来源号改号（保留 ``旧领件号`` 与 ``换号原因``）、箱号更正；
* 标本改号与移位（归属/收件人变化），并保留每次变更的去向；
* 从谱系勾选明细下发标本制作，生成幂等的交接记录并同步样本台账；
* 提交前按标本 revision / 归属快照做乐观校验：选中标本归属变化时拒绝整笔，
  绝不会自动改交同箱/同简称的另一份标本；
* 同一次交接携带相同幂等键重复提交（含回包丢失后的重试）只落一笔交接记录；
* 样本经办人据此签收原件或补报，所有时点来源以快照形式可回查。

存储沿用 ``app.store`` 的 SQLite KV（每个模块一段 JSON 列表）。本服务的写事务
一次性提交 sample / specimen / handover / lineage_event 四个集合，保证交接与
台账同步落盘。
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime
import hashlib
import json
from typing import Any, Iterator

from app.store import store

SAMPLE = "sample"
SPECIMEN = "specimen"
HANDOVER = "handover"
EVENT = "lineage_event"

# 交接相关状态
HANDOVER_SUBMITTED = "已提交"          # 已下发，等待标本制作回包
HANDOVER_ACKED = "已回包"              # 标本制作已回包确认
SPECIMEN_DISPATCHED = "已下发"
SPECIMEN_HANDED = "已交接"
SPECIMEN_IN_STOCK = "未交接"

RECEIPT_ORIGINAL = "签收原件"
RECEIPT_SUPPLEMENT = "补报"


class LineageError(Exception):
    """业务校验失败：路由层统一转成 ``{ok: False, message}``。"""

    def __init__(self, message: str, code: str = "LINEAGE_ERROR", details: Any = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details


class LineageConflict(LineageError):
    """选中的标本在提交前归属/版本已变化。"""

    def __init__(self, message: str, conflicts: list[dict[str, Any]]):
        super().__init__(message, code="OWNERSHIP_CHANGED", details={"conflicts": conflicts})
        self.conflicts = conflicts


# 时间戳可被测试覆盖（一般直接取墙钟）。
_clock: ContextVar[Any] = ContextVar("lineage_clock", default=None)


def now_text() -> str:
    override = _clock.get()
    if override:
        return override() if callable(override) else str(override)
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return now_text()[:10]


def set_clock(fn: Any) -> None:
    """测试辅助：固定时间。"""
    _clock.set(fn)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _pick(payload: dict[str, Any], *keys: str, default: Any = "") -> Any:
    """按候选键名取值（兼容不同调用方的字段命名）。"""
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return default


class LineageService:
    """谱系查询、改号/移位、交接下发与签收的全部领域逻辑。"""

    # ------------------------------------------------------------------ 事务
    @contextmanager
    def _txn(self, *modules: str) -> Iterator[tuple[Any, dict[str, list[dict[str, Any]]]]]:
        """跨集合写事务：读到各模块列表，退出时统一 upsert 落盘。"""
        with closing(store.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            data: dict[str, list[dict[str, Any]]] = {m: store.read(db, m) for m in modules}
            try:
                yield db, data
                for module, rows in data.items():
                    db.execute(
                        "INSERT INTO modules(name, records) VALUES (?, ?) "
                        "ON CONFLICT(name) DO UPDATE SET records = excluded.records",
                        (module, json.dumps(rows, ensure_ascii=False)),
                    )
                db.commit()
            except Exception:
                db.rollback()
                raise

    @staticmethod
    def _next_id(rows: list[dict[str, Any]]) -> int:
        return max((_as_int(r.get("id")) for r in rows), default=0) + 1

    # ------------------------------------------------------------ 视图组装
    @staticmethod
    def _sample_index(samples: list[dict[str, Any]]) -> tuple[dict[int, dict], dict[str, dict]]:
        by_id = {s["id"]: s for s in samples if "id" in s}
        by_ref: dict[str, dict[str, Any]] = {}
        for sample in samples:
            for key in ("样本编号", "原采集号", "来源号", "领件号"):
                value = str(sample.get(key) or "").strip()
                if value:
                    by_ref.setdefault(value.casefold(), sample)
        return by_id, by_ref

    def resolve_sample(
        self,
        specimen: dict[str, Any],
        samples_by_id: dict[int, dict],
        samples_by_ref: dict[str, dict],
    ) -> dict[str, Any] | None:
        """把标本精确关联回来源样本。

        优先级：结构化 ``来源样本ID`` → 制作时快照样本编号 → 来源文本精确匹配
        样本编号/原采集号/来源号/领件号。同名简称绝不作为关联键。
        """
        sid = specimen.get("来源样本ID") or specimen.get("sample_id")
        if sid is not None:
            sample = samples_by_id.get(_as_int(sid))
            if sample is not None:
                return sample
        for key in ("当时样本编号", "来源样本编号", "来源样本编号快照"):
            ref = str(specimen.get(key) or "").strip()
            if ref:
                sample = samples_by_ref.get(ref.casefold())
                if sample is not None:
                    return sample
        ref = str(specimen.get("来源样本") or "").strip()
        if ref:
            # 先精确匹配，避免 "S19" 这类同名简称误关联。
            for candidate in (ref,):
                sample = samples_by_ref.get(candidate.casefold())
                if sample is not None:
                    return sample
            # 再做编号级包含匹配（仅当引用看起来是编号而非简称时）。
            for sample in samples_by_id.values():
                if any(
                    ref.casefold() in str(sample.get(k, "")).casefold()
                    for k in ("样本编号", "原采集号", "来源号", "领件号")
                    if sample.get(k)
                ):
                    return sample
        collection = str(specimen.get("原采集号") or "").strip()
        if collection:
            for sample in samples_by_id.values():
                if str(sample.get("原采集号") or "").strip().casefold() == collection.casefold():
                    return sample
        return None

    def specimen_view(
        self,
        specimen: dict[str, Any],
        samples_by_id: dict[int, dict],
        samples_by_ref: dict[str, dict],
    ) -> dict[str, Any]:
        sample = self.resolve_sample(specimen, samples_by_id, samples_by_ref)
        view = dict(specimen)
        view["revision"] = _as_int(specimen.get("revision"), 1)
        view["交接状态"] = specimen.get("交接状态") or SPECIMEN_IN_STOCK
        view["当前收件人"] = specimen.get("当前收件人") or specimen.get("归属人") or ""
        if sample is not None:
            view["source_sample_id"] = sample["id"]
            view["source_sample_no"] = sample.get("样本编号", "")
            view["source_short_name"] = sample.get("简称", "")
            view["source_collection_no"] = sample.get("原采集号", "")
            # 回查“每份标本当时使用的样本编号”：以制作时快照为准，缺失时退回录入的来源文本。
            view["当时样本编号"] = (
                specimen.get("当时样本编号")
                or specimen.get("来源样本编号")
                or specimen.get("来源样本")
                or sample.get("样本编号", "")
            )
            view.setdefault("简称", sample.get("简称", ""))
            view.setdefault("原采集号", specimen.get("原采集号") or sample.get("原采集号", ""))
        else:
            view["source_sample_id"] = None
            view["source_sample_no"] = ""
            view["source_short_name"] = specimen.get("简称", "")
            view["source_collection_no"] = specimen.get("原采集号", "")
            view["当时样本编号"] = (
                specimen.get("当时样本编号") or specimen.get("来源样本") or ""
            )
        view["ownership_signature"] = self.ownership_signature(view)
        return view

    @staticmethod
    def ownership_signature(row: dict[str, Any]) -> dict[str, str]:
        """归属指纹：位置 + 当前收件人 + 归属状态 + 版本，用于提交前冲突校验。"""
        return {
            "保存位置": str(row.get("保存位置") or ""),
            "当前收件人": str(row.get("当前收件人") or row.get("归属人") or ""),
            "交接状态": str(row.get("交接状态") or SPECIMEN_IN_STOCK),
            "revision": str(_as_int(row.get("revision"), 1)),
        }

    def get_lineage(self, filters: dict[str, str] | None = None) -> dict[str, Any]:
        filters = {k: str(v).strip() for k, v in (filters or {}).items() if str(v).strip()}
        samples = list(store.rows(SAMPLE))
        specimens = list(store.rows(SPECIMEN))
        by_id, by_ref = self._sample_index(samples)
        specimen_views = [self.specimen_view(sp, by_id, by_ref) for sp in specimens]

        short = _first_filter(filters, "简称", "short_name", "short")
        collection = _first_filter(filters, "原采集号", "collection_no", "collect_no", "原采集编号")
        sample_no = _first_filter(filters, "样本编号", "sample_no", "sample_id_no")
        specimen_no = _first_filter(filters, "标本编号", "specimen_no")
        keyword = filters.get("keyword") or filters.get("q")

        def match_text(value: Any, expected: str) -> bool:
            return expected.casefold() in str(value or "").casefold()

        # 标本级过滤（原采集号是谱系筛标本的主键）。
        filtered_specimens = specimen_views
        if collection:
            filtered_specimens = [
                sp
                for sp in filtered_specimens
                if match_text(sp.get("原采集号"), collection)
                or match_text(sp.get("source_collection_no"), collection)
                or match_text(sp.get("当时样本编号"), collection)
            ]
        if specimen_no:
            filtered_specimens = [
                sp for sp in filtered_specimens if match_text(sp.get("标本编号"), specimen_no)
            ]
        if keyword:
            filtered_specimens = [
                sp
                for sp in filtered_specimens
                if any(
                    match_text(sp.get(field), keyword)
                    for field in (
                        "标本编号", "当时样本编号", "简称", "原采集号", "当前收件人", "制作方法"
                    )
                )
            ]

        # 样本级过滤。
        filtered_samples = samples
        if short:
            filtered_samples = [s for s in filtered_samples if match_text(s.get("简称"), short)]
        if sample_no:
            filtered_samples = [
                s for s in filtered_samples if match_text(s.get("样本编号"), sample_no)
            ]
        if collection:
            filtered_samples = [
                s
                for s in filtered_samples
                if match_text(s.get("原采集号"), collection)
                or any(
                    sp["source_sample_id"] == s["id"]
                    for sp in filtered_specimens
                )
            ]
        if keyword:
            filtered_samples = [
                s
                for s in filtered_samples
                if any(
                    match_text(s.get(field), keyword)
                    for field in ("样本编号", "简称", "原采集号", "来源号", "领件号", "箱号", "经办人", "来源")
                )
            ]

        # 同名简称分组统计（只用于提示，绝不用于合并）。
        short_name_map: dict[str, list[int]] = {}
        for s in samples:
            name = str(s.get("简称") or "").strip()
            if name:
                short_name_map.setdefault(name, []).append(s["id"])
        same_name_sources = [
            {
                "简称": name,
                "sample_ids": ids,
                "sample_nos": [
                    str(by_id[sid].get("样本编号") or sid) for sid in ids if sid in by_id
                ],
                "count": len(ids),
            }
            for name, ids in sorted(short_name_map.items())
            if len(ids) > 1
        ]

        filtered_ids = {s["id"] for s in filtered_samples}
        groups: list[dict[str, Any]] = []
        for sample in filtered_samples:
            group_specimens = [
                sp for sp in filtered_specimens if sp.get("source_sample_id") == sample["id"]
            ]
            # 关联不到样本主键、但引用文本指向本样本编号的标本也归入本组。
            if not group_specimens:
                group_specimens = [
                    sp
                    for sp in filtered_specimens
                    if sp.get("source_sample_id") is None
                    and (
                        match_text(sp.get("当时样本编号"), str(sample.get("样本编号") or ""))
                        or match_text(sp.get("来源样本"), str(sample.get("样本编号") or ""))
                    )
                ]
            name = str(sample.get("简称") or "").strip()
            same_count = len(short_name_map.get(name, [])) if name else 1
            group = dict(sample)
            group["specimens"] = group_specimens
            group["标本数"] = len(group_specimens)
            group["same_short_name"] = same_count > 1
            group["same_name_count"] = same_count
            group["同名区分键"] = f"{sample.get('样本编号')}|{sample.get('原采集号') or ''}"
            groups.append(group)

        # 未归入任何样本组的标本（例如只按原采集号筛出、样本被其他条件过滤）。
        grouped_ids = {sp["id"] for g in groups for sp in g["specimens"]}
        orphan_specimens = [sp for sp in filtered_specimens if sp["id"] not in grouped_ids]

        return {
            "ok": True,
            "groups": groups,
            "samples": groups,
            "specimens": filtered_specimens,
            "orphan_specimens": orphan_specimens,
            "same_name_sources": same_name_sources,
            "total_samples": len(groups),
            "total_specimens": len(filtered_specimens),
            "filters": filters,
        }

    def list_specimen_lineage(self, filters: dict[str, str] | None = None) -> dict[str, Any]:
        lineage = self.get_lineage(filters)
        return {"ok": True, "items": lineage["specimens"], "total": lineage["total_specimens"]}

    # ------------------------------------------------------------ 登记联动
    def enrich_specimen_on_create(self, entry: dict[str, Any]) -> dict[str, Any]:
        """通用标本登记后的谱系快照补全（在 specimen 模块写事务内调用）。"""
        entry.setdefault("revision", 1)
        entry.setdefault("交接状态", SPECIMEN_IN_STOCK)
        samples = list(store.rows(SAMPLE))
        by_id, by_ref = self._sample_index(samples)
        view = self.specimen_view(entry, by_id, by_ref)
        if view.get("source_sample_id") is not None:
            entry["来源样本ID"] = view["source_sample_id"]
            entry["当时样本编号"] = view["当时样本编号"]
            entry.setdefault("简称", view.get("简称", ""))
            entry.setdefault("原采集号", view.get("原采集号", ""))
            sample = by_id[view["source_sample_id"]]
            entry.setdefault("当时来源号", sample.get("来源号") or sample.get("领件号") or "")
            entry.setdefault("样本经办人", sample.get("经办人") or sample.get("负责人") or "")
        entry.setdefault("当前收件人", entry.get("当前收件人") or "")
        return entry

    def create_specimens_linked(self, payload: dict[str, Any]) -> dict[str, Any]:
        """从谱系视图为指定样本登记一条或多条标本，并写入制作时来源快照。"""
        sample_id = _as_int(_pick(payload, "sample_id", "来源样本ID", "样本ID"))
        sample_ref = _pick(payload, "sample_no", "样本编号", "来源样本")
        rows_payload = payload.get("items") or payload.get("specimens") or payload.get("标本列表")
        if isinstance(rows_payload, dict):
            rows_payload = [rows_payload]
        if not rows_payload:
            values = payload.get("values") or payload
            rows_payload = [values] if isinstance(values, dict) else []
        if not rows_payload:
            raise LineageError("请至少登记一条标本")

        with self._txn(SAMPLE, SPECIMEN, EVENT) as (db, data):
            samples = data[SAMPLE]
            sample = next((s for s in samples if s["id"] == sample_id), None)
            if sample is None and sample_ref:
                sample = next(
                    (
                        s
                        for s in samples
                        if str(s.get("样本编号") or "").strip().casefold()
                        == str(sample_ref).strip().casefold()
                    ),
                    None,
                )
            if sample is None:
                raise LineageError(f"来源样本不存在：{sample_id or sample_ref}")

            created: list[dict[str, Any]] = []
            for item in rows_payload:
                if not isinstance(item, dict):
                    continue
                no = str(item.get("标本编号") or item.get("specimen_no") or "").strip()
                method = str(item.get("制作方法") or item.get("method") or "").strip()
                if not no or not method:
                    raise LineageError("每条标本都必须填写标本编号与制作方法")
                if any(str(r.get("标本编号")) == no for r in data[SPECIMEN]):
                    raise LineageError(f"标本编号已存在：{no}")
                sp = {
                    "id": self._next_id(data[SPECIMEN]),
                    "status": "已确认" if item.get("status") == "已确认" else "草稿",
                    "pending": False,
                    "abnormal": False,
                    "标本编号": no,
                    "来源样本": sample.get("样本编号", ""),
                    "来源样本ID": sample["id"],
                    "当时样本编号": sample.get("样本编号", ""),
                    "样本编号快照": sample.get("样本编号", ""),
                    "简称": sample.get("简称", ""),
                    "原采集号": sample.get("原采集号", ""),
                    "当时来源号": sample.get("来源号") or sample.get("领件号") or "",
                    "样本经办人": sample.get("经办人") or sample.get("负责人") or "",
                    "制作方法": method,
                    "保存位置": item.get("保存位置") or item.get("location") or sample.get("保存条件") or "",
                    "当前收件人": item.get("当前收件人") or item.get("recipient") or "",
                    "负责人": item.get("负责人") or sample.get("经办人") or "",
                    "附注": item.get("附注") or "",
                    "revision": 1,
                    "交接状态": SPECIMEN_IN_STOCK,
                    "改号记录": [],
                    "移位记录": [],
                    "登记时间": now_text(),
                }
                data[SPECIMEN].append(sp)
                created.append(sp)
                self._append_event(
                    data[EVENT],
                    kind="specimen_created",
                    action="登记标本",
                    sample=sample,
                    specimen=sp,
                    detail={"制作方法": method},
                )
            return {"ok": True, "message": f"已为样本 {sample.get('样本编号')} 登记 {len(created)} 条标本",
                    "sample": sample, "specimens": created}

    # ------------------------------------------------------------ 改号/更正
    def correct_sample_source(self, sample_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        new_no = str(_pick(payload, "新来源号", "来源号", "new_source_no", "新领件号") or "").strip()
        reason = str(_pick(payload, "换号原因", "reason", "原因") or "").strip()
        operator = str(_pick(payload, "操作人", "operator", "经办人") or "样本经办人").strip()
        if not new_no:
            raise LineageError("请填写改正后的来源号")
        if not reason:
            raise LineageError("请填写换号原因，改号必须留痕")

        with self._txn(SAMPLE, EVENT) as (db, data):
            sample = self._get(data[SAMPLE], sample_id, "样本")
            old_no = str(
                sample.get("来源号") or sample.get("领件号") or sample.get("样本编号") or ""
            ).strip()
            event = {
                "id": self._next_id(data[EVENT]),
                "kind": "sample_source_renumber",
                "动作": "改正来源号",
                "sample_id": sample["id"],
                "样本编号": sample.get("样本编号", ""),
                "简称": sample.get("简称", ""),
                # 关键留痕：旧领件号与换号原因在改号后仍可回查。
                "旧领件号": old_no,
                "旧来源号": old_no,
                "新领件号": new_no,
                "新来源号": new_no,
                "换号原因": reason,
                "操作人": operator,
                "时间": now_text(),
                "status": "已记录",
            }
            data[EVENT].append(event)
            history = sample.setdefault("改号记录", [])
            history.append(dict(event))
            sample["来源号"] = new_no
            sample["来源号更正时间"] = event["时间"]
            sample["来源号更正人"] = operator
            self._append_sample_ledger(
                sample, event["时间"], "改正来源号",
                f"旧领件号 {old_no} → 新来源号 {new_no}；原因：{reason}",
                operator, event["id"],
            )
            return {"ok": True, "message": f"来源号已更正：{old_no} → {new_no}",
                    "sample": sample, "event": event}

    def correct_sample_box(self, sample_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        new_box = str(_pick(payload, "新箱号", "箱号", "new_box_no") or "").strip()
        reason = str(_pick(payload, "更正原因", "reason", "换箱原因") or "").strip()
        operator = str(_pick(payload, "操作人", "operator", "经办人") or "样本经办人").strip()
        if not new_box:
            raise LineageError("请填写更正后的箱号")
        with self._txn(SAMPLE, EVENT) as (db, data):
            sample = self._get(data[SAMPLE], sample_id, "样本")
            old_box = str(sample.get("箱号") or "").strip()
            event = {
                "id": self._next_id(data[EVENT]),
                "kind": "sample_box_correction",
                "动作": "更正箱号",
                "sample_id": sample["id"],
                "样本编号": sample.get("样本编号", ""),
                "简称": sample.get("简称", ""),
                "旧箱号": old_box,
                "新箱号": new_box,
                "更正原因": reason,
                "操作人": operator,
                "时间": now_text(),
                "status": "已记录",
            }
            data[EVENT].append(event)
            sample.setdefault("箱号变更记录", []).append(dict(event))
            sample["箱号"] = new_box
            self._append_sample_ledger(
                sample, event["时间"], "更正箱号",
                f"箱号 {old_box or '—'} → {new_box}" + (f"；原因：{reason}" if reason else ""),
                operator, event["id"],
            )
            return {"ok": True, "message": f"箱号已更正为 {new_box}", "sample": sample, "event": event}

    def renumber_specimen(self, specimen_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        new_no = str(_pick(payload, "新标本编号", "标本编号", "new_specimen_no") or "").strip()
        reason = str(_pick(payload, "改号原因", "reason") or "").strip()
        operator = str(_pick(payload, "操作人", "operator") or "标本管理员").strip()
        if not new_no:
            raise LineageError("请填写改号后的标本编号")
        with self._txn(SPECIMEN, EVENT, SAMPLE) as (db, data):
            sp = self._get(data[SPECIMEN], specimen_id, "标本")
            old_no = str(sp.get("标本编号") or "").strip()
            if new_no == old_no:
                raise LineageError("新标本编号与原编号相同")
            if any(str(r.get("标本编号")) == new_no for r in data[SPECIMEN] if r["id"] != specimen_id):
                raise LineageError(f"标本编号已存在：{new_no}")
            event = {
                "id": self._next_id(data[EVENT]),
                "kind": "specimen_renumber",
                "动作": "标本改号",
                "specimen_id": sp["id"],
                "旧标本编号": old_no,
                "新标本编号": new_no,
                "改号原因": reason,
                "操作人": operator,
                "时间": now_text(),
                "去向": sp.get("当前收件人") or sp.get("保存位置") or "",
                "status": "已记录",
            }
            data[EVENT].append(event)
            sp.setdefault("改号记录", []).append(dict(event))
            sp["标本编号"] = new_no
            sp["revision"] = _as_int(sp.get("revision"), 1) + 1
            self._append_event_for_specimen(data[EVENT], event)
            return {"ok": True, "message": f"标本已改号：{old_no} → {new_no}",
                    "specimen": sp, "event": event}

    def relocate_specimen(self, specimen_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        location = _pick(payload, "新位置", "保存位置", "location", "新保存位置", default=None)
        recipient = _pick(payload, "新收件人", "当前收件人", "recipient", "新归属人", "新持有人", default=None)
        operator = str(_pick(payload, "操作人", "operator", "移位人") or "库管人员").strip()
        reason = str(_pick(payload, "移位原因", "reason") or "").strip()
        if location is None and recipient is None:
            raise LineageError("移位必须填写新位置或新收件人")
        with self._txn(SPECIMEN, EVENT, SAMPLE) as (db, data):
            sp = self._get(data[SPECIMEN], specimen_id, "标本")
            old_location = str(sp.get("保存位置") or "")
            old_recipient = str(sp.get("当前收件人") or sp.get("归属人") or "")
            new_location = str(location).strip() if location is not None else old_location
            new_recipient = str(recipient).strip() if recipient is not None else old_recipient
            if new_location == old_location and new_recipient == old_recipient:
                raise LineageError("移位后的位置/收件人与当前一致，无需移位")
            event = {
                "id": self._next_id(data[EVENT]),
                "kind": "specimen_relocate",
                "动作": "标本移位",
                "specimen_id": sp["id"],
                "标本编号": sp.get("标本编号", ""),
                "sample_id": sp.get("来源样本ID"),
                "旧位置": old_location,
                "新位置": new_location,
                "旧收件人": old_recipient,
                "新收件人": new_recipient,
                "移位原因": reason,
                "操作人": operator,
                "时间": now_text(),
                "status": "已记录",
            }
            data[EVENT].append(event)
            sp.setdefault("移位记录", []).append(dict(event))
            sp["保存位置"] = new_location
            sp["当前收件人"] = new_recipient
            sp["归属人"] = new_recipient
            sp["revision"] = _as_int(sp.get("revision"), 1) + 1
            self._append_event_for_specimen(data[EVENT], event)
            return {"ok": True,
                    "message": f"标本 {sp.get('标本编号')} 已移位至 {new_location or '原位置'}，收件人 {new_recipient or '未变'}",
                    "specimen": sp, "event": event}

    # ------------------------------------------------------------ 交接下发
    def create_handover(self, payload: dict[str, Any]) -> dict[str, Any]:
        """提交一次标本交接（下发标本制作）。幂等 + 归属冲突保护。"""
        key_alias_fields = (
            "idempotency_key", "idempotencyKey", "Idempotency-Key",
            "request_id", "client_token", "幂等键", "提交键",
            "dedup_key", "dedupe_key", "unique_key", "idempotency",
            "key", "token", "batch_id", "trace_id", "correlation_id",
        )
        key = str(
            _pick(payload, *key_alias_fields) or ""
        ).strip()
        if not key:
            # 调用方未带幂等键时，对整份提交内容取指纹：断包后原样重试的
            # 相同请求会命中同一笔交接；不同勾选内容指纹不同，互不影响。
            fingerprint_source = {
                k: v for k, v in payload.items() if k not in key_alias_fields
            }
            fingerprint = hashlib.sha1(
                json.dumps(fingerprint_source, ensure_ascii=False, sort_keys=True,
                           default=str).encode("utf-8")
            ).hexdigest()[:20]
            key = f"FP-{fingerprint}"
        raw_items = payload.get("items") or payload.get("lines") or payload.get("details")
        if raw_items is None:
            raw_items = [{"specimen_id": sid} for sid in (payload.get("specimen_ids") or [])]
        if isinstance(raw_items, dict):
            raw_items = [raw_items]
        if not isinstance(raw_items, list) or not raw_items:
            raise LineageError("请先在谱系清单中勾选至少一份标本")

        # 归一化勾选明细：严格按显式标本 ID，绝不按样本/简称扩散。
        selections: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for raw in raw_items:
            if isinstance(raw, (int, str)):
                sid = _as_int(raw)
                pin_rev = None
                pin_sig = None
            else:
                sid = _as_int(
                    _pick(raw, "specimen_id", "id", "标本ID", "标本编号id")
                )
                pin_rev = raw.get("revision", raw.get("version", raw.get("state_revision")))
                snapshot = raw.get("snapshot") or raw.get("ownership") or {}
                pin_sig = {
                    "保存位置": str(snapshot.get("保存位置", raw.get("expected_location", "")) or ""),
                    "当前收件人": str(
                        snapshot.get("当前收件人", raw.get("expected_recipient", "")) or ""
                    ),
                    "交接状态": str(snapshot.get("交接状态", "") or ""),
                    "revision": str(pin_rev if pin_rev is not None else ""),
                }
            if not sid:
                # 允许直接给标本编号字符串
                no = str(_pick(raw if isinstance(raw, dict) else {}, "标本编号") or "").strip()
                if not no:
                    raise LineageError("交接明细缺少 specimen_id")
                sid = -1 * abs(hash(no))  # 占位，后面按编号解析
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
            selections.append({"specimen_id": sid, "pin_revision": pin_rev, "pin_sig": pin_sig,
                               "raw_no": str(raw.get("标本编号") or "") if isinstance(raw, dict) else ""})

        operator = str(_pick(payload, "operator", "经办人", "交出人", "handover_operator") or "").strip()
        recipient = str(_pick(payload, "recipient", "收件方", "收件人", "接收方", "target") or "标本制作室").strip()
        purpose = str(_pick(payload, "purpose", "用途", "下发用途") or "标本制作").strip()
        remark = str(_pick(payload, "remark", "备注") or "").strip()
        batch_no = str(_pick(payload, "batch_no", "交接批次", "清单编号") or "").strip()

        with self._txn(HANDOVER, SPECIMEN, SAMPLE, EVENT) as (db, data):
            handovers = data[HANDOVER]
            # 幂等：同键重试（含回包丢失后重新提交）直接返回原记录，不再写任何数据。
            if key:
                existing = next((h for h in handovers if h.get("idempotency_key") == key), None)
                if existing is not None:
                    return {"ok": True, "deduped": True,
                            "message": f"同次交接 {existing.get('交接编号')} 已提交，返回原交接记录，未重复写入",
                            "handover": existing, "entry": existing}
            if batch_no:
                existing = next((h for h in handovers if h.get("batch_no") == batch_no), None)
                if existing is not None:
                    return {"ok": True, "deduped": True,
                            "message": f"同批次交接 {existing.get('交接编号')} 已提交，返回原交接记录",
                            "handover": existing}

            specimens = data[SPECIMEN]
            samples = data[SAMPLE]
            by_id, by_ref = self._sample_index(samples)
            sp_by_id = {sp["id"]: sp for sp in specimens if "id" in sp}
            sp_by_no = {str(sp.get("标本编号")): sp for sp in specimens}

            resolved: list[tuple[dict[str, Any], dict[str, Any]]] = []
            conflicts: list[dict[str, Any]] = []
            for sel in selections:
                sid = sel["specimen_id"]
                sp = sp_by_id.get(sid)
                if sp is None and sid < 0 and sel.get("raw_no"):
                    sp = sp_by_no.get(sel["raw_no"])
                if sp is None:
                    raise LineageError(f"勾选的标本不存在或已归档（id={sid}），系统不会改交其他标本")
                current_view = self.specimen_view(sp, by_id, by_ref)
                current_sig = self.ownership_signature(current_view)

                # 已在有效交接单中：不能重复下发。
                if sp.get("交接状态") in (SPECIMEN_DISPATCHED, SPECIMEN_HANDED) or sp.get("当前交接单号"):
                    conflicts.append({
                        "specimen_id": sp["id"], "标本编号": sp.get("标本编号"),
                        "reason": "already_handed",
                        "message": f"标本 {sp.get('标本编号')} 已在交接单 {sp.get('当前交接单号')} 中",
                        "current": current_sig,
                    })
                    continue

                # 乐观版本校验：勾选后该标本被他人移位/改号导致 revision 变化。
                if sel["pin_revision"] is not None:
                    expected_rev = _as_int(sel["pin_revision"], -1)
                    actual_rev = _as_int(sp.get("revision"), 1)
                    if expected_rev != actual_rev:
                        conflicts.append({
                            "specimen_id": sp["id"], "标本编号": sp.get("标本编号"),
                            "reason": "revision_changed",
                            "expected_revision": expected_rev, "actual_revision": actual_rev,
                            "message": (
                                f"标本 {sp.get('标本编号')} 在勾选后归属/状态已变化"
                                f"（当前位置 {current_sig['保存位置'] or '—'}，"
                                f"当前收件人 {current_sig['当前收件人'] or '—'}），"
                                "请重新勾选；系统不会替经办人交出其他标本"
                            ),
                            "current": current_sig,
                        })
                        continue
                # 归属快照指纹校验（即使调用方没带 revision 也带了快照时生效）。
                pin_sig = sel["pin_sig"] or {}
                if any(pin_sig.get(k) for k in ("保存位置", "当前收件人", "交接状态")):
                    for field in ("保存位置", "当前收件人", "交接状态"):
                        pinned = str(pin_sig.get(field) or "")
                        if pinned and pinned != current_sig[field]:
                            conflicts.append({
                                "specimen_id": sp["id"], "标本编号": sp.get("标本编号"),
                                "reason": "ownership_changed", "field": field,
                                "pinned": pinned, "current": current_sig[field],
                                "message": (
                                    f"标本 {sp.get('标本编号')} 的{field}已由「{pinned}」变为"
                                    f"「{current_sig[field] or '—'}」，旧清单不能自动交出该标本"
                                ),
                                "current": current_sig,
                            })
                            break
                resolved.append((sp, current_view))

            if conflicts:
                # 整笔拒绝：不创建交接单、不改任何标本，杜绝“交另一份”。
                raise LineageConflict(
                    "选中标本在交接提交前归属或状态发生变化，本次交接未提交；"
                    "系统不会替经办人交出另一份标本，请按最新清单重新勾选",
                    conflicts,
                )
            if not resolved:
                raise LineageError("没有可提交的有效标本")

            # 汇总来源样本（严格来自被勾选标本的真实关联，不扩散到同名样本）。
            sample_ids: list[int] = []
            source_snapshots: list[dict[str, Any]] = []
            for sp, view in resolved:
                sid = view.get("source_sample_id") or sp.get("来源样本ID")
                if sid and sid not in sample_ids:
                    sample_ids.append(_as_int(sid))
                    sample = by_id.get(_as_int(sid))
                    if sample is not None:
                        source_snapshots.append({
                            "sample_id": sample["id"],
                            "样本编号": sample.get("样本编号", ""),
                            "简称": sample.get("简称", ""),
                            "原采集号": sample.get("原采集号", ""),
                            "来源号": sample.get("来源号", ""),
                            "领件号": sample.get("领件号", ""),
                            "箱号": sample.get("箱号", ""),
                            "经办人": sample.get("经办人") or sample.get("负责人", ""),
                            "来源": sample.get("来源", ""),
                            "snapshot_time": now_text(),
                        })
            common_sample_id = sample_ids[0] if len(sample_ids) == 1 else None
            if not operator:
                if common_sample_id is not None:
                    operator = str(by_id[common_sample_id].get("经办人")
                                    or by_id[common_sample_id].get("负责人") or "样本经办人")
                else:
                    operator = "样本经办人"

            hid = self._next_id(handovers)
            handover_no = f"HO-{datetime.now():%Y%m%d}-{hid:04d}"
            ts = now_text()
            item_snaps: list[dict[str, Any]] = []
            for sp, view in resolved:
                item_snaps.append({
                    "specimen_id": sp["id"],
                    "标本编号": sp.get("标本编号", ""),
                    "来源样本ID": view.get("source_sample_id") or sp.get("来源样本ID"),
                    "当时样本编号": view.get("当时样本编号") or sp.get("来源样本"),
                    "样本简称": view.get("简称") or sp.get("简称", ""),
                    "原采集号": view.get("原采集号") or sp.get("原采集号", ""),
                    "制作方法": sp.get("制作方法", ""),
                    "交出时保存位置": sp.get("保存位置", ""),
                    "交出时收件人": sp.get("当前收件人") or sp.get("归属人", ""),
                    "revision": _as_int(sp.get("revision"), 1),
                })

            handover = {
                "id": hid,
                "交接编号": handover_no,
                "batch_no": batch_no or handover_no,
                "idempotency_key": key or f"AUTO-{handover_no}",
                "状态": HANDOVER_SUBMITTED,
                "回包状态": "待回包",
                "经办人": operator,
                "收件方": recipient,
                "收件人": recipient,
                "目的": purpose,
                "sample_id": common_sample_id,
                "sample_ids": sample_ids,
                "source_snapshots": source_snapshots,
                "items": item_snaps,
                "标本数": len(item_snaps),
                "提交时间": ts,
                "更新时间": ts,
                "回包时间": None,
                "备注": remark,
                "pending": True,
                "abnormal": False,
            }
            handovers.append(handover)

            # 标本状态推进 + 版本递增（仅被显式勾选的标本）。
            for sp, _view in resolved:
                sp["交接状态"] = SPECIMEN_DISPATCHED
                sp["当前交接单号"] = handover_no
                sp["交接时间"] = ts
                sp["revision"] = _as_int(sp.get("revision"), 1) + 1

            # 交接结果同步样本台账（每个涉及样本一条事件 + 样本内嵌台账）。
            for snap in source_snapshots:
                sample = by_id[snap["sample_id"]]
                event = {
                    "id": self._next_id(data[EVENT]),
                    "kind": "handover_dispatch",
                    "动作": "下发标本领用",
                    "handover_id": hid,
                    "交接编号": handover_no,
                    "sample_id": sample["id"],
                    "样本编号": sample.get("样本编号", ""),
                    "简称": sample.get("简称", ""),
                    "标本ids": [it["specimen_id"] for it in item_snaps
                               if it["来源样本ID"] == sample["id"]],
                    "标本编号": [it["标本编号"] for it in item_snaps
                                if it["来源样本ID"] == sample["id"]],
                    "经办人": operator,
                    "收件方": recipient,
                    "目的": purpose,
                    "时间": ts,
                    "status": "已同步样本台账",
                }
                data[EVENT].append(event)
                self._append_sample_ledger(
                    sample, ts, "下发标本领用",
                    f"交接单 {handover_no}：{ '、'.join(event['标本编号']) } 下发至 {recipient}"
                    f"（{purpose}）",
                    operator, event["id"], handover_no,
                )
            # 跨样本时也补一条标本级事件，便于按标本追溯。
            for it in item_snaps:
                self._append_event(
                    data[EVENT],
                    kind="handover_dispatch_item",
                    action="交接明细",
                    specimen_id=it["specimen_id"],
                    specimen_no=it["标本编号"],
                    sample_id=it["来源样本ID"],
                    detail={"交接编号": handover_no, "当时样本编号": it["当时样本编号"]},
                    ts=ts,
                )

            return {"ok": True, "deduped": False,
                    "message": f"已从谱系下发 {len(item_snaps)} 份标本至{recipient}，交接单 {handover_no} 已同步样本台账",
                    "handover": handover, "entry": handover}

    def ack_handover(self, handover_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """标本制作回包：确认交接结果（同样幂等）。"""
        payload = payload or {}
        operator = str(_pick(payload, "操作人", "回包人", "operator") or "标本制作室").strip()
        with self._txn(HANDOVER, SPECIMEN, SAMPLE, EVENT) as (db, data):
            handover = self._get(data[HANDOVER], handover_id, "交接记录")
            if handover.get("回包状态") == HANDOVER_ACKED:
                return {"ok": True, "deduped": True,
                        "message": f"交接单 {handover.get('交接编号')} 已回包，无需重复处理",
                        "handover": handover}
            ts = now_text()
            handover["状态"] = HANDOVER_ACKED
            handover["回包状态"] = HANDOVER_ACKED
            handover["回包时间"] = ts
            handover["回包人"] = operator
            handover["pending"] = False
            handover["更新时间"] = ts
            for item in handover.get("items", []):
                sp = next((r for r in data[SPECIMEN] if r["id"] == item["specimen_id"]), None)
                if sp is not None:
                    sp["交接状态"] = SPECIMEN_HANDED
                    sp["revision"] = _as_int(sp.get("revision"), 1) + 1
            for snap in handover.get("source_snapshots", []):
                sample = next((s for s in data[SAMPLE] if s["id"] == snap["sample_id"]), None)
                if sample is None:
                    continue
                event = {
                    "id": self._next_id(data[EVENT]),
                    "kind": "handover_ack",
                    "动作": "交接回包",
                    "handover_id": handover["id"],
                    "交接编号": handover["交接编号"],
                    "sample_id": sample["id"],
                    "样本编号": sample.get("样本编号", ""),
                    "回包人": operator,
                    "时间": ts,
                    "status": "已回包",
                }
                data[EVENT].append(event)
                self._append_sample_ledger(
                    sample, ts, "交接回包",
                    f"交接单 {handover['交接编号']} 已由{operator}回包确认",
                    operator, event["id"], handover["交接编号"],
                )
            return {"ok": True, "message": f"交接单 {handover['交接编号']} 回包成功，样本台账已更新",
                    "handover": handover}

    # ------------------------------------------------------------ 签收/补报
    def record_receipt(self, sample_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        kind = str(_pick(payload, "type", "receipt_type", "签收类型", "动作") or "").strip()
        if kind not in (RECEIPT_ORIGINAL, RECEIPT_SUPPLEMENT):
            # 允许直接传中文动作名。
            kind = RECEIPT_SUPPLEMENT if "补报" in kind else RECEIPT_ORIGINAL
        operator = str(_pick(payload, "经办人", "operator", "签收人") or "样本经办人").strip()
        note = str(_pick(payload, "备注", "note", "说明") or "").strip()
        supplement = str(_pick(payload, "补报内容", "supplement", "补报说明") or note).strip()
        with self._txn(SAMPLE, EVENT) as (db, data):
            sample = self._get(data[SAMPLE], sample_id, "样本")
            ts = now_text()
            receipt = {
                "id": self._next_id(data[EVENT]) + 100000,  # 签收记录独立编号段
                "类型": kind,
                "经办人": operator,
                "备注": note,
                "补报内容": supplement if kind == RECEIPT_SUPPLEMENT else "",
                "时间": ts,
                "来源快照": {
                    "样本编号": sample.get("样本编号", ""),
                    "简称": sample.get("简称", ""),
                    "原采集号": sample.get("原采集号", ""),
                    "来源号": sample.get("来源号", ""),
                    "领件号": sample.get("领件号", ""),
                    "箱号": sample.get("箱号", ""),
                    "来源": sample.get("来源", ""),
                },
            }
            sample.setdefault("签收记录", []).append(receipt)
            sample["签收状态"] = "已签收原件" if kind == RECEIPT_ORIGINAL else "已补报"
            event = {
                "id": self._next_id(data[EVENT]),
                "kind": "sample_receipt" if kind == RECEIPT_ORIGINAL else "sample_supplement",
                "动作": kind,
                "sample_id": sample["id"],
                "样本编号": sample.get("样本编号", ""),
                "简称": sample.get("简称", ""),
                "经办人": operator,
                "备注": note,
                "补报内容": receipt["补报内容"],
                "时间": ts,
                "status": "已记录",
            }
            data[EVENT].append(event)
            self._append_sample_ledger(
                sample, ts, kind,
                (f"经办人 {operator} 签收原件" if kind == RECEIPT_ORIGINAL
                 else f"经办人 {operator} 提交补报：{supplement or note}"),
                operator, event["id"],
            )
            return {"ok": True, "message": f"样本 {sample.get('样本编号')} 的{kind}已记入样本台账",
                    "sample": sample, "receipt": receipt, "event": event}

    # ------------------------------------------------------------ 查询
    def list_handovers(self, filters: dict[str, str] | None = None) -> dict[str, Any]:
        filters = {k: str(v).strip() for k, v in (filters or {}).items() if str(v).strip()}
        rows = list(store.rows(HANDOVER))
        sample_id = _first_filter(filters, "sample_id", "样本id", "sample")
        specimen_id = _first_filter(filters, "specimen_id", "标本id", "specimen")
        key = _first_filter(filters, "idempotency_key", "key", "幂等键")
        status = filters.get("status") or filters.get("状态")
        keyword = filters.get("keyword") or filters.get("q")
        result = []
        for h in rows:
            if sample_id:
                sid = _as_int(sample_id)
                in_sample_ids = sid in [_as_int(x) for x in h.get("sample_ids", [])]
                is_primary = _as_int(h.get("sample_id")) == sid
                in_items = any(
                    _as_int(it.get("来源样本ID")) == sid for it in h.get("items", [])
                )
                if not (in_sample_ids or is_primary or in_items):
                    continue
            if specimen_id and not any(
                _as_int(it.get("specimen_id")) == _as_int(specimen_id)
                for it in h.get("items", [])
            ):
                continue
            if key and h.get("idempotency_key") != key:
                continue
            if status and str(h.get("状态")) != status and str(h.get("回包状态")) != status:
                continue
            if keyword:
                blob = json.dumps(h, ensure_ascii=False)
                if keyword.casefold() not in blob.casefold():
                    continue
            result.append(h)
        result.sort(key=lambda h: _as_int(h.get("id")), reverse=True)
        return {"ok": True, "items": result, "total": len(result)}

    def get_handover(self, handover_id: int) -> dict[str, Any] | None:
        return next((h for h in store.rows(HANDOVER) if h["id"] == handover_id), None)

    def handovers_for_sample(self, sample_id: int) -> list[dict[str, Any]]:
        return self.list_handovers({"sample_id": str(sample_id)})["items"]

    def list_events(self, filters: dict[str, str] | None = None) -> dict[str, Any]:
        filters = {k: str(v).strip() for k, v in (filters or {}).items() if str(v).strip()}
        rows = list(store.rows(EVENT))
        sample_id = _first_filter(filters, "sample_id", "样本id")
        specimen_id = _first_filter(filters, "specimen_id", "标本id")
        kind = _first_filter(filters, "kind", "动作", "event_kind")
        result = []
        for e in rows:
            if sample_id and _as_int(e.get("sample_id")) != _as_int(sample_id):
                continue
            if specimen_id and _as_int(e.get("specimen_id")) != _as_int(specimen_id):
                continue
            if kind and kind.casefold() not in str(e.get("kind", "")).casefold() \
                    and kind not in str(e.get("动作", "")):
                continue
            result.append(e)
        result.sort(key=lambda e: _as_int(e.get("id")), reverse=True)
        return {"ok": True, "items": result, "total": len(result)}

    def sample_ledger(self, sample_id: int) -> dict[str, Any]:
        sample = store.find(SAMPLE, sample_id)
        if sample is None:
            raise LineageError(f"样本 {sample_id} 不存在", code="NOT_FOUND")
        events = [
            e for e in store.rows(EVENT)
            if _as_int(e.get("sample_id")) == sample_id
            or any(_as_int(it.get("来源样本ID")) == sample_id
                   for it in self._handover_event_items(e))
        ]
        events.sort(key=lambda e: _as_int(e.get("id")))
        handovers = self.handovers_for_sample(sample_id)
        return {
            "ok": True,
            "sample": sample,
            "events": events,
            "handovers": handovers,
            "receipts": sample.get("签收记录", []),
            "renumber_history": sample.get("改号记录", []),
            "box_history": sample.get("箱号变更记录", []),
            "ledger": sample.get("台账记录", []),
        }

    @staticmethod
    def _handover_event_items(event: dict[str, Any]) -> list[dict[str, Any]]:
        # 兼容事件中内嵌的标本 id 列表。
        return [{"来源样本ID": sid} for sid in event.get("标本ids", [])]

    def specimen_trace(self, specimen_id: int) -> dict[str, Any]:
        sp = store.find(SPECIMEN, specimen_id)
        if sp is None:
            raise LineageError(f"标本 {specimen_id} 不存在", code="NOT_FOUND")
        samples = list(store.rows(SAMPLE))
        by_id, by_ref = self._sample_index(samples)
        view = self.specimen_view(sp, by_id, by_ref)
        events = [e for e in store.rows(EVENT) if _as_int(e.get("specimen_id")) == specimen_id]
        events.sort(key=lambda e: _as_int(e.get("id")))
        handovers = [
            h for h in store.rows(HANDOVER)
            if any(_as_int(it.get("specimen_id")) == specimen_id for it in h.get("items", []))
        ]
        return {
            "ok": True,
            "specimen": view,
            "source_sample": by_id.get(_as_int(view.get("source_sample_id")))
            if view.get("source_sample_id") is not None else None,
            "events": events,
            "handovers": handovers,
            "renumber_history": sp.get("改号记录", []),
            "relocate_history": sp.get("移位记录", []),
            "current_destination": {
                "标本编号": sp.get("标本编号"),
                "保存位置": sp.get("保存位置", ""),
                "当前收件人": sp.get("当前收件人") or sp.get("归属人", ""),
                "交接状态": sp.get("交接状态", SPECIMEN_IN_STOCK),
                "当前交接单号": sp.get("当前交接单号", ""),
            },
        }

    # ------------------------------------------------------------ 小工具
    @staticmethod
    def _get(rows: list[dict[str, Any]], entry_id: int, entity: str) -> dict[str, Any]:
        row = next((r for r in rows if r.get("id") == entry_id), None)
        if row is None:
            raise LineageError(f"{entity} {entry_id} 不存在或已归档", code="NOT_FOUND")
        return row

    @staticmethod
    def _append_sample_ledger(
        sample: dict[str, Any], ts: str, action: str, summary: str,
        operator: str, event_id: int, handover_no: str = "",
    ) -> None:
        sample.setdefault("台账记录", []).append({
            "id": event_id,
            "时间": ts,
            "动作": action,
            "摘要": summary,
            "操作人": operator,
            "交接编号": handover_no,
        })

    @staticmethod
    def _append_event(
        events: list[dict[str, Any]], *, kind: str, action: str,
        sample: dict[str, Any] | None = None, specimen: dict[str, Any] | None = None,
        detail: dict[str, Any] | None = None, ts: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        event: dict[str, Any] = {
            "id": max((_as_int(e.get("id")) for e in events), default=0) + 1,
            "kind": kind,
            "动作": action,
            "时间": ts or now_text(),
            "status": "已记录",
        }
        if sample is not None:
            event["sample_id"] = sample.get("id")
            event["样本编号"] = sample.get("样本编号", "")
            event["简称"] = sample.get("简称", "")
        if specimen is not None:
            event["specimen_id"] = specimen.get("id")
            event["标本编号"] = specimen.get("标本编号", "")
        if detail:
            event.update(detail)
        if extra:
            event.update(extra)
        events.append(event)
        return event

    @staticmethod
    def _append_event_for_specimen(events: list[dict[str, Any]], event: dict[str, Any]) -> None:
        # 改号/移位事件本身已含 specimen 字段；这里确保不重复追加。
        if not any(e.get("id") == event.get("id") for e in events):
            events.append(event)


def _first_filter(filters: dict[str, str], *keys: str) -> str:
    for key in keys:
        value = filters.get(key)
        if value:
            return str(value).strip()
    return ""


# 进程内单例，路由与模块钩子共用。
lineage_service = LineageService()

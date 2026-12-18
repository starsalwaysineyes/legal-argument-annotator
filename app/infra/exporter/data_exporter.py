"""结构化标注数据导出（SRS 3.6.1 JSON + 两表 Excel + 匿名化原始标注）。"""
from __future__ import annotations

import io
import json
from typing import Any

from openpyxl import Workbook

from app.domain.model import RelRecord
from app.domain.notation import format_notations


def build_case_json(
    case_info: dict[str, Any],
    guide_version_no: str,
    final_items: list[dict],
    final_rels: list[dict],
    raw_annotations: list[dict] | None = None,
) -> str:
    props = sorted([x for x in final_items if x["item_kind"] == "PROP"], key=lambda x: x["seq_no"] or 0)
    non_args = sorted([x for x in final_items if x["item_kind"] == "NON_ARG"], key=lambda x: x["char_start"])
    seq_map = {p["item_id"]: p["seq_no"] for p in props}
    rel_recs = [
        RelRecord(r["rel_id"], r["rel_code"], tuple(r["premise_prop_ids"]), r["target_type"], r.get("target_prop_id"), r.get("target_rel_id"))
        for r in final_rels
    ]
    notations = format_notations(rel_recs, seq_map)

    out_props = []
    for p in props:
        out_props.append({
            "no": p["seq_no"],
            "start": p["char_start"],
            "end": p["char_end"],
            "text": p["quote"],
            "label_l1": {"code": p["root_code"], "name": p["root_name"]},
            "label_l2": {"code": p["label_code"], "name": p["label_name"]},
        })

    out_na = [
        {"start": x["char_start"], "end": x["char_end"], "text": x["quote"], "type": x["label_name"]}
        for x in non_args
    ]

    out_rels = []
    for r in final_rels:
        prems = sorted(seq_map[pid] for pid in r["premise_prop_ids"] if pid in seq_map)
        if r["target_type"] == "NONE":
            concl = None
        elif r["target_type"] == "PROP":
            concl = {"proposition": seq_map.get(r["target_prop_id"])}
        else:
            concl = {"relation": notations.get(r["target_rel_id"], "")}
        out_rels.append({
            "type": r["rel_code"],
            "premises": prems,
            "conclusion": concl,
            "notation": notations.get(r["rel_id"], ""),
        })

    payload: dict[str, Any] = {
        "document": {
            "case_no": case_info["case_no"],
            "title": case_info["title"],
            "case_type": case_info.get("case_type", ""),
            "court": case_info.get("court", ""),
        },
        "guide_version": guide_version_no,
        "propositions": out_props,
        "non_arguments": out_na,
        "relations": out_rels,
    }
    if raw_annotations is not None:
        payload["raw_annotations_anonymized"] = raw_annotations
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_task_excel(cases_payload: list[dict[str, Any]]) -> bytes:
    """Export.Data.Excel：包含命题表（含非论证成分）和关系表两个工作表。"""
    wb = Workbook()
    wp = wb.active
    wp.title = "命题表"
    wp.append(["案号", "文书名称", "指南版本", "条目类型", "命题序号", "起始偏移", "结束偏移", "原文", "一级标签代码", "一级标签名称", "二级标签代码", "二级标签名称", "来源"])
    wr = wb.create_sheet("关系表")
    wr.append(["案号", "文书名称", "指南版本", "关系类型", "前提序号", "结论", "形式化符号", "来源"])

    for c in cases_payload:
        info = c["case_info"]
        ver = c["guide_version"]
        seq_map = {x["item_id"]: x["seq_no"] for x in c["final_items"] if x["item_kind"] == "PROP"}
        rel_recs = [
            RelRecord(r["rel_id"], r["rel_code"], tuple(r["premise_prop_ids"]), r["target_type"], r.get("target_prop_id"), r.get("target_rel_id"))
            for r in c["final_rels"]
        ]
        notations = format_notations(rel_recs, seq_map)
        for it in sorted(c["final_items"], key=lambda x: x["char_start"]):
            wp.append([
                info["case_no"], info["title"], ver,
                "命题" if it["item_kind"] == "PROP" else "非论证成分",
                it["seq_no"] if it["item_kind"] == "PROP" else "",
                it["char_start"], it["char_end"], it["quote"],
                it["root_code"], it["root_name"],
                it["label_code"], it["label_name"],
                it.get("source_type", ""),
            ])
        for r in c["final_rels"]:
            prems = ",".join(str(seq_map[pid]) for pid in sorted(r["premise_prop_ids"], key=lambda x: seq_map.get(x, x)) if pid in seq_map)
            concl = "" if r["target_type"] == "NONE" else (
                str(seq_map.get(r["target_prop_id"], "")) if r["target_type"] == "PROP" else notations.get(r["target_rel_id"], "")
            )
            wr.append([
                info["case_no"], info["title"], ver,
                r["rel_code"], prems, concl, notations.get(r["rel_id"], ""), r.get("source_type", ""),
            ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


EXPORT_README = """法律论证标注与教学支持系统 · 导出包字段说明
========================================

1. json/ 目录：每份已完成裁定的文书对应一个 UTF-8 编码 JSON 文件：
   - document: 案号（case_no）、标题（title）、案由（case_type）、法院（court）
   - guide_version: 本任务绑定的标注指南版本号（如 v1.2）
   - propositions: 最终命题列表，start/end 为相对“裁判理由”文本的 [start, end) Unicode 字符偏移（从 0 开始）
   - non_arguments: 非论证成分列表（不编号，不参与关系）
   - relations: 最终关系列表；conclusion 为 {"proposition": 序号} 或 {"relation": "S(8,7)"}（反对关系指向关系时）或 null（同一关系 I）
   - raw_annotations_anonymized: 勾选“包含原始标注”时附带，标注员姓名已脱敏为 A1、A2…

2. annotations.xlsx（勾选 Excel 时）：
   - 命题表：合并列出全部文书的最终命题与非论证成分
   - 关系表：列出全部文书的最终关系及形式化符号

3. graphs/ 目录（勾选 SVG / PNG / JPG 时）：
   - 遵循 UI5 图元标准：方框仅示序号，支持 ●，反对 ○（虚线），组合/匹配 ⊕（附 J/M 角标），同一关系矩形框“/”。

4. guide/ 目录（勾选“附带指南原文件”时）：
   - 包含该任务所用指南版本的存档原文件。

说明：导出结果均为定稿快照，只读不可回导修改（SRS BR10 / Export.ReadOnly）。
"""

"""标注指南解析器（JSON / XLSX / DOCX，模板方法 + 工厂）、模板生成与版本对比（UC01/UC02）。"""
from __future__ import annotations

import io
import json
from typing import Any

from docx import Document
from openpyxl import Workbook, load_workbook


def parse_guide_file(ext: str, data: bytes) -> dict[str, Any]:
    ext = ext.lower()
    if ext == ".json":
        raw = json.loads(data.decode("utf-8"))
        return _normalize_and_validate(raw)
    if ext == ".xlsx":
        return _normalize_and_validate(_parse_xlsx(data))
    if ext == ".docx":
        return _normalize_and_validate(_parse_docx(data))
    raise ValueError(f"不支持的指南格式：{ext}")


def _parse_xlsx(data: bytes) -> dict[str, Any]:
    wb = load_workbook(io.BytesIO(data), data_only=True)
    meta = {}
    if "meta" in wb.sheetnames:
        for row in wb["meta"].iter_rows(min_row=2, values_only=True):
            if row and row[0]:
                meta[str(row[0]).strip()] = str(row[1] or "").strip()
    labels = []
    sheet_lbl = wb["labels"] if "labels" in wb.sheetnames else wb.active
    for idx, row in enumerate(sheet_lbl.iter_rows(min_row=2, values_only=True), start=2):
        if not row or not any(row):
            continue
        vals = [str(v).strip() if v is not None else "" for v in row]
        while len(vals) < 11:
            vals.append("")
        labels.append({
            "category": vals[0] or "PROP",
            "code": vals[1],
            "name": vals[2],
            "parent_code": vals[3],
            "level": int(vals[4]) if vals[4].isdigit() else (2 if vals[3] else 1),
            "definition": vals[5],
            "markers": vals[6],
            "pos_examples": vals[7],
            "neg_examples": vals[8],
            "confused_codes": vals[9],
            "hint": vals[10],
            "source_loc": f"labels 表第 {idx} 行",
        })
    relations = []
    if "relations" in wb.sheetnames:
        for idx, row in enumerate(wb["relations"].iter_rows(min_row=2, values_only=True), start=2):
            if not row or not any(row):
                continue
            vals = [str(v).strip() if v is not None else "" for v in row]
            while len(vals) < 10:
                vals.append("")
            relations.append({
                "code": vals[0],
                "name": vals[1],
                "min_premises": int(vals[2]) if vals[2].isdigit() else 1,
                "max_premises": int(vals[3]) if vals[3].isdigit() else None,
                "require_mixed_level": vals[4].lower() in ("true", "1", "是"),
                "can_target_rel": vals[5].lower() in ("true", "1", "是"),
                "is_directed": vals[6].lower() not in ("false", "0", "否"),
                "glyph_type": vals[7] or "SOLID",
                "definition": vals[8],
                "markers": vals[9],
                "source_loc": f"relations 表第 {idx} 行",
            })
    return {
        "version_no": meta.get("version_no", ""),
        "change_note": meta.get("change_note", ""),
        "labels": labels,
        "relations": relations,
    }


def _parse_docx(data: bytes) -> dict[str, Any]:
    doc = Document(io.BytesIO(data))
    version_no = ""
    change_note = ""
    labels = []
    relations = []
    for i, p in enumerate(doc.paragraphs, start=1):
        t = p.text.strip()
        if t.startswith("版本号：") or t.startswith("版本号:"):
            version_no = t.split("：", 1)[-1].split(":", 1)[-1].strip()
        elif t.startswith("版本说明：") or t.startswith("版本说明:"):
            change_note = t.split("：", 1)[-1].split(":", 1)[-1].strip()
    for t_idx, tbl in enumerate(doc.tables, start=1):
        rows = [[c.text.strip() for c in r.cells] for r in tbl.rows]
        if len(rows) < 2:
            continue
        head = " ".join(rows[0])
        if "代码" in head and "图元" not in head:
            for r_idx, r in enumerate(rows[1:], start=2):
                while len(r) < 11:
                    r.append("")
                if not any(r):
                    continue
                labels.append({
                    "category": r[0] or "PROP",
                    "code": r[1],
                    "name": r[2],
                    "parent_code": r[3],
                    "level": int(r[4]) if r[4].isdigit() else (2 if r[3] else 1),
                    "definition": r[5],
                    "markers": r[6],
                    "pos_examples": r[7],
                    "neg_examples": r[8],
                    "confused_codes": r[9],
                    "hint": r[10],
                    "source_loc": f"表 {t_idx} 第 {r_idx} 行",
                })
        elif "图元" in head:
            for r_idx, r in enumerate(rows[1:], start=2):
                while len(r) < 10:
                    r.append("")
                if not any(r):
                    continue
                relations.append({
                    "code": r[0],
                    "name": r[1],
                    "min_premises": int(r[2]) if r[2].isdigit() else 1,
                    "max_premises": int(r[3]) if r[3].isdigit() else None,
                    "require_mixed_level": r[4].lower() in ("true", "1", "是"),
                    "can_target_rel": r[5].lower() in ("true", "1", "是"),
                    "is_directed": r[6].lower() not in ("false", "0", "否"),
                    "glyph_type": r[7] or "SOLID",
                    "definition": r[8],
                    "markers": r[9],
                    "source_loc": f"表 {t_idx} 第 {r_idx} 行",
                })
    return {"version_no": version_no, "change_note": change_note, "labels": labels, "relations": relations}


def _normalize_and_validate(raw: dict[str, Any]) -> dict[str, Any]:
    issues = []
    version_no = str(raw.get("version_no") or "").strip()
    if not version_no:
        issues.append({"loc": "文件头", "message": "缺少版本号（如 v1.3）。"})
    labels = list(raw.get("labels") or [])
    relations = list(raw.get("relations") or [])
    seen_codes: set[str] = set()
    code_set = {str(x.get("code") or "").strip() for x in labels if str(x.get("code") or "").strip()}
    for i, lb in enumerate(labels):
        loc = lb.get("source_loc") or f"标签 #{i+1}"
        code = str(lb.get("code") or "").strip()
        name = str(lb.get("name") or "").strip()
        defn = str(lb.get("definition") or "").strip()
        parent = str(lb.get("parent_code") or "").strip()
        cat = str(lb.get("category") or "PROP").strip().upper()
        if cat not in ("PROP", "NON_ARG"):
            cat = "PROP"
        lb["category"] = cat
        lb["code"] = code
        lb["name"] = name
        lb["parent_code"] = parent
        lb["definition"] = defn
        if not code:
            issues.append({"loc": loc, "message": "缺少标签代码。"})
        elif code in seen_codes:
            issues.append({"loc": loc, "message": f"标签代码 {code} 重复。"})
        seen_codes.add(code)
        if not name:
            issues.append({"loc": loc, "message": f"标签 {code or i+1} 缺少名称。"})
        if not defn:
            issues.append({"loc": loc, "message": f"标签 {code or name or i+1} 缺少定义。"})
        if parent and parent not in code_set:
            issues.append({"loc": loc, "message": f"标签 {code} 的上级代码 {parent} 不存在。"})
    seen_r: set[str] = set()
    for i, rl in enumerate(relations):
        loc = rl.get("source_loc") or f"关系 #{i+1}"
        code = str(rl.get("code") or "").strip()
        name = str(rl.get("name") or "").strip()
        rl["code"] = code
        rl["name"] = name
        if not code:
            issues.append({"loc": loc, "message": "缺少关系类型代码。"})
        elif code in seen_r:
            issues.append({"loc": loc, "message": f"关系类型代码 {code} 重复。"})
        seen_r.add(code)
        if not name:
            issues.append({"loc": loc, "message": f"关系 {code} 缺少名称。"})
    return {
        "version_no": version_no,
        "change_note": str(raw.get("change_note") or "").strip(),
        "labels": labels,
        "relations": relations,
        "issues": issues,
    }


def diff_guides(old_labels: list[dict], new_labels: list[dict]) -> dict[str, list[dict]]:
    old_map = {x["code"]: x for x in old_labels}
    new_map = {x["code"]: x for x in new_labels}
    added, removed, modified, moved = [], [], [], []
    for code, nb in new_map.items():
        if code not in old_map:
            added.append({"code": code, "name": nb["name"], "category": nb["category"]})
            continue
        ob = old_map[code]
        if (ob.get("parent_code") or "") != (nb.get("parent_code") or ""):
            moved.append({
                "code": code, "name": nb["name"],
                "from": ob.get("parent_code") or "顶层",
                "to": nb.get("parent_code") or "顶层",
            })
        changes = []
        for field, cn in (("name", "名称"), ("definition", "定义"), ("markers", "标志词"), ("pos_examples", "正例"), ("hint", "提示")):
            if (ob.get(field) or "").strip() != (nb.get(field) or "").strip():
                changes.append(cn)
        if changes:
            modified.append({"code": code, "name": nb["name"], "fields": changes})
    for code, ob in old_map.items():
        if code not in new_map:
            removed.append({"code": code, "name": ob["name"], "category": ob["category"]})
    return {"added": added, "removed": removed, "modified": modified, "moved": moved}


def build_template(fmt: str) -> tuple[bytes, str, str]:
    sample = {
        "version_no": "v1.3",
        "change_note": "示例指南导入模板",
        "labels": [
            {"category": "NON_ARG", "code": "NA-1", "name": "争议焦点", "parent_code": "", "level": 1,
             "definition": "法院对双方当事人争议问题的概括。", "markers": "本案的争议焦点为", "pos_examples": "本院认为，本案的争议焦点为……", "neg_examples": "", "confused_codes": "", "hint": ""},
            {"category": "PROP", "code": "SF", "name": "个别事实判断", "parent_code": "", "level": 1,
             "definition": "针对本案具体对象的事实判断。", "markers": "经查明", "pos_examples": "被告于某日入职。", "neg_examples": "根据行业经验……", "confused_codes": "GF", "hint": "只针对本案对象。"},
        ],
        "relations": [
            {"code": "S", "name": "支持关系", "min_premises": 1, "max_premises": 1, "require_mixed_level": False,
             "can_target_rel": False, "is_directed": True, "glyph_type": "SOLID", "definition": "为结论提供支持理由。", "markers": "因为、故"},
        ],
    }
    fmt = fmt.lower()
    if fmt == "json":
        return json.dumps(sample, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", "guide_template.json"
    if fmt == "xlsx":
        wb = Workbook()
        wm = wb.active
        wm.title = "meta"
        wm.append(["key", "value"])
        wm.append(["version_no", sample["version_no"]])
        wm.append(["change_note", sample["change_note"]])
        wl = wb.create_sheet("labels")
        wl.append(["category", "code", "name", "parent_code", "level", "definition", "markers", "pos_examples", "neg_examples", "confused_codes", "hint"])
        for lb in sample["labels"]:
            wl.append([lb[k] for k in ("category", "code", "name", "parent_code", "level", "definition", "markers", "pos_examples", "neg_examples", "confused_codes", "hint")])
        wr = wb.create_sheet("relations")
        wr.append(["code", "name", "min_premises", "max_premises", "require_mixed_level", "can_target_rel", "is_directed", "glyph_type", "definition", "markers"])
        for rl in sample["relations"]:
            wr.append([rl["code"], rl["name"], rl["min_premises"], rl["max_premises"] or "", str(rl["require_mixed_level"]), str(rl["can_target_rel"]), str(rl["is_directed"]), rl["glyph_type"], rl["definition"], rl["markers"]])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "guide_template.xlsx"
    if fmt == "docx":
        doc = Document()
        doc.add_heading("标注指南导入模板", level=1)
        doc.add_paragraph(f"版本号：{sample['version_no']}")
        doc.add_paragraph(f"版本说明：{sample['change_note']}")
        doc.add_heading("标签表", level=2)
        t1 = doc.add_table(rows=1, cols=11)
        for i, h in enumerate(["类别", "代码", "名称", "上级代码", "层级", "定义", "标志词", "正例", "反例", "易混代码", "提示"]):
            t1.rows[0].cells[i].text = h
        for lb in sample["labels"]:
            r = t1.add_row().cells
            for i, k in enumerate(("category", "code", "name", "parent_code", "level", "definition", "markers", "pos_examples", "neg_examples", "confused_codes", "hint")):
                r[i].text = str(lb[k])
        doc.add_heading("关系类型表", level=2)
        t2 = doc.add_table(rows=1, cols=10)
        for i, h in enumerate(["代码", "名称", "最少前提", "最多前提", "兼含个别与一般", "可指向关系", "有向", "图元", "定义", "标志词"]):
            t2.rows[0].cells[i].text = h
        for rl in sample["relations"]:
            r = t2.add_row().cells
            for i, v in enumerate([rl["code"], rl["name"], rl["min_premises"], rl["max_premises"] or "", rl["require_mixed_level"], rl["can_target_rel"], rl["is_directed"], rl["glyph_type"], rl["definition"], rl["markers"]]):
                r[i].text = str(v)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "guide_template.docx"
    raise ValueError("模板格式仅支持 json、xlsx、docx。")

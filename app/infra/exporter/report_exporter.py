"""报表导出：待议清单 Word、学情统计 Excel、分配表 Excel、指南对比 Excel、用户名单模板。"""
from __future__ import annotations

import io
from typing import Any

from docx import Document
from openpyxl import Workbook


def export_expert_docx(items: list[dict[str, Any]]) -> bytes:
    doc = Document()
    doc.add_heading("待专家裁决分歧清单", level=1)
    if not items:
        doc.add_paragraph("当前没有挂起的待专家裁决分歧。")
    else:
        for i, it in enumerate(items, start=1):
            doc.add_heading(f"{i}. {it['case_no']}（{'命题裁定' if it['stage']=='PROP' else '关系裁定'}）", level=2)
            doc.add_paragraph(f"分组键：{it['group_key']}　　提请人：{it.get('creator_name','')}　　状态：{it['status']}")
            doc.add_paragraph(f"分歧说明：{it['description']}")
            snap = it.get("snapshot") or {}
            if snap.get("quote"):
                doc.add_paragraph(f"原文片段：{snap['quote']}")
            if snap.get("votes"):
                doc.add_paragraph("各标注员标法：")
                for who, val in snap["votes"].items():
                    doc.add_paragraph(f"  · {who}：{val}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_stats_excel(class_name: str, kp_rows: list[dict], student_rows: list[dict]) -> bytes:
    wb = Workbook()
    w1 = wb.active
    w1.title = "知识点掌握度"
    w1.append(["教学班", "知识点", "模块", "总作答处数", "正确处数", "正确率(%)", "状态"])
    for r in kp_rows:
        w1.append([class_name, r["name"], r["module"], r["total_cnt"], r["correct_cnt"], r["rate"] if r["rate"] is not None else "数据不足", r["level"]])
    w2 = wb.create_sheet("学生汇总")
    w2.append(["教学班", "学号", "姓名", "总作答处数", "正确处数", "正确率(%)"])
    for s in student_rows:
        w2.append([class_name, s["user_no"], s["name"], s["total_cnt"], s["correct_cnt"], s["rate"] if s["rate"] is not None else "—"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_guide_diff_excel(ver_a: str, ver_b: str, diff: dict[str, list[dict]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"{ver_a}_vs_{ver_b}"[:31]
    ws.append(["变更类型", "标签代码", "标签名称", "详情"])
    for x in diff["added"]:
        ws.append(["新增", x["code"], x["name"], x.get("category", "")])
    for x in diff["removed"]:
        ws.append(["删除", x["code"], x["name"], x.get("category", "")])
    for x in diff["moved"]:
        ws.append(["移动层级", x["code"], x["name"], f"{x['from']} → {x['to']}"])
    for x in diff["modified"]:
        ws.append(["内容修改", x["code"], x["name"], "、".join(x["fields"])])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_assign_excel(task_name: str, rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "任务分配表"
    ws.append(["任务名称", "案号", "文书名称", "阶段", "标注员", "裁定者"])
    for r in rows:
        ws.append([task_name, r["case_no"], r["title"], r["stage"], "、".join(r["annotators"]), r.get("judge_name", "")])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_user_import_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "users"
    ws.append(["姓名", "学号/工号", "邮箱", "角色（逗号分隔：ADMIN/TEACHER/ANNOTATOR/STUDENT/JUDGE）", "教学班（可选）"])
    ws.append(["示例学生", "2026099", "demo099@law.edu.cn", "STUDENT,ANNOTATOR", "2026秋 法学1班"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

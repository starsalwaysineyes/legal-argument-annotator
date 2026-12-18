"""裁判文书提取器（PDF / DOCX / TXT，含元数据正则与裁判理由定位，SI5 / UC03）。"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

import pdfplumber
from charset_normalizer import from_bytes
from docx import Document

_CASE_NO_RE = re.compile(r"[（(]\d{4}[）)][\u4e00-\u9fa5A-Za-z0-9]{1,12}\d+号|最高法指导案例\s*\d+\s*号")
_COURT_RE = re.compile(r"([\u4e00-\u9fa5]{2,20}(?:最高|高级|中级|基层)?人民法院|[\u4e00-\u9fa5]{2,12}知识产权法院)")
_DATE_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")
_CN_DATE_RE = re.compile(r"([二〇一二三四五六七八九零○]{4})年([一二三四五六七八九十]{1,2})月([一二三四五六七八九十]{1,3})日")
_CAUSE_RE = re.compile(r"((?:侵害|确认|请求)?[\u4e00-\u9fa5]{2,18}纠纷)")
_REASON_START_RE = re.compile(r"本院认为[：:，,]?")
_REASON_END_RE = re.compile(r"(?:\n|^)\s*(?:审\s*判\s*长|审\s*判\s*员|如不服本判决|二[〇○零一二三四五六七八九]{3}年)")

_CN_DIGITS = {"〇": 0, "○": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_num(s: str) -> int:
    if len(s) == 4 and all(c in _CN_DIGITS for c in s):
        return int("".join(str(_CN_DIGITS[c]) for c in s))
    if s == "十":
        return 10
    if "十" in s:
        a, b = s.split("十", 1)
        return (_CN_DIGITS.get(a, 1) if a else 1) * 10 + (_CN_DIGITS.get(b, 0) if b else 0)
    return _CN_DIGITS.get(s, 0)


@dataclass
class ExtractedDoc:
    full_text: str
    reasoning_text: str
    reasoning_start: int
    reasoning_end: int
    case_no: str
    title: str
    case_type: str
    court: str
    judged_at: str | None
    is_scan: bool
    has_reasoning: bool


def normalize_newlines(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text(ext: str, data: bytes) -> str:
    ext = ext.lower()
    if ext == ".txt":
        best = from_bytes(data).best()
        raw = str(best) if best is not None else data.decode("utf-8", errors="replace")
        return normalize_newlines(raw)
    if ext == ".docx":
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        return normalize_newlines("\n".join(parts))
    if ext == ".pdf":
        parts = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                if t.strip():
                    parts.append(t)
        return normalize_newlines("\n".join(parts))
    raise ValueError(f"不支持的文书格式：{ext}")


def parse_case_text(full_text: str, fallback_title: str = "") -> ExtractedDoc:
    text = normalize_newlines(full_text)
    if len(re.sub(r"\s+", "", text)) < 10:
        return ExtractedDoc("", "", 0, 0, "", fallback_title, "未分类", "", None, True, False)

    m_no = _CASE_NO_RE.search(text[:800])
    case_no = m_no.group(0).strip() if m_no else ""

    m_court = _COURT_RE.search(text[:300])
    court = m_court.group(1) if m_court else ""

    m_cause = _CAUSE_RE.search(text[:1000])
    cause = m_cause.group(1) if m_cause else "未分类"
    case_type = (
        "技术秘密" if "技术秘密" in cause or "商业秘密" in cause else
        "商标纠纷" if "商标" in cause else
        "合同纠纷" if "合同" in cause else
        "行政诉讼" if "行政" in text[:400] else
        cause[:20]
    )

    judged_at = None
    m_dt = _DATE_RE.search(text[-400:])
    if m_dt:
        judged_at = f"{int(m_dt.group(1)):04d}-{int(m_dt.group(2)):02d}-{int(m_dt.group(3)):02d}"
    else:
        m_cd = _CN_DATE_RE.search(text[-400:])
        if m_cd:
            y, mo, d = _cn_num(m_cd.group(1)), _cn_num(m_cd.group(2)), _cn_num(m_cd.group(3))
            if 1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
                judged_at = f"{y:04d}-{mo:02d}-{d:02d}"

    m_rs = _REASON_START_RE.search(text)
    has_reasoning = False
    if m_rs:
        rs = m_rs.start()
        m_re = _REASON_END_RE.search(text, m_rs.end())
        re_pos = m_re.start() if m_re else len(text)
        if re_pos > rs + 5:
            has_reasoning = True
            reasoning_start, reasoning_end = rs, re_pos
        else:
            reasoning_start, reasoning_end = rs, len(text)
            has_reasoning = reasoning_end > reasoning_start
    else:
        reasoning_start, reasoning_end = 0, len(text)

    title = cause if cause != "未分类" else (fallback_title or "未命名裁判文书")
    return ExtractedDoc(
        full_text=text,
        reasoning_text=text[reasoning_start:reasoning_end].strip(),
        reasoning_start=reasoning_start,
        reasoning_end=reasoning_end,
        case_no=case_no,
        title=title[:150],
        case_type=case_type,
        court=court,
        judged_at=judged_at,
        is_scan=False,
        has_reasoning=has_reasoning,
    )

"""幂等演示数据初始化脚本（当 SEED_DEMO=true 时在容器启动后自动执行）。

灌入内容：
  - 9 名教学与标注用户（admin 由 init_admin.py 创建；演示统一口令 Demo1234）
  - 1 个教学班（2026秋 法学1班，邀请码 LAW2026A）
  - 2 个指南版本：v1.1（PUBLISHED，含旧归类 GM-C）与 v1.2（CURRENT，含 6 类非论证成分、SM-C 移位、5 类关系）
  - 自动初始化的知识点树 + 4 条自定义易混知识点及 kp_error_rule
  - 7 份真实裁判文书（覆盖全部 5 个任务流转态 + 1 份待分配 + 1 份商标权教学样例）
  - 2 个标注任务（技术秘密案例第二批 ACTIVE、合同纠纷第一批 COMPLETED）
  - 3 位标注员的命题/关系分歧标注、定稿快照（含嵌套反对关系 A(9, S(8,7))）、2 条待专家裁决
  - 2 份已发布标准样例、2 份已发布针对性练习、历史作答与真实 domain.comparer 评判/掌握度/日汇总
  - 站内通知、操作审计日志、导出历史记录、示例反馈留言
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.domain.comparer import compare_propositions, compare_relations
from app.domain.mastery import compute_mastery
from app.domain.model import RelRecord, SpanItem
from app.infra.security import hash_password

DEMO_USERS = [
    ("T001", "李老师", "li@law.edu.cn", ["TEACHER", "ADMIN"]),
    ("T002", "陈老师", "chenls@law.edu.cn", ["JUDGE", "TEACHER"]),
    ("T003", "张老师", "zhangls@law.edu.cn", ["JUDGE"]),
    ("2026001", "林同学", "lin@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
    ("2026002", "王同学", "wang@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
    ("2026003", "陈同学", "chen@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
    ("2026004", "赵同学", "zhao@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
    ("2026005", "周同学", "zhou@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
    ("2026006", "吴同学", "wu@law.edu.cn", ["STUDENT", "ANNOTATOR"]),
]

V12_LABELS = [
    # (category, code, name, parent_code, level, definition, markers, pos, neg, confused, hint)
    ("NON_ARG", "NA-1", "争议焦点", "", 1, "法院对双方当事人争议问题的概括。表述不确定，不是任何一方的主张。", "本案的争议焦点为、争议焦点在于", "本院认为，本案的争议焦点为：魏某方是否侵害了李某方的技术秘密。", "", "", "不编号，不参与关系标注。"),
    ("NON_ARG", "NA-2", "态度声明", "", 1, "法院对某一主张表达的态度。本身没有实质内容，不是可判断真假的陈述。", "本院不予采纳、本院予以支持、本院不予支持", "对魏某方的该项主张，本院不予采纳。", "魏某方主张其系自主研发。", "SM-N", "容易与个别规范判断混淆：只表达态度、不含实质内容。"),
    ("NON_ARG", "NA-3", "总结性陈述", "", 1, "法院在整个说理最后做出的总结。", "综上、综上所述", "综上所述，魏某方应承担停止侵害、赔偿损失的民事责任。", "", "", ""),
    ("NON_ARG", "NA-4", "判决依据", "", 1, "紧跟在总结性陈述之后，法院作出判决所依据的法律或司法解释。", "依照……之规定、根据……的规定", "依照《中华人民共和国反不正当竞争法》第九条之规定，判决如下：", "", "GM-L", "主文前引条文属于判决依据（非论证），说理中引条文属于 GM-L。"),
    ("NON_ARG", "NA-5", "判决结果", "", 1, "紧跟在判决依据之后的判决主文内容。", "判决如下、裁定如下", "魏某方于本判决生效之日起十日内赔偿经济损失人民币三百万元。", "", "", ""),
    ("NON_ARG", "NA-6", "其他非论证成分", "", 1, "无法归入上述类型的非论证成分，如诉讼费负担。", "案件受理费由……负担", "案件受理费由魏某方负担。", "", "", ""),

    ("PROP", "SF", "个别事实判断", "", 1, "本案中具体对象的事实。只针对本案，不能重复适用于其他案件。", "经查明、本院认定", "李某方原技术人员张某等五人离职后即入职魏某方。", "根据行业经验，研发周期通常不少于两年。", "GF", "判断：能否搬到别的案子里用？不能 → SF。"),
    ("PROP", "GF", "一般事实判断", "", 1, "为规范适用提供经验或背景支撑的判断，可重复适用于其他案件。", "根据行业经验、按照社会常识、依据经验法则", "根据行业经验，一款新底盘从立项到量产的研发周期通常不少于两年。", "魏某方在六个月内推出了底盘。", "SF", "能搬到别的案子里用 → GF。"),
    ("PROP", "SM", "个别规范判断", "", 1, "针对本案主体作出的、带有法律评价色彩的判断。", "", "", "", "GM", "一级分类，请继续选至二级（SM-N / SM-C）。"),
    ("PROP", "SM-N", "普通个别规范判断", "SM", 2, "法院、行政机关或当事人针对本案作出的带法律评价判断。", "构成……、应予……、不予支持", "故可以认定，魏某方以不正当手段获取并使用了李某方的技术秘密。", "对魏某方主张本院不予采纳。", "NA-2", "须含实质法律评价内容。"),
    ("PROP", "SM-C", "合同及合同解释", "SM", 2, "描述合同条款，或对合同条款作出的解释。", "协议约定、合同约定、双方约定", "双方签订的《保密协议》约定，张某离职后两年内不得从事相同工作。", "", "GM-L", "v1.2 已将本项从 GM 下移至 SM 下。"),
    ("PROP", "GM", "一般规范判断", "", 1, "构成法律论证的规范基础，连接个案事实与裁判结论。", "", "", "", "SM", "一级分类，请继续选至二级（GM-L/I/U/M/O）。"),
    ("PROP", "GM-L", "法律条文", "GM", 2, "广义法源，即权威性规范性文件。必须原封不动引用条文。", "《××法》第×条规定、依照《××法》", "《中华人民共和国反不正当竞争法》第九条第一款规定，经营者不得以盗窃……获取权利人的商业秘密。", "据此，以不正当手段获取并使用即属于侵权。", "GM-I", "仅原封不动引用条文才标 GM-L；解释含义标 GM-I。"),
    ("PROP", "GM-I", "法律解释", "GM", 2, "针对法律条文的含义、适用范围或适用条件作出的解释性判断，具一般性。", "应当理解为、可以解释为、该条规定的本意在于", "据此，以不正当手段获取并使用他人技术秘密的行为，即属于侵害商业秘密的行为。", "《反不正当竞争法》第九条规定……", "GM-L", "不是条文原文，而是适用于所有案件的解释。"),
    ("PROP", "GM-U", "习惯与行业惯例", "GM", 2, "商事交易习惯或行业通行规则、行业标准。", "按照交易习惯、行业通常做法是、行业标准", "按照植物品种鉴定行业标准，同一品种遗传相似度应在 95% 以上。", "", "", ""),
    ("PROP", "GM-M", "道德与价值观念", "GM", 2, "原则性的价值判断，如公序良俗、公平原则、诚实信用。", "公序良俗、公平原则、诚实信用原则", "该行为有悖诚实信用原则，不应予以保护。", "", "", ""),
    ("PROP", "GM-O", "其他规范判断", "GM", 2, "无法稳定归入上述类型的规范判断。", "根据相关政策精神、依照……管理规定", "根据有关部门发布的通知精神，该类业务应当纳入监管。", "", "", ""),
]

REL_TYPES = [
    ("S", "支持关系", 1, 1, False, False, True, "SOLID", "前一个要素为后一个要素的成立提供理由或解释。", "因为、故、因此", "法律条文支持法律解释。"),
    ("A", "反对关系", 1, 1, False, True, True, "HOLLOW", "攻击一个要素，或攻击要素之间的一条关系。", "虽然……但是、尽管、然而", "未提交研发记录反对自主研发主张；或反对某条支持关系。"),
    ("J", "组合关系", 2, None, False, False, True, "PLUS", "多个前提必须放在一起才能支持结论，缺一不可。", "同时、结合、加之", "拿掉任意一个前提结论不成立 → 组合关系。"),
    ("M", "匹配关系", 2, None, True, False, True, "PLUS", "规范与事实之间的对应：须同时含个别判断与一般判断。", "据此、对照上述规定", "一端一般规范，一端本案事实。"),
    ("I", "同一关系", 2, None, False, False, False, "RECT", "多个命题语义上表达同一判断内容（无向）。", "即、也就是说、换言之", "两条命题语义几乎完全相同。"),
]

# 案件 1：（2023）民终 1234 号（与原型完全一致的 18 句）
CASE1_SEGS = [
    ("本院认为，本案的争议焦点为：魏某方是否侵害了李某方的技术秘密，以及如何确定其民事责任。", "NON_ARG", "NA-1", False),
    ("《中华人民共和国反不正当竞争法》第九条第一款规定，经营者不得以盗窃、贿赂、欺诈、胁迫或者其他不正当手段获取权利人的商业秘密。", "PROP", "GM-L", False),
    ("据此，以不正当手段获取并使用他人技术秘密的行为，即属于侵害商业秘密的行为。", "PROP", "GM-I", True),
    ("李某方原技术人员张某等五人离职后即入职魏某方，从事与原岗位相同的底盘研发工作。", "PROP", "SF", False),
    ("魏某方在张某等人入职后六个月内即推出了同类电动汽车底盘。", "PROP", "SF", False),
    ("根据行业经验，一款新底盘从立项到量产的研发周期通常不少于两年。", "PROP", "GF", False),
    ("经技术比对，魏某系列全部型号电动汽车使用了与李某方相同的底盘技术。", "PROP", "SF", False),
    ("故可以认定，魏某方以不正当手段获取并使用了李某方的技术秘密。", "PROP", "SM-N", True),
    ("魏某方主张其底盘技术系自主研发，", "PROP", "SF", False),
    ("但其未能提交任何研发记录予以证明。", "PROP", "SF", False),
    ("对魏某方的该项主张，本院不予采纳。", "NON_ARG", "NA-2", False),
    ("双方签订的《保密协议》约定，张某离职后两年内不得从事与原岗位相同的工作。", "PROP", "SM-C", False),
    ("魏某方的上述行为构成对李某方技术秘密的侵害；", "PROP", "SM-N", False),
    ("被诉车型所用底盘与涉案技术秘密构成实质相同。", "PROP", "SF", True),
    ("综上所述，魏某方应承担停止侵害、赔偿损失的民事责任。", "NON_ARG", "NA-3", False),
    ("依照《中华人民共和国反不正当竞争法》第九条、第十七条之规定，判决如下：", "NON_ARG", "NA-4", True),
    ("魏某方于本判决生效之日起十日内赔偿李某方经济损失人民币三百万元。", "NON_ARG", "NA-5", False),
    ("案件受理费由魏某方负担。", "NON_ARG", "NA-6", False),
]

CASE_TM_SEGS = [
    ("本院认为，本案争议焦点为被告在网店商品页使用涉案标识是否侵害原告注册商标专用权。", "NON_ARG", "NA-1", False),
    ("《中华人民共和国商标法》第五十七条规定，未经商标注册人的许可，在同一种商品上使用与其注册商标相同的商标的，属于侵犯注册商标专用权。", "PROP", "GM-L", False),
    ("据此，在网店商品详情页中突出使用他人商标，亦属于在商品上使用。", "PROP", "GM-I", True),
    ("被告在其网店销售的运动鞋上使用了「飞跃」标识。", "PROP", "SF", False),
    ("原告对「飞跃」商标享有合法有效的注册商标专用权。", "PROP", "SF", False),
    ("对原告的该项权属主张，本院予以支持。", "NON_ARG", "NA-2", False),
    ("被告的行为侵犯了原告的注册商标专用权。", "PROP", "SM-N", True),
    ("依照《中华人民共和国商标法》第五十七条、第六十三条之规定，判决如下：", "NON_ARG", "NA-4", False),
    ("被告立即停止侵害并赔偿原告经济损失人民币二十万元。", "NON_ARG", "NA-5", False),
]

CASE_SHORT_SEGS = [
    ("本院认为，双方签订的《设备采购合同》系真实意思表示，合法有效。", "PROP", "SM-C", False),
    ("《中华人民共和国民法典》第五百七十七条规定，当事人一方不履行合同义务的，应当承担继续履行、采取补救措施或者赔偿损失等违约责任。", "PROP", "GM-L", False),
    ("合同约定乙方应于2022年6月30日前交付全部精密机床。", "PROP", "SM-C", True),
    ("截至2022年9月1日，乙方仍未交付涉案设备。", "PROP", "SF", False),
    ("故乙方已构成根本违约，应当承担违约责任。", "PROP", "SM-N", False),
    ("乙方辩称延期系因不可抗力所致，", "PROP", "SF", False),
    ("但乙方未提供任何气象或政府部门出具的证明文件。", "PROP", "SF", True),
    ("对乙方该项抗辩，本院不予采纳。", "NON_ARG", "NA-2", False),
    ("综上所述，原告主张解除合同并赔偿损失于法有据。", "NON_ARG", "NA-3", False),
]


def build_text_and_spans(segs: list[tuple[str, str, str, bool]]):
    parts = []
    spans = []
    cursor = 0
    for txt, kind, code, br in segs:
        start = cursor
        parts.append(txt)
        cursor += len(txt)
        end = cursor
        spans.append((start, end, txt, kind, code))
        if br:
            parts.append("\n")
            cursor += 1
    return "".join(parts), spans


def insert_prop_items(conn, table: str, fk_col: str, fk_val: int, spans, lbl_map: dict[str, int], extra_cols=None):
    seq = 0
    ids = []
    for s, e, txt, kind, code in spans:
        state = "LABELED" if code != "PENDING" else "PENDING"
        if kind == "PROP":
            seq += 1
            sq = seq
        else:
            sq = None
        lid = lbl_map[code] if code != "PENDING" else None
        if table == "final_prop":
            row = conn.execute(
                """
                INSERT INTO final_prop (tc_id, item_kind, seq_no, char_start, char_end, quote, label_id, source_type, source_user_ids, reason, decided_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING item_id
                """,
                (fk_val, kind, sq, s, e, txt, lid, *(extra_cols or ("UNANIMOUS", Jsonb([]), "", None))),
            ).fetchone()
        elif table == "std_prop":
            row = conn.execute(
                """
                INSERT INTO std_prop (std_id, item_kind, seq_no, char_start, char_end, quote, label_id, explain)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING item_id
                """,
                (fk_val, kind, sq, s, e, txt, lid, (extra_cols or {}).get(code, "") if isinstance(extra_cols, dict) else ""),
            ).fetchone()
        else:
            row = conn.execute(
                f"""
                INSERT INTO {table} ({fk_col}, item_kind, seq_no, char_start, char_end, quote, label_id, state)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING item_id
                """,
                (fk_val, kind, sq, s, e, txt, lid, state),
            ).fetchone()
        ids.append((row["item_id"], sq, kind, code))
    return ids


def insert_rel(conn, rel_tbl: str, arg_tbl: str, fk_col: str, fk_val: int, arg_prop_col: str,
               rel_code: str, prem_ids: list[int], target_type: str, target_prop_id=None, target_rel_id=None,
               extra: dict | None = None) -> int:
    if rel_tbl == "final_rel":
        ex = extra or {}
        row = conn.execute(
            """
            INSERT INTO final_rel (tc_id, rel_code, target_type, target_prop_id, target_rel_id, source_type, source_user_ids, reason, decided_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING rel_id
            """,
            (fk_val, rel_code, target_type, target_prop_id, target_rel_id,
             ex.get("source_type", "ADOPTED"), Jsonb(ex.get("source_user_ids", [])),
             ex.get("reason", ""), ex.get("decided_by")),
        ).fetchone()
    elif rel_tbl == "std_rel":
        row = conn.execute(
            """
            INSERT INTO std_rel (std_id, rel_code, target_type, target_prop_id, target_rel_id, explain)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING rel_id
            """,
            (fk_val, rel_code, target_type, target_prop_id, target_rel_id, (extra or {}).get("explain", "")),
        ).fetchone()
    else:
        row = conn.execute(
            f"""
            INSERT INTO {rel_tbl} ({fk_col}, rel_code, target_type, target_prop_id, target_rel_id)
            VALUES (%s, %s, %s, %s, %s) RETURNING rel_id
            """,
            (fk_val, rel_code, target_type, target_prop_id, target_rel_id),
        ).fetchone()
    rid = row["rel_id"]
    for pid in prem_ids:
        conn.execute(f"INSERT INTO {arg_tbl} (rel_id, {arg_prop_col}) VALUES (%s, %s)", (rid, pid))
    return rid


def seed_demo() -> None:
    url = os.environ["DATABASE_URL"]
    now = datetime.now(timezone.utc)
    demo_pwd_hash = hash_password("Demo1234")

    with psycopg.connect(url, row_factory=dict_row, autocommit=False) as conn:
        exists = conn.execute("SELECT 1 FROM guide_version WHERE version_no = 'v1.2'").fetchone()
        if exists:
            print("[seed_demo] demo data already present (guide v1.2 exists); skipping.")
            return

        print("[seed_demo] populating rich demo dataset...")
        # 1. Users
        umap: dict[str, int] = {}
        for uno, name, email, roles in DEMO_USERS:
            r = conn.execute("SELECT user_id FROM app_user WHERE user_no = %s", (uno,)).fetchone()
            if r is None:
                r = conn.execute(
                    """
                    INSERT INTO app_user (user_no, name, email, pwd_hash, status, must_change_pwd)
                    VALUES (%s, %s, %s, %s, 'ACTIVE', false) RETURNING user_id
                    """,
                    (uno, name, email, demo_pwd_hash),
                ).fetchone()
            uid = r["user_id"]
            umap[name] = uid
            for rc in roles:
                conn.execute("INSERT INTO user_role (user_id, role_code) VALUES (%s, %s) ON CONFLICT DO NOTHING", (uid, rc))

        li_id, chen_j_id, zhang_j_id = umap["李老师"], umap["陈老师"], umap["张老师"]
        lin_id, wang_id, chen_s_id = umap["林同学"], umap["王同学"], umap["陈同学"]
        zhao_id, zhou_id, wu_id = umap["赵同学"], umap["周同学"], umap["吴同学"]

        # 2. Class
        cls_id = conn.execute(
            """
            INSERT INTO class_room (name, term, teacher_id, invite_code, status)
            VALUES ('2026秋 法学1班', '2026-2027-1', %s, 'LAW2026A', 'ACTIVE') RETURNING class_id
            """,
            (li_id,),
        ).fetchone()["class_id"]
        for sid in (lin_id, wang_id, chen_s_id, zhao_id, zhou_id, wu_id):
            conn.execute("INSERT INTO class_member (class_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (cls_id, sid))

        # 3. Guides v1.1 (PUBLISHED) & v1.2 (CURRENT)
        v11_id = conn.execute(
            """
            INSERT INTO guide_version (version_no, status, issued_at, change_note, created_by)
            VALUES ('v1.1', 'PUBLISHED', %s, '早期版本：合同及合同解释归在 GM-C，不含非论证成分细分。', %s) RETURNING version_id
            """,
            (now - timedelta(days=60), li_id),
        ).fetchone()["version_id"]
        v11_lmap: dict[str, int] = {}
        v11_pending_parents: list[tuple[int, str]] = []
        for idx, (cat, code, name, parent, lvl, defn, mk, pos, neg, cf, hint) in enumerate(V12_LABELS):
            if cat == "NON_ARG" and code in ("NA-5", "NA-6"):
                continue
            c_use, p_use = ("GM-C", "GM") if code == "SM-C" else (code, parent)
            pid = v11_lmap.get(p_use) if p_use else None
            lid = conn.execute(
                """
                INSERT INTO label (version_id, category, code, name, level, parent_id, definition, markers, pos_examples, neg_examples, confused_codes, hint, order_no)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING label_id
                """,
                (v11_id, cat, c_use, name, lvl, pid, defn, mk, pos, neg, cf, hint, idx + 1),
            ).fetchone()["label_id"]
            v11_lmap[c_use] = lid
            if p_use and pid is None:
                v11_pending_parents.append((lid, p_use))
        for lid, p_use in v11_pending_parents:
            if p_use in v11_lmap:
                conn.execute("UPDATE label SET parent_id = %s WHERE label_id = %s", (v11_lmap[p_use], lid))
        for idx, rt in enumerate(REL_TYPES):
            conn.execute(
                """
                INSERT INTO guide_relation_type (version_id, code, name, min_premises, max_premises, require_mixed_level, can_target_rel, is_directed, glyph_type, definition, markers, pos_examples, order_no)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (v11_id, *rt, idx + 1),
            )

        v12_id = conn.execute(
            """
            INSERT INTO guide_version (version_no, status, issued_at, change_note, created_by)
            VALUES ('v1.2', 'CURRENT', %s, '新增完整 6 类非论证成分；合同及合同解释由 GM-C 调整至 SM-C；反对关系支持指向已有关系。', %s) RETURNING version_id
            """,
            (now - timedelta(days=15), li_id),
        ).fetchone()["version_id"]
        lmap: dict[str, int] = {}
        for idx, (cat, code, name, parent, lvl, defn, mk, pos, neg, cf, hint) in enumerate(V12_LABELS):
            pid = lmap.get(parent)
            lid = conn.execute(
                """
                INSERT INTO label (version_id, category, code, name, level, parent_id, definition, markers, pos_examples, neg_examples, confused_codes, hint, order_no)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING label_id
                """,
                (v12_id, cat, code, name, lvl, pid, defn, mk, pos, neg, cf, hint, idx + 1),
            ).fetchone()["label_id"]
            lmap[code] = lid
        for idx, rt in enumerate(REL_TYPES):
            conn.execute(
                """
                INSERT INTO guide_relation_type (version_id, code, name, min_premises, max_premises, require_mixed_level, can_target_rel, is_directed, glyph_type, definition, markers, pos_examples, order_no)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (v12_id, *rt, idx + 1),
            )

        # 4. Knowledge points (auto-init from v1.2 + custom confusing rules)
        kp_by_code: dict[str, int] = {}
        order = 1
        for cat, code, name, parent, lvl, defn, *_ in V12_LABELS:
            if cat == "PROP" or code in ("NA-1", "NA-2", "NA-3", "NA-4"):
                pkp = kp_by_code.get(parent)
                kid = conn.execute(
                    """
                    INSERT INTO knowledge_point (kp_code, name, description, module, parent_id, default_label_code, order_no)
                    VALUES (%s,%s,%s,'PROP',%s,%s,%s) RETURNING kp_id
                    """,
                    (f"KP-{code}", name, defn, pkp, code, order),
                ).fetchone()["kp_id"]
                kp_by_code[code] = kid
                order += 1
        # 补齐剩余 NA 默认知识点
        for code, name in (("NA-5", "判决结果"), ("NA-6", "其他非论证成分")):
            kid = conn.execute(
                "INSERT INTO knowledge_point (kp_code, name, description, module, default_label_code, order_no) VALUES (%s,%s,%s,'PROP',%s,%s) RETURNING kp_id",
                (f"KP-{code}", name, name, code, order),
            ).fetchone()["kp_id"]
            kp_by_code[code] = kid
            order += 1
        for rt in REL_TYPES:
            code, name, *_, defn, _, _ = rt
            kid = conn.execute(
                "INSERT INTO knowledge_point (kp_code, name, description, module, default_rel_code, order_no) VALUES (%s,%s,%s,'REL',%s,%s) RETURNING kp_id",
                (f"KP-REL-{code}", name, defn, code, order),
            ).fetchone()["kp_id"]
            kp_by_code[f"REL:{code}"] = kid
            order += 1
        kp_li = conn.execute(
            "INSERT INTO knowledge_point (kp_code, name, description, module, order_no) VALUES ('KP-C1','法律条文与法律解释的区分','原封不动引用标 GM-L，解释含义标 GM-I。','CUSTOM',100) RETURNING kp_id"
        ).fetchone()["kp_id"]
        kp_jm = conn.execute(
            "INSERT INTO knowledge_point (kp_code, name, description, module, order_no) VALUES ('KP-C2','组合关系与匹配关系的区分','匹配关系要求兼含个别判断与一般判断。','CUSTOM',101) RETURNING kp_id"
        ).fetchone()["kp_id"]
        kp_na = conn.execute(
            "INSERT INTO knowledge_point (kp_code, name, description, module, order_no) VALUES ('KP-C3','态度声明与规范判断的区分','“本院予以支持/不予采纳”为非论证成分。','CUSTOM',102) RETURNING kp_id"
        ).fetchone()["kp_id"]
        conn.execute("INSERT INTO kp_error_rule (error_key, kp_id, description) VALUES ('PROP:LABEL_DIFF:GM-I:GM-L', %s, '把法律解释误标为法律条文')", (kp_li,))
        conn.execute("INSERT INTO kp_error_rule (error_key, kp_id, description) VALUES ('PROP:LABEL_DIFF:GM-L:GM-I', %s, '把法律条文误标为法律解释')", (kp_li,))
        conn.execute("INSERT INTO kp_error_rule (error_key, kp_id, description) VALUES ('REL:REL_TYPE_DIFF:M:J', %s, '把匹配关系误标为组合关系')", (kp_jm,))
        conn.execute("INSERT INTO kp_error_rule (error_key, kp_id, description) VALUES ('REL:REL_TYPE_DIFF:J:S', %s, '把组合关系拆为支持关系')", (kp_jm,))
        conn.execute("INSERT INTO kp_error_rule (error_key, kp_id, description) VALUES ('PROP:EXTRA:SM-N', %s, '误把态度声明标为个别规范判断')", (kp_na,))

        # 5. Cases
        c1_r, c1_spans = build_text_and_spans(CASE1_SEGS)
        c1_full = f"江苏省高级人民法院民事判决书\n（2023）民终 1234 号\n原告李某方与被告魏某方侵害技术秘密纠纷一案……\n\n{c1_r}\n\n审判长　周某某\n二〇二三年八月十五日"
        c1_rs = c1_full.index(c1_r)

        tm_r, tm_spans = build_text_and_spans(CASE_TM_SEGS)
        tm_full = f"南京市中级人民法院民事判决书\n（2023）苏01民终 886 号\n原告与被告侵害商标权纠纷一案……\n\n{tm_r}\n\n审判长　赵某某\n2023年10月12日"

        sh_r, sh_spans = build_text_and_spans(CASE_SHORT_SEGS)
        sh_full = f"苏州市中级人民法院民事判决书\n（2022）民初 1180 号\n买卖合同纠纷一案……\n\n{sh_r}\n\n2022年11月20日"

        def add_case(cno, title, ctype, court, jdate, full, reason, status="ASSIGNED", batch="B2026-01"):
            rs = full.index(reason)
            return conn.execute(
                """
                INSERT INTO case_doc (case_no, title, case_type, court, judged_at, full_text, reasoning_text, reasoning_start, reasoning_end, char_count, batch_no, status, created_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING case_id
                """,
                (cno, title, ctype, court, jdate, full, reason, rs, rs + len(reason), len(full), batch, status, li_id),
            ).fetchone()["case_id"]

        cid_1234 = add_case("（2023）民终 1234 号", "侵害技术秘密纠纷", "技术秘密", "江苏省高级人民法院", "2023-08-15", c1_full, c1_r)
        cid_21 = add_case("（2023）知民终 21 号", "新能源电池技术秘密纠纷", "技术秘密", "最高人民法院知识产权法庭", "2023-09-02", c1_full.replace("1234", "21"), c1_r)
        cid_45 = add_case("（2023）行终 45 号", "行政处罚及设备许可纠纷", "行政诉讼", "江苏省高级人民法院", "2023-07-18", sh_full.replace("1180", "45"), sh_r)
        cid_88 = add_case("（2023）民终 88 号", "软件源代码技术秘密纠纷", "技术秘密", "江苏省高级人民法院", "2023-06-11", c1_full.replace("1234", "88"), c1_r)
        cid_1180 = add_case("（2022）民初 1180 号", "精密机床买卖合同纠纷", "合同纠纷", "苏州市中级人民法院", "2022-11-20", sh_full, sh_r)
        cid_309 = add_case("（2024）民终 309 号", "智能驾驶算法商业秘密纠纷", "技术秘密", "北京知识产权法院", "2024-03-08", c1_full.replace("1234", "309"), c1_r, status="UNASSIGNED", batch="B2026-02")
        cid_tm = add_case("（2023）苏01民终 886 号", "侵害商标权纠纷（教学样例）", "商标纠纷", "南京市中级人民法院", "2023-10-12", tm_full, tm_r, status="UNASSIGNED", batch="B2026-TEACH")

        # 6. Tasks covering all 5 stages
        t_active = conn.execute(
            """
            INSERT INTO task (name, description, guide_version_id, due_at, status, created_by)
            VALUES ('技术秘密案例标注（第二批）', '依据指南 v1.2 完成命题标注、裁定与关系标注。', %s, %s, 'ACTIVE', %s) RETURNING task_id
            """,
            (v12_id, now + timedelta(days=5), li_id),
        ).fetchone()["task_id"]

        t_done = conn.execute(
            """
            INSERT INTO task (name, description, guide_version_id, due_at, status, created_by)
            VALUES ('合同纠纷案例标注（第一批）', '第一批已完成定稿，可直接导出 ZIP 压缩包。', %s, %s, 'COMPLETED', %s) RETURNING task_id
            """,
            (v12_id, now - timedelta(days=7), li_id),
        ).fetchone()["task_id"]

        def add_tc(tid, cid, judge_id, stage, assignees):
            tc_id = conn.execute(
                "INSERT INTO task_case (task_id, case_id, judge_id, stage, deadline) VALUES (%s,%s,%s,%s,%s) RETURNING tc_id",
                (tid, cid, judge_id, stage, now + timedelta(days=5)),
            ).fetchone()["tc_id"]
            for u in assignees:
                conn.execute("INSERT INTO task_assignee (tc_id, user_id) VALUES (%s,%s)", (tc_id, u))
            return tc_id

        # TC-A: 1234 in PROP_ANNOTATING (王、陈已提交；林仍在草稿，可演示 UC06 自动保存 + 提交推进!)
        tc_1234 = add_tc(t_active, cid_1234, chen_j_id, "PROP_ANNOTATING", [lin_id, wang_id, chen_s_id])
        ap_lin = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',3) RETURNING ap_id", (tc_1234, lin_id)).fetchone()["ap_id"]
        # 林同学先标前 10 句（含 1 条 PENDING，演示提交拦截或继续标完）
        lin_spans = list(c1_spans[:10])
        lin_spans[9] = (lin_spans[9][0], lin_spans[9][1], lin_spans[9][2], "PROP", "PENDING")
        insert_prop_items(conn, "annotation_prop_item", "ap_id", ap_lin, lin_spans, lmap)

        for uid, tweak in ((wang_id, {2: "GM-L", 5: "SF"}), (chen_s_id, {1: "GM-I", 7: "GM-O"})):
            ap = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',5,%s) RETURNING ap_id", (tc_1234, uid, now - timedelta(hours=4))).fetchone()["ap_id"]
            sp = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(c1_spans)]
            insert_prop_items(conn, "annotation_prop_item", "ap_id", ap, sp, lmap)

        # TC-B: 21 in WAIT_PROP_JUDGE (3人全提交含分歧，可演示命题裁定 + 采纳一致项 + 专家裁决!)
        tc_21 = add_tc(t_active, cid_21, chen_j_id, "WAIT_PROP_JUDGE", [lin_id, wang_id, chen_s_id])
        for uid, tweak in ((lin_id, {}), (wang_id, {2: "GM-L", 5: "SF"}), (chen_s_id, {1: "GM-I", 7: "GM-O"})):
            ap = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',4,%s) RETURNING ap_id", (tc_21, uid, now - timedelta(days=1))).fetchone()["ap_id"]
            sp = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(c1_spans)]
            insert_prop_items(conn, "annotation_prop_item", "ap_id", ap, sp, lmap)
        conn.execute("INSERT INTO adjudication (tc_id, stage, judge_id, status) VALUES (%s,'PROP',%s,'IN_PROGRESS')", (tc_21, chen_j_id))
        # 挂起 1 条待专家裁决
        conn.execute(
            """
            INSERT INTO expert_case (tc_id, stage, group_key, snapshot, description, status, created_by)
            VALUES (%s, 'PROP', %s, %s, '「据此，以不正当手段获取并使用……」算法律解释还是法律条文？三位标注员存在分歧。', 'OPEN', %s)
            """,
            (tc_21, f"P:{c1_spans[2][0]}:{c1_spans[2][1]}", Jsonb({"quote": c1_spans[2][2], "votes": {"林同学": "GM-I", "王同学": "GM-L", "陈同学": "GM-I"}}), chen_j_id),
        )

        # TC-C: 45 in REL_ANNOTATING (命题已定稿，林同学正在标关系，可演示 UI5 论证图与 A(a,S(b,c))!)
        tc_45 = add_tc(t_active, cid_45, zhang_j_id, "WAIT_PROP_JUDGE", [lin_id, wang_id])
        for uid, tweak in ((lin_id, {1: "GM-I"}), (wang_id, {})):
            ap = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',3,%s) RETURNING ap_id", (tc_45, uid, now - timedelta(days=3))).fetchone()["ap_id"]
            sp = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(sh_spans)]
            insert_prop_items(conn, "annotation_prop_item", "ap_id", ap, sp, lmap)
        fp45 = insert_prop_items(conn, "final_prop", "tc_id", tc_45, sh_spans, lmap, ("UNANIMOUS", Jsonb([lin_id, wang_id]), "", zhang_j_id))
        fp45_by_seq = {sq: iid for iid, sq, k, _ in fp45 if k == "PROP"}
        conn.execute("UPDATE task_case SET stage = 'REL_ANNOTATING' WHERE tc_id = %s", (tc_45,))
        ar_lin45 = conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',2) RETURNING ar_id", (tc_45, lin_id)).fetchone()["ar_id"]
        insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar_lin45, "final_prop_id", "J", [fp45_by_seq[3], fp45_by_seq[4]], "PROP", fp45_by_seq[5])
        insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar_lin45, "final_prop_id", "M", [fp45_by_seq[2], fp45_by_seq[4]], "PROP", fp45_by_seq[5])
        r_a45 = insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar_lin45, "final_prop_id", "A", [fp45_by_seq[6]], "PROP", fp45_by_seq[5])
        insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar_lin45, "final_prop_id", "A", [fp45_by_seq[7]], "REL", target_rel_id=r_a45)

        # TC-D: 88 in WAIT_REL_JUDGE (关系全提交，可演示关系裁定!)
        tc_88 = add_tc(t_active, cid_88, chen_j_id, "WAIT_PROP_JUDGE", [lin_id, wang_id])
        for uid, tweak in ((lin_id, {2: "GM-L", 5: "SF"}), (wang_id, {10: "NA-2"})):
            ap = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',4,%s) RETURNING ap_id", (tc_88, uid, now - timedelta(days=4))).fetchone()["ap_id"]
            sp = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(c1_spans)]
            insert_prop_items(conn, "annotation_prop_item", "ap_id", ap, sp, lmap)
        fp88 = insert_prop_items(conn, "final_prop", "tc_id", tc_88, c1_spans, lmap, ("ADOPTED", Jsonb([lin_id]), "", chen_j_id))
        fp88_s = {sq: iid for iid, sq, k, _ in fp88 if k == "PROP"}
        conn.execute("UPDATE task_case SET stage = 'WAIT_REL_JUDGE' WHERE tc_id = %s", (tc_88,))
        ar_l88 = conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',3,%s) RETURNING ar_id", (tc_88, lin_id, now - timedelta(hours=12))).fetchone()["ar_id"]
        ar_w88 = conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',3,%s) RETURNING ar_id", (tc_88, wang_id, now - timedelta(hours=10))).fetchone()["ar_id"]
        for ar, use_j3 in ((ar_l88, True), (ar_w88, False)):
            insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "S", [fp88_s[1]], "PROP", fp88_s[2])
            if use_j3:
                insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "J", [fp88_s[3], fp88_s[4], fp88_s[5]], "PROP", fp88_s[7])
            else:
                insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "J", [fp88_s[3], fp88_s[4]], "PROP", fp88_s[7])
            insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "I", [fp88_s[6], fp88_s[12]], "NONE")
            insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "M", [fp88_s[2], fp88_s[12]], "PROP", fp88_s[11])
        conn.execute("INSERT INTO adjudication (tc_id, stage, judge_id, status) VALUES (%s,'REL',%s,'IN_PROGRESS')", (tc_88, chen_j_id))
        conn.execute(
            """
            INSERT INTO expert_case (tc_id, stage, group_key, snapshot, description, status, created_by)
            VALUES (%s, 'REL', 'R:J(3,4,5)→7', %s, '结论 7 是由 3、4、5 组合支持，还是 3、4 组合加 5 单独支持？', 'OPEN', %s)
            """,
            (tc_88, Jsonb({"quote": c1_spans[7][2], "votes": {"林同学": "J(3,4,5)→7", "王同学": "J(3,4)→7"}}), chen_j_id),
        )

        # TC-E: 1180 COMPLETED (含最终命题+关系含嵌套反对，可直接导出 + 自查!)
        tc_1180 = add_tc(t_done, cid_1180, zhang_j_id, "WAIT_PROP_JUDGE", [lin_id, wang_id])
        # 保存两份原始命题标注以支持 Export.Raw 与 UC18 自查
        for uid, tweak in ((lin_id, {}), (wang_id, {2: "GM-L"})):
            ap = conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',3,%s) RETURNING ap_id", (tc_1180, uid, now - timedelta(days=9))).fetchone()["ap_id"]
            sp = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(sh_spans)]
            insert_prop_items(conn, "annotation_prop_item", "ap_id", ap, sp, lmap)
        fp1180 = insert_prop_items(conn, "final_prop", "tc_id", tc_1180, sh_spans, lmap, ("UNANIMOUS", Jsonb([lin_id, wang_id]), "一致采纳", zhang_j_id))
        fp1180_s = {sq: iid for iid, sq, k, _ in fp1180 if k == "PROP"}
        conn.execute("UPDATE task_case SET stage = 'WAIT_REL_JUDGE' WHERE tc_id = %s", (tc_1180,))
        # 保存两份原始关系标注以支持 Export.Raw 与 UC18 关系自查
        for uid, has_opp in ((lin_id, True), (wang_id, False)):
            ar = conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version, submitted_at) VALUES (%s,%s,'SUBMITTED',2,%s) RETURNING ar_id", (tc_1180, uid, now - timedelta(days=8))).fetchone()["ar_id"]
            insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "M", [fp1180_s[2], fp1180_s[4]], "PROP", fp1180_s[5])
            rs_u = insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "J" if has_opp else "S", [fp1180_s[3], fp1180_s[4]] if has_opp else [fp1180_s[4]], "PROP", fp1180_s[5])
            if has_opp:
                insert_rel(conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", ar, "final_prop_id", "A", [fp1180_s[6]], "REL", target_rel_id=rs_u)
        insert_rel(conn, "final_rel", "final_rel_arg", "tc_id", tc_1180, "final_prop_id", "M", [fp1180_s[2], fp1180_s[4]], "PROP", fp1180_s[5], extra={"source_type": "UNANIMOUS", "decided_by": zhang_j_id})
        r_s = insert_rel(conn, "final_rel", "final_rel_arg", "tc_id", tc_1180, "final_prop_id", "J", [fp1180_s[3], fp1180_s[4]], "PROP", fp1180_s[5], extra={"source_type": "ADOPTED", "decided_by": zhang_j_id})
        r_opp = insert_rel(conn, "final_rel", "final_rel_arg", "tc_id", tc_1180, "final_prop_id", "A", [fp1180_s[6]], "REL", target_rel_id=r_s, extra={"source_type": "ADOPTED", "decided_by": zhang_j_id})
        insert_rel(conn, "final_rel", "final_rel_arg", "tc_id", tc_1180, "final_prop_id", "A", [fp1180_s[7]], "REL", target_rel_id=r_opp, extra={"source_type": "JUDGE_REDO", "reason": "未举证直接反驳不可抗力抗辩链路", "decided_by": zhang_j_id})
        conn.execute("UPDATE task_case SET stage = 'COMPLETED' WHERE tc_id = %s", (tc_1180,))
        conn.execute("INSERT INTO adjudication (tc_id, stage, judge_id, status, finished_at) VALUES (%s,'PROP',%s,'DONE',%s)", (tc_1180, zhang_j_id, now - timedelta(days=8)))
        conn.execute("INSERT INTO adjudication (tc_id, stage, judge_id, status, finished_at) VALUES (%s,'REL',%s,'DONE',%s)", (tc_1180, zhang_j_id, now - timedelta(days=7)))

        # 7. Standard samples (2 published)
        std_tm = conn.execute(
            "INSERT INTO std_annotation (case_id, version_id, author_id, status, difficulty, note, published_at) VALUES (%s,%s,%s,'PUBLISHED','EASY','商标侵权入门样例：重点区分 GM-L 与 GM-I、NA-2 态度声明。',%s) RETURNING std_id",
            (cid_tm, v12_id, li_id, now - timedelta(days=10)),
        ).fetchone()["std_id"]
        sp_tm = insert_prop_items(conn, "std_prop", "std_id", std_tm, tm_spans, lmap, {
            "GM-I": "该句是对商标法第五十七条含义的解释，而非原文引用。",
            "NA-2": "“本院予以支持”仅表达态度，属于非论证成分。",
        })
        sp_tm_s = {sq: iid for iid, sq, k, _ in sp_tm if k == "PROP"}
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_tm, "std_prop_id", "S", [sp_tm_s[1]], "PROP", sp_tm_s[2], extra={"explain": "法条为解释提供依据"})
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_tm, "std_prop_id", "J", [sp_tm_s[3], sp_tm_s[4]], "PROP", sp_tm_s[5], extra={"explain": "使用行为与商标权缺一不可"})
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_tm, "std_prop_id", "M", [sp_tm_s[2], sp_tm_s[3]], "PROP", sp_tm_s[5], extra={"explain": "法律解释与本案事实匹配"})

        std_1234 = conn.execute(
            "INSERT INTO std_annotation (case_id, version_id, author_id, status, difficulty, note, published_at) VALUES (%s,%s,%s,'PUBLISHED','HARD','综合进阶样例：含 12 个命题、同一关系与嵌套组合关系。',%s) RETURNING std_id",
            (cid_1234, v12_id, li_id, now - timedelta(days=8)),
        ).fetchone()["std_id"]
        sp_12 = insert_prop_items(conn, "std_prop", "std_id", std_1234, c1_spans, lmap, {"SM-C": "v1.2 中合同约定归于 SM-C。"})
        sp_12_s = {sq: iid for iid, sq, k, _ in sp_12 if k == "PROP"}
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_1234, "std_prop_id", "S", [sp_12_s[1]], "PROP", sp_12_s[2])
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_1234, "std_prop_id", "J", [sp_12_s[3], sp_12_s[4], sp_12_s[5]], "PROP", sp_12_s[7])
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_1234, "std_prop_id", "I", [sp_12_s[6], sp_12_s[12]], "NONE")
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_1234, "std_prop_id", "M", [sp_12_s[2], sp_12_s[12]], "PROP", sp_12_s[11])
        insert_rel(conn, "std_rel", "std_rel_arg", "std_id", std_1234, "std_prop_id", "S", [sp_12_s[10]], "PROP", sp_12_s[11])

        for sid_std, spans in ((std_tm, tm_spans), (std_1234, c1_spans)):
            cnts: dict[int, int] = {}
            for _, _, _, _, code in spans:
                kid = kp_by_code.get(code)
                if kid:
                    cnts[kid] = cnts.get(kid, 0) + 1
            for kid, cnt in cnts.items():
                conn.execute("INSERT INTO std_annotation_kp (std_id, kp_id, hit_count) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (sid_std, kid, cnt))

        # 8. Exercises
        ex1 = conn.execute(
            "INSERT INTO exercise (title, kp_id, std_id, class_id, scope, due_at, instruction, status, created_by) VALUES ('第 1 次课后练习：商标权基础标注', %s, %s, %s, 'BOTH', %s, '注意区分法律条文与法律解释。', 'PUBLISHED', %s) RETURNING exercise_id",
            (kp_li, std_tm, cls_id, now + timedelta(days=3), li_id),
        ).fetchone()["exercise_id"]
        ex2 = conn.execute(
            "INSERT INTO exercise (title, kp_id, std_id, class_id, scope, due_at, instruction, status, created_by) VALUES ('组合与匹配关系专项训练', %s, %s, %s, 'REL', %s, '直接基于标准命题练习关系标注。', 'PUBLISHED', %s) RETURNING exercise_id",
            (kp_jm, std_1234, cls_id, now + timedelta(days=6), li_id),
        ).fetchone()["exercise_id"]
        for sid in (lin_id, wang_id, chen_s_id, zhao_id, zhou_id, wu_id):
            conn.execute("INSERT INTO exercise_target (exercise_id, student_id) VALUES (%s,%s)", (ex1, sid))
        for sid in (lin_id, wang_id, chen_s_id):
            conn.execute("INSERT INTO exercise_target (exercise_id, student_id) VALUES (%s,%s)", (ex2, sid))

        # 9. Seed rich multi-attempt practice history + real domain evaluations + mastery + stats
        base_tm_items = [
            SpanItem(iid, k, s, e, lmap[c], c, next(x[2] for x in V12_LABELS if x[1]==c), c.split("-")[0], sq, "LABELED", t, "")
            for (iid, sq, k, c), (s, e, t, _, _) in zip(sp_tm, tm_spans)
        ]
        base_tm_rels = [
            RelRecord(1, "S", (sp_tm_s[1],), "PROP", sp_tm_s[2]),
            RelRecord(2, "J", (sp_tm_s[3], sp_tm_s[4]), "PROP", sp_tm_s[5]),
            RelRecord(3, "M", (sp_tm_s[2], sp_tm_s[3]), "PROP", sp_tm_s[5]),
        ]
        seq_tm = {sp_tm_s[k]: k for k in sp_tm_s}

        def record_tm_attempt(ex_ref, att_no, sid, tweak, match_ok, j_ok, days_ago, spent=760):
            sub_t = now - timedelta(days=days_ago)
            att_id = conn.execute(
                "INSERT INTO attempt (exercise_id, std_id, student_id, attempt_no, scope, prop_status, status, is_late, started_at, submitted_at, spent_sec) VALUES (%s,%s,%s,%s,'BOTH','SUBMITTED','SUBMITTED',false,%s,%s,%s) RETURNING attempt_id",
                (ex_ref, std_tm, sid, att_no, sub_t - timedelta(seconds=spent), sub_t, spent),
            ).fetchone()["attempt_id"]
            my_spans = [(s, e, t, k, tweak.get(i, c)) for i, (s, e, t, k, c) in enumerate(tm_spans)]
            atp_ids = insert_prop_items(conn, "attempt_prop", "attempt_id", att_id, my_spans, lmap)
            my_items = [
                SpanItem(iid, k, s, e, lmap[c], c, next(x[2] for x in V12_LABELS if x[1]==c), c.split("-")[0], sq, "LABELED", t, "")
                for (iid, sq, k, c), (s, e, t, _, _) in zip(atp_ids, my_spans)
            ]
            j_code = "J" if j_ok else "M"
            m_code = "M" if match_ok else "J"
            insert_rel(conn, "attempt_rel", "attempt_rel_arg", "attempt_id", att_id, "std_prop_id", "S", [sp_tm_s[1]], "PROP", sp_tm_s[2])
            insert_rel(conn, "attempt_rel", "attempt_rel_arg", "attempt_id", att_id, "std_prop_id", j_code, [sp_tm_s[3], sp_tm_s[4]], "PROP", sp_tm_s[5])
            insert_rel(conn, "attempt_rel", "attempt_rel_arg", "attempt_id", att_id, "std_prop_id", m_code, [sp_tm_s[2], sp_tm_s[3]], "PROP", sp_tm_s[5])
            my_rels = [
                RelRecord(11, "S", (sp_tm_s[1],), "PROP", sp_tm_s[2]),
                RelRecord(12, j_code, (sp_tm_s[3], sp_tm_s[4]), "PROP", sp_tm_s[5]),
                RelRecord(13, m_code, (sp_tm_s[2], sp_tm_s[3]), "PROP", sp_tm_s[5]),
            ]
            p_rows, p_rate, p_st = compare_propositions(tm_r, my_items, base_tm_items)
            r_rows, r_rate, r_st = compare_relations(my_rels, base_tm_rels, seq_tm)
            ev_id = conn.execute(
                "INSERT INTO evaluation (source_type, attempt_id, user_id, stage, std_id, prop_rate, rel_rate, summary, evaluated_at) VALUES ('PRACTICE',%s,%s,'BOTH',%s,%s,%s,%s,%s) RETURNING eval_id",
                (att_id, sid, std_tm, p_rate, r_rate, Jsonb({"prop": p_st, "rel": r_st}), sub_t),
            ).fetchone()["eval_id"]
            for idx, dr in enumerate(p_rows + r_rows, start=1):
                if dr.subject == "PROP":
                    kid = kp_by_code.get(dr.std_code or dr.my_code, kp_li)
                    if dr.diff_type == "LABEL_DIFF" and {dr.std_code, dr.my_code} == {"GM-I", "GM-L"}:
                        kid = kp_li
                else:
                    kid = kp_by_code.get(f"REL:{dr.std_code or dr.my_code}", kp_jm)
                    if dr.diff_type == "REL_TYPE_DIFF" and {dr.std_code, dr.my_code} == {"M", "J"}:
                        kid = kp_jm
                conn.execute(
                    "INSERT INTO diff_item (eval_id, item_no, subject, diff_type, is_match, ref_notation, std_label_id, my_label_id, std_text, my_text, quote_snippet, kp_id, hint) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (ev_id, idx, dr.subject, dr.diff_type, dr.is_match, dr.ref_notation, dr.std_label_id, dr.my_label_id, dr.std_text, dr.my_text, dr.quote_snippet, kid, dr.hint),
                )
                conn.execute(
                    """
                    INSERT INTO stats_daily_summary (stat_date, user_id, kp_id, source_type, total_cnt, correct_cnt)
                    VALUES (%s,%s,%s,'PRACTICE',1,%s)
                    ON CONFLICT (stat_date, user_id, kp_id, source_type)
                    DO UPDATE SET total_cnt = stats_daily_summary.total_cnt + 1,
                                  correct_cnt = stats_daily_summary.correct_cnt + EXCLUDED.correct_cnt,
                                  updated_at = now()
                    """,
                    (sub_t.date(), sid, kid, 1 if dr.is_match else 0),
                )

        # 课后练习 1（每位学生 1 次，含典型易混差异）
        record_tm_attempt(ex1, 1, lin_id, {2: "GM-L"}, False, True, 1, 680)
        record_tm_attempt(ex1, 1, wang_id, {2: "GM-L"}, False, False, 2, 820)
        record_tm_attempt(ex1, 1, chen_s_id, {2: "GM-L", 4: "GF"}, False, False, 3, 910)
        record_tm_attempt(ex1, 1, zhao_id, {}, True, True, 2, 640)
        record_tm_attempt(ex1, 1, zhou_id, {2: "GM-L"}, True, True, 1, 790)

        # 自由练习多轮历史（让个人掌握度与班级学情同时呈现 已掌握/一般/薄弱/样本不足 四档）
        record_tm_attempt(None, 1, lin_id, {2: "GM-L", 6: "SM-C"}, False, True, 6, 940)
        record_tm_attempt(None, 2, lin_id, {2: "GM-L", 4: "GF"}, True, False, 4, 780)
        record_tm_attempt(None, 3, lin_id, {}, True, True, 2, 590)
        record_tm_attempt(None, 1, wang_id, {2: "GM-L", 6: "SM-C"}, False, True, 5, 880)
        record_tm_attempt(None, 2, wang_id, {2: "GM-L"}, False, False, 3, 810)
        record_tm_attempt(None, 1, chen_s_id, {2: "GM-L", 6: "GM-I"}, False, False, 4, 960)
        record_tm_attempt(None, 1, zhao_id, {2: "GM-L"}, False, True, 5, 720)
        record_tm_attempt(None, 2, zhao_id, {}, True, True, 3, 610)
        record_tm_attempt(None, 1, zhou_id, {4: "GF"}, False, True, 4, 830)

        # 重算 mastery_record
        pairs = conn.execute(
            "SELECT DISTINCT e.user_id, d.kp_id FROM diff_item d JOIN evaluation e ON e.eval_id=d.eval_id WHERE e.source_type='PRACTICE'"
        ).fetchall()
        for pr in pairs:
            recs = conn.execute(
                "SELECT d.is_match, e.evaluated_at FROM diff_item d JOIN evaluation e ON e.eval_id=d.eval_id WHERE e.user_id=%s AND d.kp_id=%s AND e.source_type='PRACTICE' ORDER BY e.evaluated_at DESC, d.item_no DESC",
                (pr["user_id"], pr["kp_id"]),
            ).fetchall()
            mr = compute_mastery([r["is_match"] for r in recs], len(recs))
            last_err = next((r["evaluated_at"] for r in recs if not r["is_match"]), None)
            conn.execute(
                """
                INSERT INTO mastery_record (student_id, kp_id, window_cnt, window_correct_cnt, total_cnt, master_rate, level, last_error_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (student_id, kp_id) DO UPDATE SET
                  window_cnt=EXCLUDED.window_cnt, window_correct_cnt=EXCLUDED.window_correct_cnt,
                  total_cnt=EXCLUDED.total_cnt, master_rate=EXCLUDED.master_rate,
                  level=EXCLUDED.level, last_error_at=EXCLUDED.last_error_at, updated_at=now()
                """,
                (pr["user_id"], pr["kp_id"], mr.window_cnt, mr.window_correct_cnt, mr.total_cnt, mr.master_rate, mr.level, last_err),
            )

        # 林同学指南阅读进度（8/17）
        for code in ("NA-1", "NA-2", "NA-3", "SF", "GF", "SM-N", "GM-L", "GM-I"):
            conn.execute(
                "INSERT INTO label_read_progress (user_id, version_id, label_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (lin_id, v12_id, lmap[code]),
            )

        # 10. Notifications, feedback & audit logs
        notifs = [
            (lin_id, "GUIDE_PUBLISHED", "标注指南 v1.2 已发布", "新增 6 类非论证成分，「合同及合同解释」由 GM-C 移至 SM-C。", "#guides-learn"),
            (lin_id, "TASK_ASSIGNED", "收到新标注任务", "李老师分配了《（2023）民终 1234 号》，请完成命题标注并提交。", f"#annotate-prop/{tc_1234}"),
            (lin_id, "EXERCISE_PUBLISHED", "收到新针对性练习", "李老师布置了《组合与匹配关系专项训练》，请前往练习中心完成。", "#practice"),
            (chen_j_id, "PROP_ALL_SUBMITTED", "有文书待命题裁定", "《（2023）知民终 21 号》3 位标注员均已提交命题标注。", f"#adjudicate-prop/{tc_21}"),
            (chen_j_id, "REL_ALL_SUBMITTED", "有文书待关系裁定", "《（2023）民终 88 号》关系标注已全员提交。", f"#adjudicate-rel/{tc_88}"),
            (li_id, "FEEDBACK", "收到指南修订建议", "陈老师在裁定过程中建议：在 GM-I 中补充一条关于司法解释适用范围的反例。", "#notifications"),
            (li_id, "EXPORT_READY", "第一批合同纠纷任务已全部定稿", "《合同纠纷案例标注（第一批）》已全部完成关系裁定，可前往成果导出中心打包 ZIP。", "#exports"),
        ]
        for uid, et, title, content, link in notifs:
            conn.execute(
                "INSERT INTO notification (user_id, event_type, title, content, link) VALUES (%s,%s,%s,%s,%s)",
                (uid, et, title, content, link),
            )

        conn.execute(
            "INSERT INTO feedback_message (msg_type, ref_id, sender_id, receiver_id, content) VALUES ('GUIDE_FB', %s, %s, %s, '建议在 GM-I 中补充一条关于司法解释适用范围的反例。')",
            (v12_id, chen_j_id, li_id),
        )
        conn.execute(
            "INSERT INTO feedback_message (msg_type, ref_id, sender_id, receiver_id, content) VALUES ('DIFF_Q', %s, %s, %s, '老师您好，商标权练习中「据此，在网店商品详情页中突出使用他人商标…」为何标为 GM-I 而不是 GM-L？')",
            (ex1, wang_id, li_id),
        )
        # 预排队一条已定稿任务的真实导出记录，由 Worker 启动后自动打包 ZIP（含 JSON/Excel/SVG/PNG）
        conn.execute(
            """
            INSERT INTO export_record (task_id, operator_id, case_ids, options, file_name, status, progress)
            VALUES (%s, %s, %s, %s, 'export_合同纠纷案例标注_第一批_演示包.zip', 'PENDING', 0)
            """,
            (
                t_done,
                li_id,
                Jsonb([cid_1180]),
                Jsonb({"json": True, "excel": True, "svg": True, "png": True, "jpg": False, "include_raw": False, "include_guide": True}),
            ),
        )
        conn.execute(
            "INSERT INTO audit_log (user_id, role_code, action, target_type, target_id, detail) VALUES (%s,'TEACHER','PUBLISH_GUIDE','guide_version',%s,'{\"version\":\"v1.2\"}'::jsonb)",
            (li_id, str(v12_id)),
        )
        conn.execute(
            "INSERT INTO audit_log (user_id, role_code, action, target_type, target_id, detail) VALUES (%s,'TEACHER','PUBLISH_TASK','task',%s,'{\"name\":\"技术秘密案例标注（第二批）\"}'::jsonb)",
            (li_id, str(t_active)),
        )
        # 触发已定稿阶段的 UC18 自查评判生成（含 caseNo，由 worker 异步处理）
        for tc_ref, stg, cno in (
            (tc_45, "PROP", "（2023）行终 45 号"),
            (tc_88, "PROP", "（2023）民终 88 号"),
            (tc_1180, "PROP", "（2022）民初 1180 号"),
            (tc_1180, "REL", "（2022）民初 1180 号"),
        ):
            conn.execute(
                "INSERT INTO outbox_event (event_type, dedup_key, payload, status) VALUES ('STAGE_FINALIZED', %s, %s, 'PENDING') ON CONFLICT DO NOTHING",
                (f"tc:{tc_ref}:final:{stg}", Jsonb({"tcId": tc_ref, "stage": stg, "caseNo": cno})),
            )
        conn.commit()
        print("[seed_demo] completed successfully!")
        print("[seed_demo] Demo password for seeded users: Demo1234 (e.g. T001 李老师, T002 陈老师, 2026001 林同学)")


if __name__ == "__main__":
    seed_demo()

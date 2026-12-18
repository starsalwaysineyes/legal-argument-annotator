"""独立后台 Worker：消费 outbox_event、执行异步导出 ZIP、清理过期会话与幂等日志。"""
from __future__ import annotations

import logging
import signal
import time
from datetime import timedelta

import psycopg
from psycopg.rows import dict_row

from app.config import settings
from app.infra.mailer import send_mail
from app.service.common import create_notification, recalc_mastery, utcnow
from app.service.export_service import run_export_job
from app.service.teaching_service import generate_formal_evaluations

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [worker] %(levelname)s %(message)s",
)
logger = logging.getLogger("worker")
_running = True


def _stop(*_args):
    global _running
    logger.info("shutdown signal received, stopping...")
    _running = False


def _notify_user(conn, user_id: int, event_type: str, title: str, content: str, link: str) -> None:
    create_notification(conn, user_id, event_type, title, content, link)
    u = conn.execute("SELECT email, status FROM app_user WHERE user_id = %s", (user_id,)).fetchone()
    if u and u["status"] == "ACTIVE" and u["email"]:
        send_mail(u["email"], f"【法律论证标注系统】{title}", f"{content}\n\n请登录系统查看：{link}")


def _handle_event(conn, ev: dict) -> None:
    et = ev["event_type"]
    p = ev["payload"] or {}
    if et == "SEND_EMAIL":
        send_mail(p.get("to", ""), p.get("subject", "系统通知"), p.get("body", ""))
    elif et == "TASK_ASSIGNED":
        _notify_user(conn, int(p["userId"]), et, "收到新标注任务", f"任务《{p.get('taskName','')}》已分配给您，请进入工作台完成命题标注。", f"#annotate-prop/{p['tcId']}")
    elif et == "PROP_ALL_SUBMITTED":
        if p.get("judgeId"):
            _notify_user(conn, int(p["judgeId"]), et, "有文书待命题裁定", f"任务文书 #{p['tcId']} 的全部标注员已完成命题提交，请及时裁定。", f"#adjudicate-prop/{p['tcId']}")
    elif et == "REL_ALL_SUBMITTED":
        if p.get("judgeId"):
            _notify_user(conn, int(p["judgeId"]), et, "有文书待关系裁定", f"任务文书 #{p['tcId']} 的全部标注员已完成关系提交，请及时裁定。", f"#adjudicate-rel/{p['tcId']}")
    elif et == "GUIDE_PUBLISHED":
        users = conn.execute("SELECT user_id FROM app_user WHERE status = 'ACTIVE'").fetchall()
        for u in users:
            create_notification(conn, u["user_id"], et, f"标注指南 {p.get('versionNo','')} 已发布", p.get("changeNote") or "新版本指南已上线，请查阅。", "#guides")
    elif et == "EXERCISE_PUBLISHED":
        _notify_user(conn, int(p["userId"]), et, "收到新针对性练习", f"教师布置了练习《{p.get('title','')}》，请前往练习中心完成。", "#practice")
    elif et == "REMIND":
        stage = p.get("stage", "")
        link = f"#annotate-rel/{p['tcId']}" if stage == "REL_ANNOTATING" else (f"#adjudicate-prop/{p['tcId']}" if "JUDGE" in stage else f"#annotate-prop/{p['tcId']}")
        _notify_user(conn, int(p["userId"]), et, f"进度催办：{p.get('caseNo','')}", f"{p.get('senderName','老师')} 提醒您尽快处理文书 {p.get('caseNo','')}。{p.get('note','')}", link)
    elif et == "FEEDBACK":
        if p.get("userId"):
            create_notification(conn, int(p["userId"]), et, p.get("title", "新留言"), p.get("content", ""), p.get("link", "#dashboard"))
    elif et == "STAGE_FINALIZED":
        tc_id = int(p["tcId"])
        stage = p.get("stage", "PROP")
        cnt = generate_formal_evaluations(conn, tc_id, stage)
        logger.info("STAGE_FINALIZED tc=%s stage=%s generated %d formal evaluations", tc_id, stage, cnt)
        anns = conn.execute("SELECT user_id FROM task_assignee WHERE tc_id = %s", (tc_id,)).fetchall()
        case_no = p.get("caseNo", f"#{tc_id}")
        if stage == "PROP":
            for a in anns:
                _notify_user(conn, a["user_id"], et, "命题已定稿，可开始关系标注", f"《{case_no}》命题已裁定定稿，请进入关系标注工作台，也可在练习中心查看命题自查对比。", f"#annotate-rel/{tc_id}")
        else:
            for a in anns:
                _notify_user(conn, a["user_id"], et, "关系已定稿，可查看自查对比", f"《{case_no}》已完成全部标注与裁定，请前往练习中心查看正式自查报告。", "#practice")
    elif et == "MASTERY_RECALC":
        recalc_mastery(conn, int(p["studentId"]), int(p["kpId"]))
    else:
        logger.warning("unknown outbox event_type: %s", et)


def process_outbox_batch(conn) -> int:
    rows = conn.execute(
        """
        SELECT * FROM outbox_event
         WHERE status = 'PENDING' AND next_retry_at <= now()
         ORDER BY event_id
         LIMIT 20
         FOR UPDATE SKIP LOCKED
        """
    ).fetchall()
    if not rows:
        return 0
    for ev in rows:
        try:
            with conn.transaction():
                _handle_event(conn, ev)
            conn.execute("UPDATE outbox_event SET status = 'DONE' WHERE event_id = %s", (ev["event_id"],))
        except Exception as exc:
            logger.exception("failed to process outbox event %s (%s): %s", ev["event_id"], ev["event_type"], exc)
            retry = int(ev["retry_cnt"]) + 1
            if retry >= 5:
                conn.execute("UPDATE outbox_event SET status = 'DEAD', retry_cnt = %s, last_error = %s WHERE event_id = %s", (retry, str(exc)[:1000], ev["event_id"]))
            else:
                backoff = min(600, 10 * (2 ** retry))
                conn.execute(
                    "UPDATE outbox_event SET retry_cnt = %s, next_retry_at = %s, last_error = %s WHERE event_id = %s",
                    (retry, utcnow() + timedelta(seconds=backoff), str(exc)[:1000], ev["event_id"]),
                )
    conn.commit()
    return len(rows)


def process_exports(conn) -> int:
    row = conn.execute(
        "SELECT ex_id FROM export_record WHERE status = 'PENDING' ORDER BY ex_id LIMIT 1 FOR UPDATE SKIP LOCKED"
    ).fetchone()
    if not row:
        return 0
    ex_id = int(row["ex_id"])
    conn.commit()
    logger.info("running export job ex_id=%s", ex_id)
    run_export_job(conn, ex_id)
    return 1


def cleanup_old(conn) -> None:
    conn.execute("DELETE FROM client_op_log WHERE created_at < now() - interval '7 days'")
    conn.execute("DELETE FROM user_session WHERE expires_at < now() - interval '1 day'")
    conn.execute("DELETE FROM password_reset_token WHERE expires_at < now() - interval '1 day'")
    conn.commit()


def main() -> None:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("worker started (poll=%.1fs)", settings.worker_poll_seconds)
    last_cleanup = 0.0
    while _running:
        try:
            with psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=False) as conn:
                worked = 0
                worked += process_outbox_batch(conn)
                worked += process_exports(conn)
                now_ts = time.monotonic()
                if now_ts - last_cleanup > 3600:
                    cleanup_old(conn)
                    last_cleanup = now_ts
                if worked == 0:
                    time.sleep(settings.worker_poll_seconds)
        except Exception as exc:
            logger.exception("worker loop error: %s", exc)
            time.sleep(max(2.0, settings.worker_poll_seconds))
    logger.info("worker stopped.")


if __name__ == "__main__":
    main()

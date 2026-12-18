"""轻量级内置开发邮件沙箱（SMTP :1025 + Web 收件箱与 JSON API :8025）。

零外部依赖（仅用 Python 标准库），用于在开发/答辩环境下真实捕获 worker 发出的 SMTP 邮件，
无需依赖 Docker Hub 第三方镜像；生产环境直接将 SMTP_HOST 指向真实邮件服务器即可。
"""
from __future__ import annotations

import email
from email import policy
import html
import json
import socket
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MESSAGES: list[dict] = []
LOCK = threading.Lock()
MAX_MESSAGES = 200


def _decode_raw(raw_bytes: bytes, mail_from: str, rcpt_to: list[str]) -> dict:
    msg = email.message_from_bytes(raw_bytes, policy=policy.default)
    subject = str(msg.get("Subject", "(无主题)"))
    sender = str(msg.get("From", mail_from))
    to_hdr = str(msg.get("To", ", ".join(rcpt_to)))
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                body = part.get_content()
                break
    else:
        try:
            body = msg.get_content()
        except Exception:
            body = raw_bytes.decode("utf-8", errors="replace")
    return {
        "id": f"m{int(datetime.now(timezone.utc).timestamp() * 1000)}_{len(MESSAGES)+1}",
        "from": sender,
        "to": rcpt_to or [to_hdr],
        "subject": subject,
        "body": str(body),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def _handle_smtp(conn: socket.socket) -> None:
    try:
        conn.settimeout(30)
        f = conn.makefile("rwb", buffering=0)
        f.write(b"220 legal-annotator-mail-sandbox ESMTP ready\r\n")
        mail_from = ""
        rcpt_to: list[str] = []
        in_data = False
        data_lines: list[bytes] = []
        while True:
            line = f.readline(65536)
            if not line:
                break
            if in_data:
                if line in (b".\r\n", b".\n"):
                    raw = b"".join(l[1:] if l.startswith(b"..") else l for l in data_lines)
                    item = _decode_raw(raw, mail_from, rcpt_to)
                    with LOCK:
                        MESSAGES.insert(0, item)
                        del MESSAGES[MAX_MESSAGES:]
                    print(f"[mail-sandbox] captured: to={item['to']} subject={item['subject']}", flush=True)
                    in_data = False
                    data_lines = []
                    mail_from = ""
                    rcpt_to = []
                    f.write(b"250 2.0.0 OK queued\r\n")
                else:
                    data_lines.append(line)
                continue
            cmd_line = line.decode("utf-8", errors="replace").strip()
            up = cmd_line.upper()
            if up.startswith("EHLO"):
                f.write(b"250-legal-annotator-mail-sandbox\r\n250 8BITMIME\r\n")
            elif up.startswith("HELO"):
                f.write(b"250 OK\r\n")
            elif up.startswith("MAIL FROM:"):
                mail_from = cmd_line[10:].strip(" <>")
                rcpt_to = []
                f.write(b"250 OK\r\n")
            elif up.startswith("RCPT TO:"):
                rcpt_to.append(cmd_line[8:].strip(" <>"))
                f.write(b"250 OK\r\n")
            elif up == "DATA":
                in_data = True
                data_lines = []
                f.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
            elif up == "RSET":
                mail_from = ""
                rcpt_to = []
                f.write(b"250 OK\r\n")
            elif up == "NOOP":
                f.write(b"250 OK\r\n")
            elif up == "QUIT":
                f.write(b"221 Bye\r\n")
                break
            else:
                f.write(b"250 OK\r\n")
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _run_smtp(port: int = 1025) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(32)
    print(f"[mail-sandbox] SMTP listening on 0.0.0.0:{port}", flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=_handle_smtp, args=(c,), daemon=True).start()


class _HttpHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def do_GET(self):
        if self.path.startswith("/api/v1/messages"):
            with LOCK:
                payload = {"total": len(MESSAGES), "messages": list(MESSAGES)}
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        with LOCK:
            items = list(MESSAGES)
        rows = "".join(
            f"<div style='border:1px solid #e5e7eb;border-radius:8px;padding:12px;margin-bottom:10px;background:#fff;'>"
            f"<div style='display:flex;justify-content:space-between;'><b>{html.escape(m['subject'])}</b>"
            f"<span style='color:#6b7280;font-size:12px;'>{html.escape(m['created_at'][:19])}Z</span></div>"
            f"<div style='color:#4b5563;font-size:12px;margin:4px 0;'>To: {html.escape(', '.join(m['to']))} | From: {html.escape(m['from'])}</div>"
            f"<pre style='white-space:pre-wrap;font:13px/1.6 system-ui;margin:6px 0 0;color:#111827;'>{html.escape(m['body'])}</pre></div>"
            for m in items
        ) or "<p style='color:#6b7280;'>暂无捕获邮件。系统触发任务分配、催办、密码重置等事件时会自动显示在此处。</p>"
        page = (
            "<!doctype html><html><head><meta charset='utf-8'><meta http-equiv='refresh' content='5'>"
            "<title>开发邮件沙箱 · Mail Sandbox</title></head>"
            "<body style='font-family:system-ui,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;background:#f5f7fa;'>"
            f"<h2>法律论证标注系统 · 本地邮件沙箱（共 {len(items)} 封，每 5 秒自动刷新）</h2>"
            f"{rows}</body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def do_DELETE(self):
        if self.path.startswith("/api/v1/messages"):
            with LOCK:
                MESSAGES.clear()
            self.send_response(204)
            self.end_headers()


def main() -> None:
    threading.Thread(target=_run_smtp, args=(1025,), daemon=True).start()
    print("[mail-sandbox] Web inbox listening on 0.0.0.0:8025", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8025), _HttpHandler).serve_forever()


if __name__ == "__main__":
    main()

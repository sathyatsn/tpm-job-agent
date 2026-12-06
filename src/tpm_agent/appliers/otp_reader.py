from __future__ import annotations

import asyncio
import email
import imaplib
import re
from email.header import decode_header

from tpm_agent.config import AppSettings


OTP_CODE_RE = re.compile(r"\b([A-Za-z0-9]{8})\b")
NUMERIC_OTP_RE = re.compile(r"\b(\d{6,8})\b")


class ImapOtpReader:
    """Reads 1-time ATS email verification codes (e.g., Greenhouse 8-char security code)
    via standard IMAP so overnight runs complete 100% unattended without human intervention.

    Works with any dedicated job-application inbox (Gmail App Password, Outlook, Zoho, Fastmail, etc.)
    or a Gmail filter that forwards only Greenhouse verification emails to a dedicated inbox.
    """

    def __init__(self, settings: AppSettings) -> None:
        self.host = settings.imap_host
        self.port = settings.imap_port
        self.username = settings.imap_username or settings.smtp_username
        self.password = settings.imap_password or settings.smtp_password

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.username and self.password)

    async def wait_for_greenhouse_code(
        self,
        company: str = "",
        timeout_seconds: int = 45,
        poll_interval_seconds: float = 3.0,
    ) -> str | None:
        if not self.is_configured:
            return None

        attempts = max(1, int(timeout_seconds / poll_interval_seconds))
        for _ in range(attempts):
            code = await asyncio.to_thread(self._fetch_latest_code_sync, company)
            if code:
                return code
            await asyncio.sleep(poll_interval_seconds)
        return None

    def _fetch_latest_code_sync(self, company: str = "") -> str | None:
        try:
            with imaplib.IMAP4_SSL(self.host, self.port) as mail:
                mail.login(self.username, self.password)
                mail.select("INBOX")
                status, data = mail.search(None, "UNSEEN")
                if status != "OK" or not data or not data[0]:
                    status, data = mail.search(None, "ALL")
                if status != "OK" or not data or not data[0]:
                    return None

                msg_ids = data[0].split()[-10:]
                for msg_id in reversed(msg_ids):
                    res, msg_data = mail.fetch(msg_id, "(RFC822)")
                    if res != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                        continue
                    raw_email = msg_data[0][1]
                    msg = email.message_from_bytes(raw_email)
                    subject = self._decode_header_str(msg.get("Subject", ""))
                    sender = self._decode_header_str(msg.get("From", ""))
                    combined_hdr = f"{sender} {subject}".lower()
                    if not any(
                        kw in combined_hdr
                        for kw in ("greenhouse", "verification code", "security code", company.lower() or "greenhouse")
                    ):
                        continue

                    body = self._extract_text_body(msg)
                    code = self.extract_code_from_text(body)
                    if code:
                        return code
        except Exception:
            return None
        return None

    @staticmethod
    def extract_code_from_text(body: str) -> str | None:
        if not body:
            return None
        # Prefer explicit 6-8 digit numeric codes common in Greenhouse verification emails
        num_match = NUMERIC_OTP_RE.search(body)
        if num_match:
            return num_match.group(1)
        # Fallback: look for 8-char alphanumeric token near "code"
        for line in body.splitlines():
            line_clean = line.strip()
            if len(line_clean) == 8 and line_clean.isalnum():
                return line_clean
        return None

    @staticmethod
    def _decode_header_str(raw: str) -> str:
        parts = decode_header(raw)
        decoded = []
        for content, enc in parts:
            if isinstance(content, bytes):
                decoded.append(content.decode(enc or "utf-8", errors="replace"))
            else:
                decoded.append(str(content))
        return " ".join(decoded)

    @staticmethod
    def _extract_text_body(msg: email.message.Message) -> str:
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                if ctype in ("text/plain", "text/html"):
                    payload = part.get_payload(decode=True)
                    if payload:
                        return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        return ""

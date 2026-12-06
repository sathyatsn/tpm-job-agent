from __future__ import annotations

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import httpx

from tpm_agent.config import AppSettings
from tpm_agent.models import RunSummary


class MorningNotifier:
    """Dispatches the morning application report to all configured channels:
    Email (SMTP or Resend), Slack webhook, Discord webhook, and Telegram bot.
    """

    def __init__(
        self,
        settings: AppSettings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._client = client

    async def send_all(
        self, summary: RunSummary, html_body: str, markdown_body: str
    ) -> dict[str, str]:
        results: dict[str, str] = {}
        subject = (
            f"TPM Morning Job Report ({'DRY RUN' if summary.dry_run else 'LIVE'}): "
            f"{summary.submitted_count} submitted, {summary.manual_review_count} need review"
        )

        # 1. Email via Resend API or SMTP
        if self.settings.resend_api_key and self.settings.email_from and self.settings.email_to:
            results["email_resend"] = await self._send_resend(subject, html_body)
        elif (
            self.settings.smtp_host
            and self.settings.smtp_username
            and self.settings.smtp_password
            and self.settings.email_to
        ):
            results["email_smtp"] = self._send_smtp(subject, html_body, markdown_body)

        # 2. Slack Webhook
        if self.settings.slack_webhook_url:
            results["slack"] = await self._send_slack(subject, markdown_body)

        # 3. Discord Webhook
        if self.settings.discord_webhook_url:
            results["discord"] = await self._send_discord(subject, markdown_body)

        # 4. Telegram Bot
        if self.settings.telegram_bot_token and self.settings.telegram_chat_id:
            results["telegram"] = await self._send_telegram(subject, markdown_body)

        return results

    def _send_smtp(self, subject: str, html_body: str, text_body: str) -> str:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.settings.email_from or self.settings.smtp_username
        msg["To"] = self.settings.email_to
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=20) as srv:
                srv.starttls()
                srv.login(self.settings.smtp_username, self.settings.smtp_password)
                srv.sendmail(msg["From"], [self.settings.email_to], msg.as_string())
            return "sent"
        except Exception as exc:
            return f"error: {exc}"

    async def _send_resend(self, subject: str, html_body: str) -> str:
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0)
        try:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {self.settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self.settings.email_from,
                    "to": [self.settings.email_to],
                    "subject": subject,
                    "html": html_body,
                },
            )
            return "sent" if resp.status_code in (200, 201) else f"error: HTTP {resp.status_code}"
        except Exception as exc:
            return f"error: {exc}"
        finally:
            if close_client:
                await client.aclose()

    async def _send_slack(self, subject: str, markdown_body: str) -> str:
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=15.0)
        try:
            payload = {"text": f"*{subject}*\n\n{markdown_body[:3500]}"}
            resp = await client.post(self.settings.slack_webhook_url, json=payload)
            return "sent" if resp.status_code == 200 else f"error: HTTP {resp.status_code}"
        except Exception as exc:
            return f"error: {exc}"
        finally:
            if close_client:
                await client.aclose()

    async def _send_discord(self, subject: str, markdown_body: str) -> str:
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=15.0)
        try:
            content = f"**{subject}**\n\n{markdown_body[:1800]}"
            resp = await client.post(self.settings.discord_webhook_url, json={"content": content})
            return "sent" if resp.status_code in (200, 204) else f"error: HTTP {resp.status_code}"
        except Exception as exc:
            return f"error: {exc}"
        finally:
            if close_client:
                await client.aclose()

    async def _send_telegram(self, subject: str, markdown_body: str) -> str:
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=15.0)
        try:
            url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
            resp = await client.post(
                url,
                json={
                    "chat_id": self.settings.telegram_chat_id,
                    "text": f"{subject}\n\n{markdown_body[:3800]}",
                    "disable_web_page_preview": True,
                },
            )
            return "sent" if resp.status_code == 200 else f"error: HTTP {resp.status_code}"
        except Exception as exc:
            return f"error: {exc}"
        finally:
            if close_client:
                await client.aclose()

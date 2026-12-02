"""
The email block, sent over SMTP (any provider: set SMTP_HOST, SMTP_FROM and
friends in .env). Without SMTP settings the block shows as unavailable.

Limits: 10 recipients per step and WORKFLOW_MAX_EMAILS_PER_DAY recipients per
workspace per day. The Message-ID is built from the run and step, so a step
repeated after a crash carries the same id and mail systems can spot it.
"""

import asyncio
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app import config
from app.workflow_engine import store
from app.workflow_engine.registry import Block, BlockError, StepContext, register
from app.workflow_engine.render import markdown_to_html, text_to_html

MAX_RECIPIENTS = 10
EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


def parse_recipients(value: Any) -> List[str]:
    items = value if isinstance(value, list) else re.split(r"[,;\n]", str(value or ""))
    out = []
    for _name, addr in getaddresses([str(i) for i in items]):
        addr = addr.strip()
        if addr and addr.lower() not in [o.lower() for o in out]:
            out.append(addr)
    return out


def _send(msg: EmailMessage) -> None:
    """Tests replace this."""
    if config.SMTP_SECURITY == "ssl":
        server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30,
                                  context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
    with server:
        if config.SMTP_SECURITY == "starttls":
            server.starttls(context=ssl.create_default_context())
        if config.SMTP_USERNAME:
            server.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
        server.send_message(msg)


class EmailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: str = Field(default="", title="To",
                    description="Addresses separated by commas, or a reference", json_schema_extra={"template": True})
    subject: str = Field(default="Workflow result", title="Subject",
                         json_schema_extra={"template": True})
    body: str = Field(default="{{trigger.text}}", title="Message",
                      json_schema_extra={"ui": "textarea", "template": True})
    format: Literal["markdown", "text"] = Field(default="markdown", title="Message is")


@register
class SendEmail(Block):
    type = "action.send_email"
    kind = "action"
    name = "Send email"
    description = "Deliver the result by email"
    icon = "mail"
    Config = EmailConfig
    side_effects = True
    default_attempts = 2
    default_timeout_s = 60
    output_schema = {"type": "object", "properties": {"sent_to": {"type": "array"}, "message_id": {"type": "string"}}}

    @classmethod
    def unavailable_reason(cls) -> Optional[str]:
        if not (config.SMTP_HOST and config.SMTP_FROM):
            return "Email isn't set up on this server (SMTP_HOST and SMTP_FROM)"
        return None

    def workspace_issues(self, cfg: Dict[str, Any], secret_names) -> List[tuple]:
        to = str(cfg.get("to") or "")
        if not to.strip():
            return [("to", "Add at least one address.")]
        if "{{" not in to:
            bad = [a for a in parse_recipients(to) if not EMAIL.match(a)]
            if bad:
                return [("to", f"Not an email address: {bad[0]}")]
            if len(parse_recipients(to)) > MAX_RECIPIENTS:
                return [("to", f"{MAX_RECIPIENTS} addresses at most.")]
        return []

    async def run(self, ctx: StepContext, cfg: EmailConfig) -> Dict[str, Any]:
        to = parse_recipients(cfg.to)
        if not to:
            raise BlockError("There's no address to send to.")
        bad = [a for a in to if not EMAIL.match(a)]
        if bad:
            raise BlockError(f"Not an email address: {bad[0]}")
        if len(to) > MAX_RECIPIENTS:
            raise BlockError(f"{len(to)} addresses; {MAX_RECIPIENTS} at most.")
        sent_today = await asyncio.to_thread(store.emails_sent_today, ctx.workspace_id)
        if sent_today + len(to) > config.WORKFLOW_MAX_EMAILS_PER_DAY:
            raise BlockError(f"This workspace reached its limit of {config.WORKFLOW_MAX_EMAILS_PER_DAY} "
                             "emails a day.")
        subject = " ".join(str(cfg.subject).split())[:300] or "Workflow result"
        body = str(cfg.body or "")
        if len(body) > 200_000:
            raise BlockError("The message is longer than 200,000 characters.")

        msg = EmailMessage()
        msg["From"] = config.SMTP_FROM
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject
        domain = config.SMTP_FROM.rsplit("@", 1)[-1].strip("> ") or "localhost"
        msg["Message-ID"] = make_msgid(idstring=f"{ctx.run_id}.{ctx.node_id}", domain=domain)
        msg["X-Workflow-Run"] = ctx.run_id
        msg.set_content(body)
        html_body = markdown_to_html(body) if cfg.format == "markdown" else text_to_html(body)
        msg.add_alternative(f"<!doctype html><html><body style=\"font-family:system-ui,sans-serif;line-height:1.5\">"
                            f"{html_body}</body></html>", subtype="html")
        try:
            await asyncio.to_thread(_send, msg)
        except smtplib.SMTPRecipientsRefused as exc:
            raise BlockError(f"The mail server refused: {', '.join(exc.recipients)}")
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPSenderRefused) as exc:
            raise BlockError(f"The mail server didn't accept the server's login or sender: {exc}")
        except (smtplib.SMTPException, OSError) as exc:
            raise BlockError(f"Couldn't send the email: {exc}", retryable=True)
        ctx.meta["recipients"] = len(to)
        return {"sent_to": to, "message_id": msg["Message-ID"], "subject": subject}

import os
import smtplib
import sys
from email.message import EmailMessage

from .config import Email
from .render import Dispatch

REQUIRED_ENV = ("EMAIL_TO", "SMTP_USER", "SMTP_PASSWORD")


def connect(settings: Email) -> smtplib.SMTP_SSL:
    smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=60)
    try:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected):
        smtp.close()
        sys.exit(
            "Email login failed: check SMTP_USER and SMTP_PASSWORD. "
            "Gmail needs a 16-letter app password, not your account password."
        )
    return smtp


def deliver(dispatch: Dispatch, settings: Email) -> None:
    message = EmailMessage()
    message["Subject"] = dispatch.subject
    message["From"] = f"zero2scudo <{os.environ['SMTP_USER']}>"
    message["To"] = os.environ["EMAIL_TO"]
    message.set_content(dispatch.text)
    message.add_alternative(dispatch.html, subtype="html")

    with connect(settings) as smtp:
        smtp.send_message(message)

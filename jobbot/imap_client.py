import email
import imaplib
import logging
import re
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.message import Message
from html import unescape

from .retry import with_backoff

logger = logging.getLogger(__name__)
SUBJECT_PREFIX = "[CDTM Jobs]"


@dataclass(frozen=True)
class IncomingEmail:
    message_id: str
    subject: str
    sender: str
    date: str
    body: str
    urls: tuple[str, ...] = ()
    pdf_attachments: tuple[tuple[str, bytes], ...] = ()


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _decode_part(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def _html_to_text(value: str) -> str:
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", value)
    value = re.sub(r"(?s)<[^>]+>", "", value)
    value = unescape(value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def extract_body(message: Message) -> str:
    plain: list[str] = []
    html: list[str] = []
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        disposition = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disposition:
            continue
        content_type = part.get_content_type()
        if content_type == "text/plain":
            plain.append(_decode_part(part))
        elif content_type == "text/html":
            html.append(_decode_part(part))
    if plain:
        return "\n".join(plain).strip()
    return _html_to_text("\n".join(html))


def extract_urls(message: Message) -> tuple[str, ...]:
    candidates: list[str] = []
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        if part.get_content_type() not in {"text/plain", "text/html"}:
            continue
        text = _decode_part(part)
        candidates.extend(re.findall(r'https?://[^\s<>"\']+', text, flags=re.I))
        if part.get_content_type() == "text/html":
            candidates.extend(re.findall(r'(?i)href=["\'](https?://[^"\']+)', text))
    cleaned = (unescape(url).rstrip(".,);]}>\"") for url in candidates)
    return tuple(dict.fromkeys(url for url in cleaned if url))


def extract_pdf_attachments(message: Message) -> tuple[tuple[str, bytes], ...]:
    attachments: list[tuple[str, bytes]] = []
    for index, part in enumerate(message.walk()):
        filename = _decode_header(part.get_filename())
        is_pdf = part.get_content_type() == "application/pdf" or filename.lower().endswith(".pdf")
        if not is_pdf:
            continue
        payload = part.get_payload(decode=True)
        if payload:
            attachments.append((filename or f"adjunto-{index}.pdf", payload))
    return tuple(attachments)


class IMAPClient:
    def __init__(self, host: str, port: int, user: str, password: str):
        self.host, self.port, self.user, self.password = host, port, user, password

    def fetch_job_emails(self) -> list[IncomingEmail]:
        def operation() -> list[IncomingEmail]:
            client: imaplib.IMAP4_SSL | None = None
            try:
                client = imaplib.IMAP4_SSL(self.host, self.port, timeout=30)
                client.login(self.user, self.password)
                status, _ = client.select("INBOX", readonly=True)
                if status != "OK":
                    raise RuntimeError("No se pudo abrir INBOX en modo lectura")
                status, data = client.search(None, "HEADER", "SUBJECT", f'"{SUBJECT_PREFIX}"')
                if status != "OK":
                    raise RuntimeError("La búsqueda IMAP falló")
                results: list[IncomingEmail] = []
                for uid in data[0].split():
                    status, fetched = client.fetch(uid, "(BODY.PEEK[])")
                    if status != "OK" or not fetched or not isinstance(fetched[0], tuple):
                        logger.error("No se pudo descargar el correo IMAP %r", uid)
                        continue
                    msg = email.message_from_bytes(fetched[0][1])
                    subject = _decode_header(msg.get("Subject"))
                    if not subject.startswith(SUBJECT_PREFIX):
                        continue
                    message_id = (msg.get("Message-ID") or "").strip()
                    if not message_id:
                        logger.error("Se omite un correo sin Message-ID: %s", subject)
                        continue
                    results.append(IncomingEmail(
                        message_id=message_id,
                        subject=subject,
                        sender=_decode_header(msg.get("From")),
                        date=_decode_header(msg.get("Date")),
                        body=extract_body(msg),
                        urls=extract_urls(msg),
                        pdf_attachments=extract_pdf_attachments(msg),
                    ))
                return results
            finally:
                if client is not None:
                    try:
                        client.logout()
                    except Exception:
                        logger.warning("No se pudo cerrar limpiamente la conexión IMAP")

        return with_backoff("conexión/lectura IMAP", operation)

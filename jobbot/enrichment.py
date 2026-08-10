import ipaddress
import logging
import re
import socket
from io import BytesIO
from urllib.parse import urljoin, urlparse

import httpx
from pypdf import PdfReader

from .imap_client import IncomingEmail, _html_to_text

logger = logging.getLogger(__name__)
MAX_LINKS = 15
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_CHARS = 50_000
MAX_ENRICHED_CHARS = 150_000


def _validate_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL no HTTP(S)")
    if parsed.username or parsed.password:
        raise ValueError("URL con credenciales no permitida")
    for item in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)):
        address = ipaddress.ip_address(item[4][0])
        if not address.is_global:
            raise ValueError("URL que resuelve a una red no pública")


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages).strip()


def _download_text(url: str) -> tuple[str, str]:
    current = url
    with httpx.Client(timeout=20.0, follow_redirects=False, headers={"User-Agent": "CDTM-JobBot/1.0"}) as client:
        for _ in range(6):
            _validate_public_url(current)
            with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError("Redirección sin destino")
                    current = urljoin(current, location)
                    continue
                response.raise_for_status()
                content_length = int(response.headers.get("content-length", "0") or 0)
                if content_length > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Documento demasiado grande")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise ValueError("Documento demasiado grande")
                    chunks.append(chunk)
                data = b"".join(chunks)
                content_type = response.headers.get("content-type", "").lower()
                if "pdf" in content_type or urlparse(current).path.lower().endswith(".pdf"):
                    return current, _pdf_text(data)
                charset = response.encoding or "utf-8"
                decoded = data.decode(charset, errors="replace")
                if "html" in content_type or "<html" in decoded[:1000].lower():
                    decoded = _html_to_text(decoded)
                else:
                    decoded = re.sub(r"\n{3,}", "\n\n", decoded).strip()
                return current, decoded
        raise ValueError("Demasiadas redirecciones")


def build_external_context(message: IncomingEmail) -> str:
    sections: list[str] = []
    total = 0
    for filename, data in message.pdf_attachments:
        if total >= MAX_ENRICHED_CHARS:
            break
        try:
            if len(data) > MAX_DOWNLOAD_BYTES:
                raise ValueError("PDF demasiado grande")
            content = _pdf_text(data)[:min(MAX_DOCUMENT_CHARS, MAX_ENRICHED_CHARS - total)]
            if content:
                section = f"PDF ADJUNTO: {filename}\n{content}"
                sections.append(section)
                total += len(section)
                logger.info("PDF extraído: %s (%d caracteres)", filename, len(content))
        except Exception as exc:
            logger.warning("No se pudo leer el PDF %s: %s", filename, exc)
    for url in message.urls[:MAX_LINKS]:
        if total >= MAX_ENRICHED_CHARS:
            break
        try:
            final_url, content = _download_text(url)
            content = content[:min(MAX_DOCUMENT_CHARS, MAX_ENRICHED_CHARS - total)]
            if content:
                section = f"ENLACE: {final_url}\n{content}"
                sections.append(section)
                total += len(section)
                logger.info("Enlace consultado: %s (%d caracteres)", final_url, len(content))
        except Exception as exc:
            logger.warning("No se pudo consultar %s: %s", url, exc)
    if len(message.urls) > MAX_LINKS:
        logger.info("Se limitaron los enlaces consultados a %d de %d", MAX_LINKS, len(message.urls))
    return "\n\n---\n\n".join(sections)

import html
import smtplib
from email.message import EmailMessage

from .ai_classifier import Offer
from .retry import with_backoff


class EmailSender:
    def __init__(self, host: str, port: int, user: str, password: str, use_tls: bool, sender: str, recipient: str):
        self.host, self.port = host, port
        self.user, self.password, self.use_tls = user, password, use_tls
        self.sender, self.recipient = sender, recipient

    def _send(self, message: EmailMessage) -> None:
        def operation() -> None:
            with smtplib.SMTP(self.host, self.port, timeout=30) as smtp:
                smtp.ehlo()
                if self.use_tls:
                    smtp.starttls()
                    smtp.ehlo()
                if self.user:
                    smtp.login(self.user, self.password)
                smtp.send_message(message)
        with_backoff("envío SMTP", operation)

    def send_offer(self, offer: Offer, source_subject: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = self.recipient
        message["Subject"] = f"[JobBot] {offer.title}"
        message.set_content(
            f"DATOS CLAVE\n\nEmpresa: {offer.company}\nUbicación: {offer.location}\n"
            f"Modalidad: {offer.work_mode}\nRemuneración ({offer.compensation_type}): {offer.compensation}\n\n"
            f"OFERTA ORIGINAL\n\n{offer.original_text}\n\n"
            f"EXPLICACIÓN DEL PUESTO\n\n{offer.explanation}\n\n"
            f"POR QUÉ TE PUEDE INTERESAR\n\n{offer.reason}\n\n"
            f"FUENTES CONSULTADAS\n\n{chr(10).join(offer.sources) or 'Solo el correo original'}\n\nFuente: {source_subject}"
        )
        esc = lambda value: html.escape(value).replace("\n", "<br>")
        source_items = "".join(
            f'<li><a href="{html.escape(source, quote=True)}">{esc(source)}</a></li>'
            if source.startswith(("http://", "https://")) else f"<li>{esc(source)}</li>"
            for source in offer.sources
        ) or "<li>Solo el correo original</li>"
        message.add_alternative(f"""<!doctype html><html><body style="font-family:Arial,sans-serif;line-height:1.5;color:#202124;max-width:720px;margin:auto">
<h1 style="font-size:22px">{esc(offer.title)}</h1>
<table style="border-collapse:collapse;width:100%;background:#f8f9fa"><tr><td style="padding:8px"><b>Empresa</b></td><td style="padding:8px">{esc(offer.company)}</td></tr>
<tr><td style="padding:8px"><b>Ubicación</b></td><td style="padding:8px">{esc(offer.location)}</td></tr>
<tr><td style="padding:8px"><b>Modalidad</b></td><td style="padding:8px">{esc(offer.work_mode)}</td></tr>
<tr><td style="padding:8px"><b>Remuneración ({esc(offer.compensation_type)})</b></td><td style="padding:8px">{esc(offer.compensation)}</td></tr></table>
<h2 style="font-size:17px;color:#174ea6">Oferta original</h2><div>{esc(offer.original_text)}</div>
<h2 style="font-size:17px;color:#174ea6">Explicación del puesto</h2><div>{esc(offer.explanation)}</div>
<h2 style="font-size:17px;color:#174ea6">Por qué te puede interesar</h2><div>{esc(offer.reason)}</div>
<h2 style="font-size:17px;color:#174ea6">Fuentes consultadas</h2><ul>{source_items}</ul>
<hr><small>Fuente: {esc(source_subject)}</small></body></html>""", subtype="html")
        self._send(message)

    def send_failure_alert(self, failures: int, error: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = self.recipient
        message["Subject"] = "[JobBot] Alerta: ejecuciones fallidas"
        message.set_content(
            f"JobBot lleva {failures} ejecuciones consecutivas fallando.\n\nÚltimo error:\n{error}"
        )
        self._send(message)

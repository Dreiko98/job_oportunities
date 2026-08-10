from email import message_from_string

from jobbot.ai_classifier import AIClassifier
from jobbot.db import StateDB
from jobbot.imap_client import extract_body, extract_urls


def test_html_fallback_is_clean_text():
    msg = message_from_string("Content-Type: text/html; charset=utf-8\n\n<p>Hello <b>world</b></p>")
    assert extract_body(msg) == "Hello world"


def test_classifier_parses_valid_array():
    raw = '[{"titulo_puesto":"Data Analyst","relevante":true,"confianza":"alta","texto_oferta_original":"Texto","explicacion_puesto":"Exp","razon_interes":"Razón","empresa":"Acme","ubicacion":"Madrid","modalidad":"híbrido","remuneracion":"40–50k EUR/año","remuneracion_tipo":"estimada","fuentes_consultadas":["https://example.com/job"]}]'
    offers = AIClassifier._parse(raw)
    assert offers[0].title == "Data Analyst"
    assert offers[0].relevant is True
    assert offers[0].company == "Acme"


def test_extracts_html_links_even_with_plain_part():
    msg = message_from_string('Content-Type: text/html; charset=utf-8\n\n<a href="https://example.com/job">Apply</a>')
    assert extract_urls(msg) == ("https://example.com/job",)


def test_database_deduplication(tmp_path):
    db = StateDB(str(tmp_path / "state.db"))
    assert not db.is_processed("<one@example.com>")
    db.mark_processed("<one@example.com>", 1)
    assert db.is_processed("<one@example.com>")
    notification = db.notification_id("<one@example.com>", 0, "Role")
    assert not db.notification_sent(notification)
    db.mark_notification_sent(notification, "<one@example.com>", "Role")
    assert db.notification_sent(notification)
    db.close()

import argparse
import logging
import sys
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler

from .ai_classifier import AIClassifier
from .config import Config
from .db import StateDB
from .emailer import EmailSender
from .imap_client import IMAPClient

CONFIDENCE_RANK = {"baja": 1, "media": 2, "alta": 3}
logger = logging.getLogger(__name__)


def build_services(config: Config):
    profile = Path(config.profile_path).read_text(encoding="utf-8").strip()
    if not profile:
        raise ValueError(f"El perfil {config.profile_path} está vacío")
    return (
        IMAPClient(config.imap_host, config.imap_port, config.imap_user, config.imap_password),
        AIClassifier(config.openai_api_key, config.openai_model, profile),
        EmailSender(config.smtp_host, config.smtp_port, config.smtp_user, config.smtp_password,
                    config.smtp_use_tls, config.email_from, config.email_to),
    )


def run_cycle(config: Config, db: StateDB) -> None:
    imap, classifier, sender = build_services(config)
    messages = imap.fetch_job_emails()
    pending = [message for message in messages if not db.is_processed(message.message_id)]
    logger.info("Encontrados %d correos coincidentes; %d pendientes", len(messages), len(pending))
    message_errors = 0
    for message in pending:
        try:
            offers = classifier.classify(message)
            relevant = [o for o in offers if o.relevant and CONFIDENCE_RANK[o.confidence] >= CONFIDENCE_RANK[config.min_confidence]]
            logger.info("%s: %d ofertas, %d relevantes (umbral %s)", message.message_id, len(offers), len(relevant), config.min_confidence)
            for index, offer in enumerate(offers):
                if offer not in relevant:
                    continue
                notification_id = db.notification_id(message.message_id, index, offer.title)
                if db.notification_sent(notification_id):
                    logger.info("Notificación ya enviada; se omite: %s", offer.title)
                    continue
                sender.send_offer(offer, message.subject)
                db.mark_notification_sent(notification_id, message.message_id, offer.title)
                logger.info("Notificación enviada: %s (confianza %s)", offer.title, offer.confidence)
            db.mark_processed(message.message_id, len(relevant))
        except Exception:
            message_errors += 1
            logger.exception("Error procesando %s; se reintentará en el próximo ciclo", message.message_id)
    if pending and message_errors == len(pending):
        raise RuntimeError(f"Fallaron todos los correos pendientes ({message_errors})")
    db.record_success()
    logger.info("Ciclo terminado: %d correos con error", message_errors)


def guarded_cycle(config: Config, db: StateDB) -> bool:
    try:
        run_cycle(config, db)
        return True
    except Exception as exc:
        logger.exception("Fallo completo del ciclo")
        failures, alert_sent = db.record_failure(str(exc))
        if failures >= 3 and not alert_sent:
            try:
                sender = EmailSender(
                    config.smtp_host, config.smtp_port, config.smtp_user,
                    config.smtp_password, config.smtp_use_tls,
                    config.email_from, config.email_to,
                )
                sender.send_failure_alert(failures, str(exc))
                db.mark_alert_sent()
                logger.info("Alerta de fallo enviada tras %d ejecuciones", failures)
            except Exception:
                logger.exception("No se pudo enviar la alerta de fallo")
        return False


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Clasifica ofertas de CDTM recibidas por email")
    parser.add_argument("--run-once", action="store_true", help="Ejecuta un ciclo y termina")
    args = parser.parse_args()
    try:
        config = Config.from_env()
        db = StateDB(config.state_db_path)
    except Exception:
        logger.exception("Configuración o base de datos inválida")
        return 2
    try:
        if args.run_once:
            return 0 if guarded_cycle(config, db) else 1
        scheduler = BlockingScheduler(timezone=config.timezone)
        scheduler.add_job(guarded_cycle, "cron", hour=config.run_hour, minute=0,
                          args=[config, db], id="daily-job-check", max_instances=1,
                          coalesce=True, misfire_grace_time=3600)
        logger.info("Scheduler activo: ejecución diaria a las %02d:00 (%s)", config.run_hour, config.timezone)
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("JobBot detenido")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())

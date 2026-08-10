import json
import logging
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from .imap_client import IncomingEmail
from .enrichment import build_external_context
from .retry import with_backoff

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Offer:
    title: str
    relevant: bool
    confidence: str
    original_text: str
    explanation: str
    reason: str
    company: str
    location: str
    work_mode: str
    compensation: str
    compensation_type: str
    sources: tuple[str, ...]


class AIClassifier:
    def __init__(self, api_key: str, model: str, profile: str):
        # JobBot owns retry/backoff behavior. Disabling SDK retries prevents a
        # transient API error from silently adding minute-long waits per try.
        self.client = OpenAI(api_key=api_key, max_retries=0, timeout=60.0)
        self.model = model
        self.profile = profile

    @staticmethod
    def _parse(raw: str) -> list[Offer]:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.removeprefix("```json").removeprefix("```")
            cleaned = cleaned.removesuffix("```").strip()
        data: Any = json.loads(cleaned)
        if not isinstance(data, list):
            raise ValueError("La respuesta JSON no es una lista")
        offers: list[Offer] = []
        required = {"titulo_puesto", "relevante", "confianza", "texto_oferta_original", "explicacion_puesto", "razon_interes", "empresa", "ubicacion", "modalidad", "remuneracion", "remuneracion_tipo", "fuentes_consultadas"}
        for item in data:
            if not isinstance(item, dict) or not required.issubset(item):
                raise ValueError("Una oferta no contiene todos los campos requeridos")
            if type(item["relevante"]) is not bool:
                raise ValueError("relevante no es booleano")
            confidence = str(item["confianza"]).lower()
            if confidence not in {"alta", "media", "baja"}:
                raise ValueError("confianza no es alta, media o baja")
            compensation_type = str(item["remuneracion_tipo"]).lower()
            if compensation_type not in {"publicada", "estimada", "no_disponible"}:
                raise ValueError("remuneracion_tipo no es válida")
            if not isinstance(item["fuentes_consultadas"], list):
                raise ValueError("fuentes_consultadas no es una lista")
            offers.append(Offer(
                title=str(item["titulo_puesto"]).strip() or "Oferta sin título",
                relevant=item["relevante"],
                confidence=confidence,
                original_text=str(item["texto_oferta_original"]).strip(),
                explanation=str(item["explicacion_puesto"]).strip(),
                reason=str(item["razon_interes"]).strip(),
                company=str(item["empresa"]).strip() or "No identificada",
                location=str(item["ubicacion"]).strip() or "No indicada",
                work_mode=str(item["modalidad"]).strip() or "No indicada",
                compensation=str(item["remuneracion"]).strip() or "No disponible",
                compensation_type=compensation_type,
                sources=tuple(str(source).strip() for source in item["fuentes_consultadas"] if str(source).strip()),
            ))
        return offers

    def _call(self, prompt: str) -> str:
        def operation() -> str:
            response = self.client.responses.create(
                model=self.model,
                max_output_tokens=6000,
                input=prompt,
            )
            if not response.output_text:
                raise ValueError("OpenAI devolvió una respuesta sin texto")
            return response.output_text
        return with_backoff("API de OpenAI", operation)

    def classify(self, message: IncomingEmail) -> list[Offer]:
        external_context = build_external_context(message)
        schema = """[
  {
    "titulo_puesto": "string",
    "relevante": true,
    "confianza": "alta/media/baja",
    "texto_oferta_original": "fragmento exacto del correo de esta oferta",
    "explicacion_puesto": "explicación útil y concreta de responsabilidades, requisitos y contexto",
    "razon_interes": "por qué encaja o no con el perfil, con ventajas, carencias y posibles obstáculos",
    "empresa": "empresa contratante, no el portal; No identificada si no puede determinarse",
    "ubicacion": "ciudad, región y país; No indicada si no consta",
    "modalidad": "presencial/remoto/híbrido y condiciones conocidas",
    "remuneracion": "importe y periodo publicados o rango estimado con moneda y supuestos",
    "remuneracion_tipo": "publicada/estimada/no_disponible",
    "fuentes_consultadas": ["URL o nombre del PDF utilizado"]
  }
]"""
        prompt = f"""Analiza este boletín de empleo usando el perfil profesional indicado.
Identifica TODAS las ofertas individuales y evalúa cada una por separado. Usa conjuntamente el correo,
los PDFs y las páginas enlazadas. Prioriza datos explícitos y no confundas el portal o newsletter con
la empresa contratante. Si el sueldo no aparece, estima un rango razonable usando puesto, seniority,
ubicación, sector y moneda local; marca siempre remuneracion_tipo como estimada y explica brevemente
los supuestos dentro de remuneracion. Si ni siquiera puede estimarse responsablemente usa no_disponible.
No presentes estimaciones como hechos. Incluye únicamente fuentes realmente aportadas más abajo.
Responde SOLAMENTE con un array JSON válido, sin texto adicional ni backticks, con este formato:
{schema}

PERFIL PROFESIONAL:
{self.profile}

CORREO:
Asunto: {message.subject}
De: {message.sender}
Fecha: {message.date}

{message.body}

DOCUMENTOS Y ENLACES CONSULTADOS:
{external_context or "No había documentos o enlaces aprovechables."}
"""
        raw = self._call(prompt)
        try:
            return self._parse(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("JSON inválido; se solicita una única corrección: %s", exc)
            correction = f"""Corrige la siguiente respuesta para que sea exclusivamente un array JSON válido con este esquema:
{schema}
No añadas explicaciones ni backticks y conserva toda la información posible.

RESPUESTA A CORREGIR:
{raw}
"""
            return self._parse(self._call(correction))

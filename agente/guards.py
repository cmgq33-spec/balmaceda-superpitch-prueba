"""Revisión de la salida del modelo ANTES de enviarla. Si algo falla, no se envía y se deriva a una persona."""
import re
from datetime import date

from .rules import FICHA_URL, ficha_allowed

URL_RE = re.compile(r"https?://\S+", re.I)
MAX_WORDS = 120

FORBIDDEN = [
    (re.compile(r"\bhay cupos?\b|\bcupos? (disponibles?|asegurados?|reservados?)\b|\btienes? cupo\b", re.I), "promete_cupo"),
    (re.compile(r"\btne\b|\bbecas?\b|\bpaes\b|\bjunaeb\b", re.I), "beneficio_no_autorizado"),
    (re.compile(r"qued[oó] agendad|queda agendad|\bagendamos\b|te agend|reservamos (tu|su) hora", re.I), "agenda_inventada"),
    (re.compile(r"\b(tu|su|el) rut\b|\bc[oó]digo de verificaci[oó]n\b|\bclave\b|\bcontrase[ñn]a\b", re.I), "pide_dato_sensible"),
]


def check(text: str, edad, cumple17, today: date):
    """Devuelve (ok, motivo)."""
    if not text or not text.strip():
        return False, "texto_vacio"
    if len(text.split()) > MAX_WORDS:
        return False, "demasiado_largo"
    for rx, why in FORBIDDEN:
        if rx.search(text):
            return False, why
    for url in URL_RE.findall(text):
        clean = url.rstrip(".,);")
        if clean != FICHA_URL:
            return False, "enlace_no_autorizado"
        if not ficha_allowed(edad, cumple17, today):
            return False, "ficha_no_corresponde"
    return True, ""

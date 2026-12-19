"""Motor de IA: llama a la API de Anthropic y devuelve una decisión estructurada."""
import json
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional, Tuple

from .prompt import build_system

# USD por millón de tokens. Fuente: documentación de precios de Anthropic, consultada el 19-dic-2026.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),   # solo para prompts de hasta 100.000 tokens
}


def cost_usd(model: str, tin: int, tout: int) -> float:
    pin, pout = PRICES.get(model, (2.00, 10.00))
    return tin * pin / 1e6 + tout * pout / 1e6


@dataclass
class Decision:
    action: str = "handoff"
    text: str = ""
    edad: Optional[int] = None
    cumple17_en_2027: Optional[bool] = None
    ultimo_curso_aprobado: Optional[str] = None
    jornada: Optional[str] = None
    etapa: str = "nuevo"
    motivo_derivacion: Optional[str] = None
    tokens_in: int = 0
    tokens_out: int = 0
    parse_error: bool = False


def parse_decision(raw: str) -> Decision:
    try:
        a, b = raw.index("{"), raw.rindex("}")
        d = json.loads(raw[a:b + 1])
    except (ValueError, json.JSONDecodeError):
        return Decision(action="handoff", motivo_derivacion="respuesta_no_interpretable", parse_error=True)
    action = d.get("action") if d.get("action") in ("reply", "handoff") else "handoff"
    edad = d.get("edad")
    edad = edad if isinstance(edad, int) and 0 < edad < 120 else None
    return Decision(action=action, text=(d.get("text") or "").strip(), edad=edad,
                    cumple17_en_2027=d.get("cumple17_en_2027") if isinstance(d.get("cumple17_en_2027"), bool) else None,
                    ultimo_curso_aprobado=d.get("ultimo_curso_aprobado"), jornada=d.get("jornada"),
                    etapa=d.get("etapa") or "calificando", motivo_derivacion=d.get("motivo_derivacion"))


def to_api_messages(history: List[Tuple[str, str]]) -> list:
    """Alterna roles y fusiona mensajes consecutivos del mismo rol; el primero debe ser del usuario."""
    out = []
    for role, text in history:
        role = "user" if role == "user" else "assistant"
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


class ClaudeBrain:
    def __init__(self, client, model: str = "claude-sonnet-5-5", max_tokens: int = 400):
        self.client, self.model, self.max_tokens = client, model, max_tokens

    async def decide(self, history: List[Tuple[str, str]], today: date) -> Decision:
        resp = await self.client.messages.create(
            model=self.model, max_tokens=self.max_tokens,
            system=build_system(today), messages=to_api_messages(history))
        d = parse_decision(resp.content[0].text)
        d.tokens_in, d.tokens_out = resp.usage.input_tokens, resp.usage.output_tokens
        return d

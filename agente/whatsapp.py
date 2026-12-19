"""Firma del webhook, lectura de eventos y envío. El envío real no se usa hasta que Dirección lo autorice."""
import hashlib
import hmac
from typing import List

import httpx


def verify_signature(app_secret: str, raw_body: bytes, header: str) -> bool:
    """Valida X-Hub-Signature-256 ('sha256=<hex>') con HMAC-SHA256 del cuerpo crudo."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def parse_events(payload: dict) -> List[dict]:
    """Extrae mensajes entrantes y 'ecos' (mensajes escritos por el equipo desde la app).
    OJO: el nombre del campo de ecos ('smb_message_echoes') y su estructura son los que se espera
    para coexistencia; hay que confirmarlos con un evento real en el entorno de pruebas."""
    events = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            field, value = change.get("field"), change.get("value", {})
            if field == "messages":
                for m in value.get("messages", []):
                    text = (m.get("text") or {}).get("body") if m.get("type") == "text" else None
                    events.append({"kind": "inbound", "id": m.get("id"), "from": m.get("from"),
                                   "type": m.get("type"), "text": text, "ts": m.get("timestamp")})
            elif field == "smb_message_echoes":
                for m in value.get("message_echoes", []):
                    text = (m.get("text") or {}).get("body") if m.get("type") == "text" else None
                    events.append({"kind": "echo", "id": m.get("id"), "to": m.get("to"),
                                   "type": m.get("type"), "text": text, "ts": m.get("timestamp")})
    return events


class DryRunSender:
    """No envía nada. Se usa en modo borrador y en pruebas."""
    def __init__(self):
        self.sent = []

    async def send_text(self, to: str, text: str):
        self.sent.append((to, text))
        return f"dryrun-{len(self.sent)}"


class CloudSender:
    """Envío por WhatsApp Cloud API. Formato según la documentación de Meta; verificar versión y campos al conectar."""
    def __init__(self, token: str, phone_number_id: str, version: str = "v25.0"):
        self.url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        self.token = token

    async def send_text(self, to: str, text: str):
        body = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(self.url, json=body, headers={"Authorization": f"Bearer {self.token}"})
            r.raise_for_status()
            return r.json()["messages"][0]["id"]

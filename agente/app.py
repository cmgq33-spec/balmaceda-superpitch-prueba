"""Servidor web: webhook firmado y panel mínimo de supervisión."""
import hmac
import json
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .config import Settings
from .engine import Engine
from .store import Store
from .whatsapp import CloudSender, DryRunSender, parse_events, verify_signature


PANEL = """<!doctype html><meta charset=utf-8><title>Panel agente</title>
<body style="font-family:sans-serif;max-width:720px;margin:2em auto">
<h3>Panel del agente (borradores y estado)</h3>
<input id=t type=password placeholder="Token de administrador" style="width:60%">
<button onclick="go()">Ver</button> <pre id=o></pre>
<script>async function go(){const h={Authorization:'Bearer '+t.value};
const a=await fetch('/admin/status',{headers:h});const d=await fetch('/admin/drafts',{headers:h});
o.textContent=a.status==200?JSON.stringify(await a.json(),null,1)+'\\n\\n'+JSON.stringify(await d.json(),null,1):'No autorizado'}</script>"""


def create_app(settings: Settings, brain=None, sender=None) -> FastAPI:
    store = Store(settings.db_path)
    if sender is None:
        sender = CloudSender(settings.wa_token, settings.phone_number_id, settings.graph_version) \
            if settings.mode == "auto" else DryRunSender()
    if brain is None and not settings.anthropic_api_key:
        from .stubbrain import StubBrain
        brain = StubBrain()          # sin clave de Claude: solo prueba técnica, sin gasto
    if brain is None:
        from anthropic import AsyncAnthropic
        from .brain import ClaudeBrain
        brain = ClaudeBrain(AsyncAnthropic(api_key=settings.anthropic_api_key), settings.model)
    engine = Engine(settings, store, brain, sender)
    app = FastAPI(title="Agente Super Pitch Balmaceda")
    app.state.engine, app.state.store = engine, store

    def need_admin(authorization: Optional[str]):
        token = (authorization or "").removeprefix("Bearer ").strip()
        if not settings.admin_token or not hmac.compare_digest(token, settings.admin_token):
            raise HTTPException(401, "no autorizado")

    @app.get("/admin/panel")
    async def panel():
        from fastapi.responses import HTMLResponse
        return HTMLResponse(PANEL)

    @app.get("/health")
    async def health():
        return {"ok": True, "mode": settings.mode, "paused": store.is_paused()}

    @app.get("/webhook")
    async def verify(request: Request):
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and settings.verify_token and \
                hmac.compare_digest(q.get("hub.verify_token", ""), settings.verify_token):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(403, "verificación fallida")

    @app.post("/webhook")
    async def webhook(request: Request, background: BackgroundTasks,
                      x_hub_signature_256: Optional[str] = Header(default=None)):
        raw = await request.body()
        if not verify_signature(settings.app_secret, raw, x_hub_signature_256 or ""):
            raise HTTPException(401, "firma inválida")
        events = parse_events(json.loads(raw or b"{}"))
        for ev in events:
            background.add_task(engine.handle_event, ev)
        return {"received": len(events)}

    @app.post("/admin/pause")
    async def pause(authorization: Optional[str] = Header(default=None)):
        need_admin(authorization)
        store.set_paused(True)
        store.audit("-", "admin_pause")
        return {"paused": True}

    @app.post("/admin/resume")
    async def resume(authorization: Optional[str] = Header(default=None)):
        need_admin(authorization)
        store.set_paused(False)
        store.audit("-", "admin_resume")
        return {"paused": False}

    @app.get("/admin/status")
    async def status(authorization: Optional[str] = Header(default=None)):
        need_admin(authorization)
        return {"mode": settings.mode, "paused": store.is_paused(),
                "drafts": len(store.outbox("draft")), "unanswered": len(store.unanswered())}

    @app.get("/admin/drafts")
    async def drafts(authorization: Optional[str] = Header(default=None)):
        need_admin(authorization)
        return store.outbox("draft")

    @app.post("/admin/drafts/{oid}/approve")
    async def approve(oid: int, authorization: Optional[str] = Header(default=None)):
        need_admin(authorization)
        return {"result": await engine.approve(oid)}

    return app

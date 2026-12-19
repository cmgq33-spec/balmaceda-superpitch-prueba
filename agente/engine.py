"""Orquestación: deduplicar, respetar humanos y apagado, decidir, revisar, y recién entonces responder."""
import asyncio
import time
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from . import guards
from .brain import cost_usd
from .config import Settings
from .store import Store


class Engine:
    def __init__(self, settings: Settings, store: Store, brain, sender, clock: Optional[Callable[[], datetime]] = None):
        self.s, self.store, self.brain, self.sender = settings, store, brain, sender
        tz = ZoneInfo(settings.timezone)
        self.clock = clock or (lambda: datetime.now(tz))
        self._locks = {}

    def _lock(self, convo):
        return self._locks.setdefault(convo, asyncio.Lock())

    async def handle_event(self, ev: dict) -> str:
        if ev["kind"] == "echo":
            return self.handle_echo(ev)
        return await self.handle_inbound(ev)

    # Un funcionario escribió desde la app: el agente calla un tiempo.
    def handle_echo(self, ev) -> str:
        convo = ev.get("to")
        if self.store.is_agent_message(ev.get("id")):
            return "echo_propio"
        self.store.add_message(convo, "assistant", f"[Equipo del colegio] {ev.get('text') or '(mensaje no textual)'}", ev.get("id"))
        self.store.set_human_until(convo, time.time() + self.s.human_hold_hours * 3600)
        self.store.audit(convo, "human_takeover", f"hasta {self.s.human_hold_hours} h")
        return "human_takeover"

    async def handle_inbound(self, ev) -> str:
        convo = ev["from"]
        if not self.store.mark_processed(ev["id"]):
            return "duplicate"
        self.store.add_message(convo, "user", ev.get("text") or f"[mensaje {ev.get('type')}]", ev["id"])
        async with self._lock(convo):
            return await self._decide_and_reply(convo, ev)

    async def _decide_and_reply(self, convo, ev) -> str:
        now = self.clock()
        today = now.date()
        if self.store.is_paused():
            self.store.audit(convo, "paused")
            return "paused"
        st = self.store.state(convo)
        if st["human_until"] > time.time() or st["handoff"]:
            self.store.audit(convo, "silenced", "humano activo" if st["human_until"] > time.time() else "derivada")
            return "human_active"
        if ev.get("type") != "text" or not ev.get("text"):
            self.store.set_handoff(convo, "mensaje_no_textual")
            self.store.audit(convo, "handoff", f"tipo {ev.get('type')}")
            return "handoff_non_text"
        if self.store.cost_today(today.isoformat()) >= self.s.daily_cost_cap_usd:
            self.store.audit(convo, "cost_cap")
            return "cost_cap"
        if self.store.bot_replies_last_hour(convo) >= self.s.max_bot_replies_per_hour:
            self.store.set_handoff(convo, "limite_de_respuestas")
            self.store.audit(convo, "loop_guard")
            return "loop_guard"

        try:
            d = await self.brain.decide(self.store.history(convo, self.s.history_limit), today)
        except Exception as e:  # API caída, tiempo agotado, etc.: no se responde y queda pendiente
            self.store.audit(convo, "brain_error", repr(e))
            return "brain_error"

        self.store.add_usage(today.isoformat(), d.tokens_in, d.tokens_out, cost_usd(self.s.model, d.tokens_in, d.tokens_out))
        self.store.upsert_lead(convo, d.edad, d.cumple17_en_2027, d.ultimo_curso_aprobado, d.jornada, d.etapa)
        lead = self.store.lead(convo) or {}
        edad = lead.get("edad")
        cumple17 = None if lead.get("cumple17") is None else bool(lead["cumple17"])

        if d.parse_error or not d.text:
            self.store.set_handoff(convo, d.motivo_derivacion or "sin_texto")
            self.store.audit(convo, "handoff", d.motivo_derivacion or "sin_texto")
            return "handoff_silent"
        ok, why = guards.check(d.text, edad, cumple17, today)
        if not ok:
            self.store.set_handoff(convo, f"bloqueado:{why}")
            self.store.audit(convo, "blocked", f"{why}: {d.text[:120]}")
            return "blocked_handoff"
        if d.action == "handoff":
            self.store.set_handoff(convo, d.motivo_derivacion or "derivacion")
        return await self._deliver(convo, d.text, handoff=d.action == "handoff")

    async def _deliver(self, convo, text, handoff=False) -> str:
        if self.s.mode == "auto":
            wa_id = await self.sender.send_text(convo, text)
            self.store.add_outbox(convo, text, "sent", wa_id)
            self.store.add_message(convo, "assistant", text, wa_id)
            self.store.audit(convo, "sent", text[:120])
            return "handoff_sent" if handoff else "sent"
        self.store.add_outbox(convo, text, "draft")
        self.store.add_message(convo, "assistant", text)
        self.store.audit(convo, "drafted", text[:120])
        return "handoff_drafted" if handoff else "drafted"

    async def approve(self, outbox_id: int) -> str:
        row = next((r for r in self.store.outbox() if r["id"] == outbox_id), None)
        if not row or row["status"] != "draft":
            return "not_draftable"
        if self.store.is_paused():
            return "paused"
        wa_id = await self.sender.send_text(row["convo"], row["text"])
        self.store.update_outbox(outbox_id, "approved", wa_id)
        self.store.audit(row["convo"], "approved_sent", row["text"][:120])
        return "sent"

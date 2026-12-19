"""Memoria, deduplicación, auditoría y CRM mínimo en SQLite."""
import sqlite3
import threading
import time
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed(msg_id TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, convo TEXT, role TEXT, text TEXT, wa_id TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS convo_state(convo TEXT PRIMARY KEY, human_until REAL DEFAULT 0, handoff INTEGER DEFAULT 0, handoff_reason TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, convo TEXT, event TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, convo TEXT, text TEXT, status TEXT, ts REAL, wa_id TEXT);
CREATE TABLE IF NOT EXISTS usage(day TEXT PRIMARY KEY, in_tokens INTEGER DEFAULT 0, out_tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS leads(convo TEXT PRIMARY KEY, edad INTEGER, cumple17 INTEGER, curso TEXT, jornada TEXT, etapa TEXT, updated REAL);
"""


class Store:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    def _x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    # --- deduplicación
    def mark_processed(self, msg_id: str) -> bool:
        """True si es nuevo; False si ya se procesó (evita respuestas duplicadas)."""
        try:
            self._x("INSERT INTO processed(msg_id, ts) VALUES(?,?)", (msg_id, time.time()))
            return True
        except sqlite3.IntegrityError:
            return False

    # --- memoria
    def add_message(self, convo, role, text, wa_id=None, ts=None):
        self._x("INSERT INTO messages(convo, role, text, wa_id, ts) VALUES(?,?,?,?,?)",
                (convo, role, text, wa_id, ts or time.time()))

    def history(self, convo, limit=20):
        rows = self._x("SELECT role, text FROM messages WHERE convo=? ORDER BY id DESC LIMIT ?", (convo, limit)).fetchall()
        return [(r["role"], r["text"]) for r in reversed(rows)]

    def unanswered(self):
        """Conversaciones cuyo último mensaje es de la persona y no están en manos de un humano."""
        rows = self._x("""SELECT m.convo, m.text, m.ts FROM messages m
                          JOIN (SELECT convo, MAX(id) mid FROM messages GROUP BY convo) l ON l.mid = m.id
                          WHERE m.role='user'""").fetchall()
        return [dict(r) for r in rows]

    # --- estado por conversación
    def state(self, convo):
        r = self._x("SELECT * FROM convo_state WHERE convo=?", (convo,)).fetchone()
        return dict(r) if r else {"convo": convo, "human_until": 0, "handoff": 0, "handoff_reason": None}

    def set_human_until(self, convo, until):
        self._x("INSERT INTO convo_state(convo, human_until) VALUES(?,?) "
                "ON CONFLICT(convo) DO UPDATE SET human_until=excluded.human_until", (convo, until))

    def set_handoff(self, convo, reason):
        self._x("INSERT INTO convo_state(convo, handoff, handoff_reason) VALUES(?,1,?) "
                "ON CONFLICT(convo) DO UPDATE SET handoff=1, handoff_reason=excluded.handoff_reason", (convo, reason))

    def clear_handoff(self, convo):
        self._x("UPDATE convo_state SET handoff=0, handoff_reason=NULL WHERE convo=?", (convo,))

    # --- interruptor global
    def is_paused(self) -> bool:
        r = self._x("SELECT v FROM kv WHERE k='paused'").fetchone()
        return bool(r and r["v"] == "1")

    def set_paused(self, paused: bool):
        self._x("INSERT INTO kv(k,v) VALUES('paused',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", ("1" if paused else "0",))

    # --- bandeja de salida (borradores y enviados)
    def add_outbox(self, convo, text, status, wa_id=None) -> int:
        return self._x("INSERT INTO outbox(convo,text,status,ts,wa_id) VALUES(?,?,?,?,?)",
                       (convo, text, status, time.time(), wa_id)).lastrowid

    def outbox(self, status=None):
        if status:
            rows = self._x("SELECT * FROM outbox WHERE status=? ORDER BY id", (status,)).fetchall()
        else:
            rows = self._x("SELECT * FROM outbox ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def update_outbox(self, oid, status, wa_id=None):
        self._x("UPDATE outbox SET status=?, wa_id=COALESCE(?, wa_id) WHERE id=?", (status, wa_id, oid))

    def is_agent_message(self, wa_id) -> bool:
        return bool(self._x("SELECT 1 FROM outbox WHERE wa_id=?", (wa_id,)).fetchone())

    def bot_replies_last_hour(self, convo, now=None) -> int:
        now = now or time.time()
        return self._x("SELECT COUNT(*) c FROM outbox WHERE convo=? AND ts>? AND status IN ('sent','draft','approved')",
                       (convo, now - 3600)).fetchone()["c"]

    # --- costos
    def add_usage(self, day, tin, tout, cost):
        self._x("INSERT INTO usage(day,in_tokens,out_tokens,cost) VALUES(?,?,?,?) "
                "ON CONFLICT(day) DO UPDATE SET in_tokens=in_tokens+excluded.in_tokens, "
                "out_tokens=out_tokens+excluded.out_tokens, cost=cost+excluded.cost", (day, tin, tout, cost))

    def cost_today(self, day) -> float:
        r = self._x("SELECT cost FROM usage WHERE day=?", (day,)).fetchone()
        return float(r["cost"]) if r else 0.0

    # --- CRM
    def upsert_lead(self, convo, edad=None, cumple17=None, curso=None, jornada=None, etapa=None):
        cur = self._x("SELECT * FROM leads WHERE convo=?", (convo,)).fetchone()
        old = dict(cur) if cur else {}
        new = {
            "edad": edad if edad is not None else old.get("edad"),
            "cumple17": (1 if cumple17 else 0) if cumple17 is not None else old.get("cumple17"),
            "curso": curso or old.get("curso"),
            "jornada": jornada or old.get("jornada"),
            "etapa": etapa or old.get("etapa"),
        }
        self._x("INSERT INTO leads(convo,edad,cumple17,curso,jornada,etapa,updated) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(convo) DO UPDATE SET edad=excluded.edad, cumple17=excluded.cumple17, curso=excluded.curso, "
                "jornada=excluded.jornada, etapa=excluded.etapa, updated=excluded.updated",
                (convo, new["edad"], new["cumple17"], new["curso"], new["jornada"], new["etapa"], time.time()))

    def lead(self, convo) -> Optional[dict]:
        r = self._x("SELECT * FROM leads WHERE convo=?", (convo,)).fetchone()
        return dict(r) if r else None

    # --- auditoría y retención
    def audit(self, convo, event, detail=""):
        self._x("INSERT INTO audit(ts,convo,event,detail) VALUES(?,?,?,?)", (time.time(), convo, event, str(detail)[:500]))

    def audit_log(self, convo=None):
        rows = (self._x("SELECT * FROM audit WHERE convo=? ORDER BY id", (convo,)) if convo
                else self._x("SELECT * FROM audit ORDER BY id")).fetchall()
        return [dict(r) for r in rows]

    def purge_older_than(self, days: int, now=None) -> int:
        """Retención: borra mensajes y registros viejos. Devuelve cuántas filas de mensajes se borraron."""
        limit = (now or time.time()) - days * 86400
        n = self._x("DELETE FROM messages WHERE ts<?", (limit,)).rowcount
        self._x("DELETE FROM audit WHERE ts<?", (limit,))
        self._x("DELETE FROM processed WHERE ts<?", (limit,))
        return n

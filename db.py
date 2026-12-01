import hashlib
import sqlite3
from datetime import datetime

import config

ESTADOS = ["Recibido", "Observado", "En evaluacion", "Aprobado", "Listo para recojo"]
CERRADOS = ("Listo para recojo",)
LABEL_ESTADO = {"En evaluacion": "En evaluación"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tramites(
  id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT UNIQUE, dni_hash TEXT, nombre TEXT,
  email TEXT, telefono TEXT, tipo TEXT, estado TEXT, prob_critico REAL DEFAULT 0,
  dias_estimados INTEGER, consentimiento INTEGER, created_at TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS documentos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tramite_id INTEGER, nombre TEXT, clase TEXT, confianza REAL);
CREATE TABLE IF NOT EXISTS historial(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tramite_id INTEGER, estado TEXT, detalle TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS notificaciones(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tramite_id INTEGER, canal TEXT, destino TEXT,
  asunto TEXT, mensaje TEXT, estado_envio TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tramite_id INTEGER, puntaje INTEGER, comentario TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS auditoria(
  id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT, accion TEXT, tramite_id INTEGER, fecha TEXT);
CREATE INDEX IF NOT EXISTS ix_tramites_codigo ON tramites(codigo);
CREATE INDEX IF NOT EXISTS ix_tramites_dni ON tramites(dni_hash);
CREATE INDEX IF NOT EXISTS ix_tramites_estado ON tramites(estado);
CREATE INDEX IF NOT EXISTS ix_documentos_tramite ON documentos(tramite_id);
CREATE INDEX IF NOT EXISTS ix_historial_tramite ON historial(tramite_id);
CREATE INDEX IF NOT EXISTS ix_notificaciones_tramite ON notificaciones(tramite_id);
CREATE INDEX IF NOT EXISTS ix_feedback_tramite ON feedback(tramite_id);
"""


class _ConnCtx:
    """Context manager que abre, entrega y cierra la conexión (commit/rollback)."""
    def __init__(self):
        self._c = sqlite3.connect(config.DB_PATH, timeout=10)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA busy_timeout=5000")
        self._c.execute("PRAGMA foreign_keys=ON")

    def __enter__(self):
        return self._c

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._c.commit()
            else:
                self._c.rollback()
        finally:
            self._c.close()
        return False


def conn():
    return _ConnCtx()


def init_db():
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_dni(dni):
    return hashlib.sha256((config.DNI_SALT + (dni or "").strip()).encode()).hexdigest()


def auditar(usuario, accion, tramite_id=None):
    with conn() as c:
        c.execute("INSERT INTO auditoria(usuario,accion,tramite_id,fecha) VALUES(?,?,?,?)",
                  (usuario, accion, tramite_id, ahora()))


def carga_por_tipo(tipo):
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM tramites WHERE tipo=? AND estado NOT IN (?)",
                      (tipo, CERRADOS[0])).fetchone()[0]
    return round(min(n / config.CAPACIDAD_AREA, 1.5), 2)


def cargas_por_tipo():
    """Carga de todas las areas en una sola consulta (evita N+1 en el panel)."""
    with conn() as c:
        filas = c.execute("SELECT tipo, COUNT(*) FROM tramites WHERE estado NOT IN (?) GROUP BY tipo",
                          (CERRADOS[0],)).fetchall()
    return {f[0]: round(min(f[1] / config.CAPACIDAD_AREA, 1.5), 2) for f in filas}


def dias_desde(fecha_txt):
    try:
        return max(0, (datetime.now() - datetime.strptime(fecha_txt, "%Y-%m-%d %H:%M:%S")).days)
    except (TypeError, ValueError):
        return 0

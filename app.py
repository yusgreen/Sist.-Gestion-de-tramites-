import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlparse

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

import config
import db
import ml
import notifier
import ocr
from data_gen import DOC_NOMBRES, LABEL_TIPO, TIPOS, generar_cvs
from ocr import extraer_texto

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config.update(
    MAX_CONTENT_LENGTH=config.MAX_TOTAL_UPLOAD_BYTES,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=config.SESSION_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_HORAS),
)
# Detras de Render (proxy HTTPS) se confia en X-Forwarded-For/Proto:
# asi la IP real se usa para los limites y las cookies seguras funcionan.
if config.TRUST_PROXY:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=0, x_port=0)
    if config.EN_PRODUCCION:
        app.config["PREFERRED_URL_SCHEME"] = "https"

# Sin OCR disponible solo se aceptan documentos de texto.
EXT_PERMITIDAS = set(config.ALLOWED_UPLOAD_EXT)
if not ocr.DISPONIBLE:
    EXT_PERMITIDAS -= set(ocr.EXT_IMAGEN)

db.init_db()


def _avisos_produccion():
    """Avisa en el registro del servidor si falta configurar algo critico."""
    if not config.EN_PRODUCCION:
        return
    if config.PANEL_PASSWORD == "yau2026":
        app.logger.warning("SEGURIDAD: define PANEL_PASSWORD; se esta usando la clave de ejemplo.")
    if config.DNI_SALT == "sal-municipal-yau":
        app.logger.warning("SEGURIDAD: define DNI_SALT propio; el valor por defecto es publico.")
    if not ocr.DISPONIBLE:
        app.logger.warning("OCR no disponible: solo se aceptan .txt/.md/.csv "
                           "(para fotos se necesita Tesseract).")


_avisos_produccion()

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,10}$")
TEL_RE = re.compile(r"^[0-9+()\s.-]{6,20}$")
CODIGO_RE = re.compile(r"^[A-Z0-9-]{4,20}$")

# Limites anti abuso en memoria, por IP: { (accion, ip): [marcas de tiempo] }
_LIMITES = {}


def _ip():
    return request.remote_addr or "desconocido"


def _purgar_limites(ahora):
    """Quita IPs sin actividad reciente (la ventana mas larga es de 1 hora)."""
    if len(_LIMITES) < 1000:
        return
    for k, hist in list(_LIMITES.items()):
        if not hist or ahora - hist[-1] > 3600:
            _LIMITES.pop(k, None)


def limitar(accion, maximo, ventana):
    """Registra una solicitud y devuelve False si la IP supero el limite."""
    ahora = time.time()
    k = (accion, _ip())
    hist = [t for t in _LIMITES.get(k, []) if ahora - t < ventana]
    if len(hist) >= maximo:
        _LIMITES[k] = hist
        return False
    hist.append(ahora)
    _LIMITES[k] = hist
    _purgar_limites(ahora)
    return True


def limpiar_limite(accion):
    _LIMITES.pop((accion, _ip()), None)


def _url_interna(destino):
    """Solo permite rutas relativas del propio sitio (evita redirecciones abiertas)."""
    if not destino or not destino.startswith("/") or destino.startswith("//"):
        return None
    if urlparse(destino).netloc:
        return None
    return destino


def _referer_local():
    """Ruta del referer solo si pertenece al mismo sitio (evita redirecciones abiertas)."""
    ref = request.referrer
    if not ref:
        return None
    partes = urlparse(ref)
    if partes.netloc and partes.netloc != request.host:
        return None
    return partes.path + (("?" + partes.query) if partes.query else "")


def _mensaje_formato(ext):
    if ext in ocr.EXT_IMAGEN and not ocr.DISPONIBLE:
        return ("Por ahora no podemos leer fotos de documentos. "
                "Pega el texto o sube un archivo .txt, .md o .csv.")
    permitidos = ", ".join(sorted(EXT_PERMITIDAS))
    return f"Formato no permitido: {ext or '(sin extensión)'}. Usa: {permitidos}."


@app.before_request
def _verificar_origen():
    """Mitigacion CSRF sin dependencias: el navegador debe enviar un origen propio."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origen = request.headers.get("Origin") or request.headers.get("Referer")
        if origen:
            host = urlparse(origen).netloc
            if host and host != request.host:
                abort(403)
    return None


@app.after_request
def _cabeceras_seguridad(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    if request.is_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Sin scripts inline: todo el JS vive en /static
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'")
    # Datos personales: no guardar en cache del navegador
    if session.get("personal") or request.endpoint in ("consulta", "feedback", "api_estado"):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@app.context_processor
def _contexto_global():
    return {"ocr_disponible": ocr.DISPONIBLE}


@app.get("/healthz")
def healthz():
    """Chequeo de salud para Render (sin sesion ni datos personales)."""
    try:
        with db.conn() as c:
            c.execute("SELECT 1").fetchone()
    except Exception:
        app.logger.exception("Fallo el chequeo de salud")
        return jsonify({"estado": "error"}), 503
    return jsonify({"estado": "ok"}), 200


ABIERTOS_SQL = "estado NOT IN ('Listo para recojo')"
FLUJO = ["Recibido", "En evaluacion", "Aprobado", "Listo para recojo"]
GRUPOS = {"prioridad": "Detección de trámites críticos", "tiempo": "Estimación del tiempo", "documentos": "Reconocimiento de documentos"}
# etiqueta, explicación, ¿se muestra como porcentaje?
ETIQUETAS = {
    "accuracy": ("Aciertos", "De cada 100 casos, cuántos acierta.", True),
    "precision": ("Precisión", "Cuando dice «crítico», cuántas veces tiene razón.", True),
    "recall": ("Críticos detectados", "Qué parte de los trámites críticos reales detecta.", True),
    "f1": ("Equilibrio (F1)", "Combina precisión y críticos detectados.", True),
    "roc_auc": ("Separación (ROC-AUC)", "Qué tan bien distingue críticos de normales.", True),
    "f1_macro": ("Equilibrio (F1)", "Promedio de todos los tipos de documento.", True),
    "mae_dias": ("Error medio", "Cuántos días se equivoca en promedio.", False),
    "rmse_dias": ("Error en casos extremos", "Penaliza más las equivocaciones grandes.", False),
    "r2": ("Ajuste (R²)", "Cuánto del tiempo real explica el modelo.", True),
}


@app.template_filter("tipo")
def _tipo(t):
    return LABEL_TIPO.get(t, t)


@app.template_filter("estado")
def _estado(e):
    return db.LABEL_ESTADO.get(e, e)


def solo_personal(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("personal"):
            return redirect(url_for("login", next=request.path))
        return f(*a, **k)
    return w


def _filas_modelo(tramite_rows):
    if not tramite_rows:
        return []
    with db.conn() as c:
        stats = {r["tramite_id"]: (r["deriv"], r["falt"]) for r in c.execute(
            "SELECT tramite_id, COUNT(*) AS deriv, "
            "SUM(CASE WHEN estado='Observado' THEN 1 ELSE 0 END) AS falt "
            "FROM historial GROUP BY tramite_id")}
    cargas = db.cargas_por_tipo()
    filas = []
    for t in tramite_rows:
        deriv, falt = stats.get(t["id"], (0, 0))
        filas.append({"tipo": t["tipo"], "dias_transcurridos": db.dias_desde(t["created_at"]),
                      "num_derivaciones": max(0, deriv - 1), "docs_faltantes": min(falt, 2),
                      "carga_area": cargas.get(t["tipo"], 0.0)})
    return filas


def _cambiar_estado(t, nuevo, detalle, usuario="sistema"):
    with db.conn() as c:
        c.execute("UPDATE tramites SET estado=?, closed_at=? WHERE id=?",
                  (nuevo, db.ahora() if nuevo in db.CERRADOS else None, t["id"]))
        c.execute("INSERT INTO historial(tramite_id,estado,detalle,fecha) VALUES(?,?,?,?)",
                  (t["id"], nuevo, detalle, db.ahora()))
    db.auditar(usuario, f"estado -> {nuevo}", t["id"])
    notifier.notificar(t["id"], t["nombre"], t["email"], t["telefono"],
                       f"Trámite {t['codigo']}: {db.LABEL_ESTADO.get(nuevo, nuevo)}", f"Tu trámite {t['codigo']} ahora está: {db.LABEL_ESTADO.get(nuevo, nuevo)}. {detalle}")


# ---------------- Ciudadano ----------------
@app.route("/")
def index():
    tipos_js = {t: {"label": LABEL_TIPO.get(t, t), "plazo": v["plazo"],
                    "docs": [{"id": d, "nombre": DOC_NOMBRES[d]} for d in v["docs"]]} for t, v in TIPOS.items()}
    return render_template("index.html", tipos=list(TIPOS), tipos_js=tipos_js)


@app.post("/tramites")
def registrar():
    if not limitar("registro", *config.RATE_REGISTRO):
        flash("Recibimos muchos registros desde tu conexión. Espera unos minutos e inténtalo otra vez.", "error")
        return redirect(url_for("index"))
    f = request.form
    if not f.get("consentimiento"):
        flash("Debes aceptar el tratamiento de tus datos personales (Ley N.º 29733).", "error")
        return redirect(url_for("index"))
    tipo = (f.get("tipo") or "").strip()
    dni = (f.get("dni") or "").strip()
    nombre = " ".join((f.get("nombre") or "").split())[:config.MAX_NOMBRE]
    email = (f.get("email") or "").strip()[:config.MAX_EMAIL]
    telefono = (f.get("telefono") or "").strip()[:config.MAX_TELEFONO]
    texto_manual = (f.get("texto_manual") or "")[:config.MAX_TEXTO_MANUAL]

    if tipo not in TIPOS:
        flash("Elige un trámite de la lista.", "error")
        return redirect(url_for("index"))
    if not (dni.isascii() and dni.isdigit() and len(dni) == 8):
        flash("Revisa el DNI: debe tener 8 números.", "error")
        return redirect(url_for("index"))
    if len(nombre) < 3:
        flash("Escribe tu nombre completo.", "error")
        return redirect(url_for("index"))
    if email and not EMAIL_RE.match(email):
        flash("Revisa el correo: parece incompleto.", "error")
        return redirect(url_for("index"))
    if telefono and not TEL_RE.match(telefono):
        flash("Revisa el celular: usa solo números (puedes incluir + o espacios).", "error")
        return redirect(url_for("index"))

    # 1) Extraer texto de cada documento y clasificarlo con ML (limites de tamaño, extension y cantidad)
    archivos = [a for a in request.files.getlist("docs") if a and a.filename]
    if len(archivos) > config.MAX_ARCHIVOS:
        flash(f"Puedes subir hasta {config.MAX_ARCHIVOS} archivos por trámite.", "error")
        return redirect(url_for("index"))
    docs = []
    for a in archivos:
        ext = os.path.splitext(a.filename)[1].lower()
        if ext not in EXT_PERMITIDAS:
            flash(_mensaje_formato(ext), "error")
            return redirect(url_for("index"))
        a.stream.seek(0, 2)
        size = a.stream.tell()
        a.stream.seek(0)
        if size > config.MAX_UPLOAD_BYTES:
            flash(f"Cada archivo debe pesar menos de {config.MAX_UPLOAD_MB} MB.", "error")
            return redirect(url_for("index"))
        docs.append((secure_filename(a.filename) or "archivo", extraer_texto(a)))
    bloques = [b for b in texto_manual.split("\n\n") if b.strip()][:config.MAX_ARCHIVOS]
    for i, bloque in enumerate(bloques, 1):
        docs.append((f"texto_pegado_{i}", bloque))

    try:
        clasificados = [(n, *ml.clasificar_documento(t)) for n, t in docs]
        faltan = ml.documentos_faltantes(tipo, [c for _, c, p in clasificados if p >= 0.4])
    except Exception:
        app.logger.exception("No se pudieron clasificar los documentos")
        clasificados = [(n, "desconocido", 0.0) for n, _ in docs]
        faltan = list(TIPOS[tipo]["docs"])

    # 2) Guardar con codigo unico; si choca, se reintenta
    datos = (db.hash_dni(dni), nombre, email, telefono, tipo, "Recibido", 1, db.ahora())
    tid, codigo = None, ""
    for _ in range(6):
        codigo = "YAU-" + secrets.token_hex(3).upper()
        try:
            with db.conn() as c:
                cur = c.execute(
                    "INSERT INTO tramites(codigo,dni_hash,nombre,email,telefono,tipo,estado,consentimiento,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)", (codigo, *datos))
                tid = cur.lastrowid
                c.execute("INSERT INTO historial(tramite_id,estado,detalle,fecha) VALUES(?,?,?,?)",
                          (tid, "Recibido", "Registro del tramite", db.ahora()))
                for n, clase, p in clasificados:
                    c.execute("INSERT INTO documentos(tramite_id,nombre,clase,confianza) VALUES(?,?,?,?)",
                              (tid, n, clase, p))
                t = c.execute("SELECT * FROM tramites WHERE id=?", (tid,)).fetchone()
            break
        except sqlite3.IntegrityError:
            tid = None
    if tid is None:
        flash("No pudimos guardar tu trámite. Inténtalo de nuevo.", "error")
        return redirect(url_for("index"))

    # 3) Prioridad y tiempo estimado (ML), tolerante a fallos
    prob, dias = 0.0, TIPOS[tipo]["plazo"]
    try:
        prob, _critico, dias = ml.evaluar_tramites([{
            "tipo": tipo, "dias_transcurridos": 0, "num_derivaciones": 0,
            "docs_faltantes": len(faltan), "carga_area": db.carga_por_tipo(tipo)}])[0]
    except Exception:
        app.logger.exception("No se pudo estimar prioridad y tiempo")
    with db.conn() as c:
        c.execute("UPDATE tramites SET prob_critico=?, dias_estimados=? WHERE id=?", (prob, dias, tid))

    # 4) Notificar sin romper el registro si el envio falla
    try:
        if faltan:
            nombres = ", ".join(DOC_NOMBRES[d] for d in faltan)
            _cambiar_estado(t, "Observado", f"Faltan o no se reconocieron estos documentos: {nombres}. "
                                            f"Preséntalos para continuar con tu trámite.")
        else:
            notifier.notificar(tid, nombre, email, telefono, f"Trámite {codigo} recibido",
                               f"Recibimos tu trámite {codigo}. Tiempo estimado de atención: {dias} días.")
    except Exception:
        app.logger.exception("No se pudo registrar la notificación inicial")
    return redirect(url_for("consulta", codigo=codigo, dni=dni))


@app.route("/consulta", methods=["GET", "POST"])
def consulta():
    codigo = (request.values.get("codigo") or "").strip().upper()[:20]
    dni = (request.values.get("dni") or "").strip()[:8]
    t = hist = notifs = docs = None
    if request.method == "POST" and not limitar("consulta", *config.RATE_CONSULTA):
        flash("Demasiadas consultas seguidas. Espera un momento y vuelve a intentarlo.", "error")
        return render_template("consulta.html", t=None, hist=None, notifs=None, docs=None,
                               codigo=codigo, dni=dni, doc_nombres=DOC_NOMBRES, flujo=FLUJO,
                               paso=0, requeridos=[], observacion=""), 429
    valido = (CODIGO_RE.match(codigo) and dni.isascii() and dni.isdigit() and len(dni) == 8)
    if codigo and dni and valido:
        with db.conn() as c:
            t = c.execute("SELECT * FROM tramites WHERE codigo=? AND dni_hash=?", (codigo, db.hash_dni(dni))).fetchone()
            if t:
                hist = c.execute("SELECT * FROM historial WHERE tramite_id=? ORDER BY id", (t["id"],)).fetchall()
                notifs = c.execute("SELECT * FROM notificaciones WHERE tramite_id=? AND canal='portal' ORDER BY id DESC",
                                   (t["id"],)).fetchall()
                docs = c.execute("SELECT * FROM documentos WHERE tramite_id=?", (t["id"],)).fetchall()
            else:
                flash("No encontramos el trámite. Revisa que el código y el DNI estén bien escritos.", "error")
    elif codigo or dni:
        flash("Revisa el código y el DNI: el DNI debe tener 8 números.", "error")
    requeridos, paso, observacion = [], 0, ""
    if t:
        detectados = {d["clase"] for d in docs if d["confianza"] >= 0.4}
        requeridos = [{"nombre": DOC_NOMBRES[d], "ok": d in detectados}
                      for d in TIPOS.get(t["tipo"], {}).get("docs", [])]
        paso = FLUJO.index(t["estado"]) if t["estado"] in FLUJO else 0
        obs = [h["detalle"] for h in hist if h["estado"] == "Observado"]
        observacion = obs[-1] if obs else ""
    return render_template("consulta.html", t=t, hist=hist, notifs=notifs, docs=docs, codigo=codigo, dni=dni,
                           doc_nombres=DOC_NOMBRES, flujo=FLUJO, paso=paso, requeridos=requeridos,
                           observacion=observacion)


@app.post("/feedback")
def feedback():
    codigo = (request.form.get("codigo") or "").strip().upper()[:20]
    dni = (request.form.get("dni") or "").strip()[:8]
    try:
        puntaje = int(request.form.get("puntaje", ""))
    except (TypeError, ValueError):
        puntaje = 0
    comentario = (request.form.get("comentario") or "")[:config.MAX_COMENTARIO]
    if not limitar("feedback", *config.RATE_FEEDBACK):
        flash("Ya recibimos varias opiniones desde tu conexión. Inténtalo más tarde.", "error")
        return redirect(url_for("consulta", codigo=codigo, dni=dni))
    if not 1 <= puntaje <= 5:
        flash("Elige una puntuación de 1 a 5.", "error")
        return redirect(url_for("consulta", codigo=codigo, dni=dni))
    with db.conn() as c:
        t = c.execute("SELECT id, estado FROM tramites WHERE codigo=? AND dni_hash=?",
                      (codigo, db.hash_dni(dni))).fetchone()
        if not t:
            flash("No encontramos el trámite para registrar tu opinión.", "error")
        elif t["estado"] != "Listo para recojo":
            flash("La opinión se habilita cuando el trámite está listo para recojo.", "error")
        elif c.execute("SELECT 1 FROM feedback WHERE tramite_id=?", (t["id"],)).fetchone():
            flash("Ya registramos tu opinión para este trámite. ¡Gracias!", "ok")
        else:
            c.execute("INSERT INTO feedback(tramite_id,puntaje,comentario,fecha) VALUES(?,?,?,?)",
                      (t["id"], puntaje, comentario, db.ahora()))
            flash("Gracias por tu opinión.", "ok")
    return redirect(url_for("consulta", codigo=codigo, dni=dni))


# ---------------- Personal municipal ----------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if not limitar("login", *config.RATE_LOGIN):
            flash("Demasiados intentos. Espera unos minutos.", "error")
            return render_template("login.html"), 429
        usuario = (request.form.get("usuario") or "").strip()[:50]
        clave = (request.form.get("clave") or "")[:100]
        ok = (hmac.compare_digest(usuario.encode("utf-8"), config.PANEL_USER.encode("utf-8"))
              and hmac.compare_digest(clave.encode("utf-8"), config.PANEL_PASSWORD.encode("utf-8")))
        if ok:
            session.clear()
            session.permanent = True
            session["personal"] = usuario
            limpiar_limite("login")
            db.auditar(usuario, "inicio de sesion")
            return redirect(_url_interna(request.args.get("next")) or url_for("panel"))
        db.auditar(usuario or "desconocido", "intento de sesion fallido")
        flash("Usuario o clave incorrectos. Vuelve a intentarlo.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/panel")
@solo_personal
def panel():
    with db.conn() as c:
        rows = c.execute(f"SELECT * FROM tramites WHERE {ABIERTOS_SQL}").fetchall()
    try:
        evals = ml.evaluar_tramites(_filas_modelo(rows))
    except Exception:
        app.logger.exception("No se pudo calcular la prioridad; se usa el plazo como respaldo")
        evals = [(0.0, False, TIPOS.get(t["tipo"], {}).get("plazo", 15)) for t in rows]
    items = []
    for t, (prob, critico, dias) in zip(rows, evals):
        items.append({"t": t, "prob": prob, "critico": critico, "dias": dias,
                      "plazo": TIPOS.get(t["tipo"], {}).get("plazo", 15),
                      "transcurridos": db.dias_desde(t["created_at"])})
    if items:
        with db.conn() as c:
            c.executemany("UPDATE tramites SET prob_critico=?, dias_estimados=? WHERE id=?",
                          [(i["prob"], i["dias"], i["t"]["id"]) for i in items])
    items.sort(key=lambda x: -x["prob"])
    resumen = {"total": len(items), "criticos": sum(i["critico"] for i in items),
               "vencidos": sum(i["transcurridos"] > i["plazo"] for i in items),
               "observados": sum(i["t"]["estado"] == "Observado" for i in items)}
    return render_template("panel.html", items=items, estados=db.ESTADOS, resumen=resumen,
                           actualizado=datetime.now().strftime("%d/%m/%Y a las %H:%M"))


@app.post("/panel/<int:tid>/estado")
@solo_personal
def cambiar(tid):
    with db.conn() as c:
        t = c.execute("SELECT * FROM tramites WHERE id=?", (tid,)).fetchone()
    estado = request.form.get("estado")
    detalle = (request.form.get("detalle") or "").strip()[:config.MAX_DETALLE]
    if not t or estado not in db.ESTADOS:
        flash("No encontramos el trámite o el estado no es válido.", "error")
    elif estado == t["estado"]:
        flash("El trámite ya está en ese estado.", "error")
    elif t["estado"] == "Listo para recojo":
        flash("El trámite está cerrado; no se puede reabrir desde la cola.", "error")
    elif estado == "Observado" and not detalle:
        flash("Escribe el motivo de la observación para avisar al ciudadano.", "error")
    else:
        _cambiar_estado(t, estado, detalle, session["personal"])
    return redirect(url_for("panel"))


@app.route("/cv", methods=["GET", "POST"])
@solo_personal
def cv():
    perfil_demo, cvs_demo = generar_cvs()
    perfil = perfil_demo
    resultado = None
    if request.method == "POST":
        perfil = (request.form.get("perfil") or "")[:config.MAX_PERFIL]
        cvs = {}
        archivos = [a for a in request.files.getlist("cvs") if a and a.filename]
        if len(archivos) > config.MAX_CVS:
            flash(f"Puedes subir hasta {config.MAX_CVS} currículos a la vez.", "error")
            return redirect(url_for("cv"))
        for a in archivos:
            ext = os.path.splitext(a.filename)[1].lower()
            if ext not in {".txt", ".md", ".csv"}:
                flash(_mensaje_formato(ext), "error")
                return redirect(url_for("cv"))
            a.stream.seek(0, 2)
            if a.stream.tell() > config.MAX_UPLOAD_BYTES:
                a.stream.seek(0)
                flash(f"El archivo supera {config.MAX_UPLOAD_MB} MB.", "error")
                return redirect(url_for("cv"))
            a.stream.seek(0)
            cvs[secure_filename(a.filename) or "cv.txt"] = extraer_texto(a)
        if not cvs:
            cvs = cvs_demo
        resultado = ml.rankear_cvs(perfil, {k: v for k, v in cvs.items() if v.strip()})
        db.auditar(session["personal"], "ranking de CV")
    return render_template("cv.html", perfil=perfil, resultado=resultado)


@app.route("/metricas")
@solo_personal
def metricas():
    with db.conn() as c:
        q = lambda s: c.execute(s).fetchone()[0]
        kpi = {
            "total": q("SELECT COUNT(*) FROM tramites"),
            "abiertos": q(f"SELECT COUNT(*) FROM tramites WHERE {ABIERTOS_SQL}"),
            "observados_pct": round(100 * q("SELECT COUNT(DISTINCT tramite_id) FROM historial WHERE estado='Observado'")
                                    / max(1, q("SELECT COUNT(*) FROM tramites")), 1),
            "dias_prom_cierre": round(q("SELECT AVG(julianday(closed_at)-julianday(created_at)) FROM tramites "
                                        "WHERE closed_at IS NOT NULL") or 0, 1),
            "csat": round(q("SELECT AVG(puntaje) FROM feedback") or 0, 2),
            "notificaciones": q("SELECT COUNT(*) FROM notificaciones"),
        }
        orden = {e: i for i, e in enumerate(db.ESTADOS)}
        por_estado = sorted(((r[0], r[1]) for r in c.execute("SELECT estado, COUNT(*) FROM tramites GROUP BY estado")),
                            key=lambda x: orden.get(x[0], 99))
        por_tipo = [(r[0], r[1]) for r in c.execute("SELECT tipo, COUNT(*) n FROM tramites GROUP BY tipo ORDER BY n DESC")]
    return render_template("metricas.html", kpi=kpi, modelos=ml.metricas_modelos(), por_estado=por_estado,
                           por_tipo=por_tipo, grupos=GRUPOS, etiquetas=ETIQUETAS)


@app.route("/api/tramites/<codigo>")
def api_estado(codigo):
    if not limitar("api", *config.RATE_API):
        return jsonify({"error": "demasiadas solicitudes"}), 429
    codigo = (codigo or "").strip().upper()[:20]
    dni = (request.args.get("dni", "") or "").strip()[:8]
    if not CODIGO_RE.match(codigo) or not (dni.isascii() and dni.isdigit() and len(dni) == 8):
        return jsonify({"error": "parámetros inválidos"}), 400
    with db.conn() as c:
        t = c.execute("SELECT codigo,tipo,estado,dias_estimados,created_at FROM tramites WHERE codigo=? AND dni_hash=?",
                      (codigo, db.hash_dni(dni))).fetchone()
    return (jsonify(dict(t)), 200) if t else (jsonify({"error": "no encontrado"}), 404)


@app.errorhandler(404)
def _no_encontrado(e):
    return render_template("404.html"), 404


@app.errorhandler(403)
def _prohibido(e):
    return render_template("403.html"), 403


@app.errorhandler(500)
def _error_interno(e):
    app.logger.exception("Error interno no controlado")
    return render_template("500.html"), 500


@app.errorhandler(413)
def _archivo_grande(e):
    flash(f"El archivo supera el límite de {config.MAX_UPLOAD_MB} MB por archivo "
          f"({config.MAX_TOTAL_UPLOAD_MB} MB en total).", "error")
    return redirect(_referer_local() or url_for("index"))


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "0") == "1")

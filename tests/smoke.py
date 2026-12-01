"""Pruebas de humo sin dependencias extra: python tests/smoke.py

Usa una base temporal, asi que no toca los datos reales.
"""
import base64
import io
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import config  # noqa: E402

config.DB_PATH = os.path.join(tempfile.gettempdir(), "yau_smoke.db")
for sufijo in ("", "-wal", "-shm"):
    try:
        os.remove(config.DB_PATH + sufijo)
    except OSError:
        pass

import app as appmod  # noqa: E402
import db  # noqa: E402
from data_gen import TIPOS  # noqa: E402

app = appmod.app
fallos = []

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def check(nombre, cond, extra=""):
    if not cond:
        fallos.append(nombre)
    print(("OK    " if cond else "FALLA ") + nombre + (("  | " + str(extra)) if extra else ""))


def fila(sql, args=()):
    with db.conn() as c:
        return c.execute(sql, args).fetchone()


def cuenta(sql, args=()):
    with db.conn() as c:
        return c.execute(sql, args).fetchone()[0]


print("== Configuracion ==")
check("SECRET_KEY generada y larga", len(config.SECRET_KEY) == 64 and config.SECRET_KEY != "cambiar-en-produccion")
if not config.EN_PRODUCCION:
    check("Sin produccion local", config.TRUST_PROXY is False and config.SESSION_COOKIE_SECURE is False)
check("Zona horaria definida", os.environ.get("TZ") == "America/Lima")

print("\n== Rutas y cabeceras ==")
c = app.test_client()
for ruta in ("/", "/consulta", "/login"):
    check(f"GET {ruta} = 200", c.get(ruta).status_code == 200)
r = c.get("/healthz")
check("healthz = 200 ok", r.status_code == 200 and r.get_json() == {"estado": "ok"})
r = c.get("/consulta")
csp = r.headers.get("Content-Security-Policy", "")
check("CSP sin scripts inline", "script-src 'self';" in csp and "'unsafe-inline'" not in csp.split("style-src")[0])
check("Consulta sin cache", r.headers.get("Cache-Control") == "no-store")
check("X-Frame-Options", r.headers.get("X-Frame-Options") == "DENY")
check("404 personalizada", c.get("/no-existe").status_code == 404)
check("403 personalizada", app.test_client().post("/tramites", data={}, headers={"Origin": "https://evil.example"}).status_code == 403)
check("Sin HSTS sin https", c.get("/").headers.get("Strict-Transport-Security") is None)
check("Home muestra extensiones de texto u OCR", "Archivos de texto" in c.get("/").get_data(as_text=True))

print("\n== Registro: validaciones ==")
tipo = list(TIPOS)[0]
base = dict(tipo=tipo, dni="12345678", nombre="Ana Prueba", email="ana@example.com",
            telefono="999 999 999", consentimiento="on")
c = app.test_client()
c.post("/tramites", data={**base, "email": "malcorreo"})
check("Correo invalido rechazado", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "dni": "１２３４５６７８"})
check("DNI no ASCII rechazado", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "dni": "1234567"})
check("DNI corto rechazado", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "telefono": "abc"})
check("Celular invalido rechazado", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "consentimiento": ""})
check("Sin consentimiento rechazado", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "docs": [(io.BytesIO(b"x"), f"d{i}.txt") for i in range(9)]},
       content_type="multipart/form-data")
check("Limite de 8 archivos", cuenta("SELECT COUNT(*) FROM tramites") == 0)
c.post("/tramites", data={**base, "docs": (io.BytesIO(b"x"), "virus.exe")},
       content_type="multipart/form-data")
check("Extension no permitida", cuenta("SELECT COUNT(*) FROM tramites") == 0)

print("\n== OCR apagado (como en Render sin Tesseract) ==")
ext_original, ocr_original = appmod.EXT_PERMITIDAS, appmod.ocr.DISPONIBLE
appmod.EXT_PERMITIDAS = {".txt", ".md", ".csv"}
appmod.ocr.DISPONIBLE = False
r = c.post("/tramites", data={**base, "docs": (io.BytesIO(PNG), "foto.png")},
           content_type="multipart/form-data", follow_redirects=True)
texto = r.get_data(as_text=True)
check("Aviso claro al subir foto sin OCR", "no podemos leer fotos" in texto)
check("No crea tramite con foto sin OCR", cuenta("SELECT COUNT(*) FROM tramites") == 0)
r = c.get("/")
check("La pagina oculta extensiones de imagen", "accept=\".txt,.md,.csv\"" in r.get_data(as_text=True))
appmod.EXT_PERMITIDAS, appmod.ocr.DISPONIBLE = ext_original, ocr_original

print("\n== Limite total (413) ==")
grande = io.BytesIO(b"x" * (config.MAX_TOTAL_UPLOAD_BYTES + 1024))
r = c.post("/tramites", data={**base, "docs": (grande, "grande.txt")},
           content_type="multipart/form-data", headers={"Referer": "https://evil.example/x"})
check("413/403 con referer externo no redirige fuera", r.status_code in (302, 403) and
      not (r.headers.get("Location") or "").startswith("https://evil"), r.status_code)
grande = io.BytesIO(b"x" * (config.MAX_TOTAL_UPLOAD_BYTES + 1024))
r = c.post("/tramites", data={**base, "docs": (grande, "grande.txt")},
           content_type="multipart/form-data", headers={"Referer": "http://localhost/consulta?codigo=YAU-ABCDEF"})
check("413 con referer local vuelve a la misma pagina",
      r.status_code == 302 and "codigo=YAU-ABCDEF" in r.headers["Location"], r.headers.get("Location"))
check("413 no crea tramite", cuenta("SELECT COUNT(*) FROM tramites") == 0)

print("\n== Registro correcto ==")
appmod._LIMITES.clear()
data_ok = {**base, "nombre": "  Ana    Prueba  ",
           "texto_manual": "Solicitud de licencia de funcionamiento con todos los datos.",
           "docs": (io.BytesIO(PNG), "foto.png")}
r = c.post("/tramites", data=data_ok, content_type="multipart/form-data")
loc = r.headers.get("Location", "")
check("Registro redirige a consulta", r.status_code == 302 and "/consulta?codigo=YAU-" in loc, loc)
t = fila("SELECT * FROM tramites ORDER BY id DESC LIMIT 1")
check("Nombre normalizado", t["nombre"] == "Ana Prueba", t["nombre"])
check("DNI hasheado", t["dni_hash"] != "12345678" and len(t["dni_hash"]) == 64)
check("Codigo YAU-", t["codigo"].startswith("YAU-") and len(t["codigo"]) == 10, t["codigo"])
check("Codigo unico indexado", cuenta("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name='ix_tramites_codigo'") == 1)

largo = c.post("/tramites", data={**base, "nombre": "A" * 500, "dni": "87654321"})
t2 = fila("SELECT * FROM tramites WHERE dni_hash=?", (db.hash_dni("87654321"),))
check("Nombre limitado a 120", t2 is not None and len(t2["nombre"]) == 120)

print("\n== Consulta y API ==")
r = c.get(loc)
check("Consulta del tramite = 200", r.status_code == 200)
check("Muestra el codigo", t["codigo"] in r.get_data(as_text=True))
check("DNI invalido no rompe", c.post("/consulta", data={"codigo": "YAU-XXXX", "dni": "abcdefgh"}).status_code == 200)
check("Codigo inexistente no rompe", c.post("/consulta", data={"codigo": "YAU-XXXX", "dni": "12345678"}).status_code == 200)
check("API parametros invalidos = 400", c.get("/api/tramites/abc?dni=12").status_code == 400)
r = c.get(f"/api/tramites/{t['codigo']}?dni=12345678")
check("API tramite valido = 200", r.status_code == 200 and r.get_json()["codigo"] == t["codigo"])

print("\n== Personal ==")
staff = app.test_client()
r = staff.post("/login", data={"usuario": "personal", "clave": "yau2026"})
check("Login correcto", r.status_code == 302)
check("Panel = 200", staff.get("/panel").status_code == 200)
check("CV = 200", staff.get("/cv").status_code == 200)
check("Metricas = 200", staff.get("/metricas").status_code == 200)
r = staff.post("/login", data={"usuario": "personal", "clave": "yau2026"}, query_string={"next": "https://evil.example"})
check("next externo ignorado", r.headers.get("Location", "").endswith("/panel"))
r = staff.post("/login", data={"usuario": "personal", "clave": "yau2026"}, query_string={"next": "//evil.example"})
check("next // ignorado", r.headers.get("Location", "").endswith("/panel"))
r = staff.post("/login", data={"usuario": "personal", "clave": "yau2026"}, query_string={"next": "/cv"})
check("next interno permitido", r.headers.get("Location", "").endswith("/cv"))

r = staff.post(f"/panel/{t['id']}/estado", data={"estado": "Aprobado"}, headers={"Origin": "https://evil.example"})
check("POST de otro origen = 403", r.status_code == 403)

con_sesion = staff
con_sesion.post("/login", data={"usuario": "personal", "clave": "yau2026"})
r = con_sesion.post("/cv", data={"perfil": "Perfil unico X",
                                 "cvs": (io.BytesIO(b"Python SQL Flask"), "cv.txt")},
                    content_type="multipart/form-data")
html = r.get_data(as_text=True)
check("CV POST = 200", r.status_code == 200)
check("CV conserva el perfil enviado", "Perfil unico X" in html)
check("CV calcula resultado", "bars rank" in html)
check("CV marca envio para el borrador", 'data-draft-enviado="1"' in html)

print("\n== Reglas de negocio ==")
tid = t["id"]
staff.post(f"/panel/{tid}/estado", data={"estado": "Observado"})
check("Observado exige motivo", fila("SELECT estado FROM tramites WHERE id=?", (tid,))[0] == t["estado"])
staff.post(f"/panel/{tid}/estado", data={"estado": "Observado", "detalle": "Falta el recibo de pago."})
check("Observado con motivo aplicado", fila("SELECT estado FROM tramites WHERE id=?", (tid,))[0] == "Observado")
staff.post(f"/panel/{tid}/estado", data={"estado": "Listo para recojo", "detalle": "Listo."})
check("Cierre aplicado", fila("SELECT estado, closed_at FROM tramites WHERE id=?", (tid,))[0] == "Listo para recojo")
staff.post(f"/panel/{tid}/estado", data={"estado": "Recibido"})
check("No se reabre un cerrado", fila("SELECT estado FROM tramites WHERE id=?", (tid,))[0] == "Listo para recojo")

staff.post("/feedback", data={"codigo": t["codigo"], "dni": "12345678", "puntaje": "9"})
check("Puntaje fuera de rango rechazado", cuenta("SELECT COUNT(*) FROM feedback") == 0)
staff.post("/feedback", data={"codigo": t["codigo"], "dni": "12345678", "puntaje": "5", "comentario": "Bien"})
staff.post("/feedback", data={"codigo": t["codigo"], "dni": "12345678", "puntaje": "4"})
check("Una sola opinion por tramite", cuenta("SELECT COUNT(*) FROM feedback WHERE tramite_id=?", (tid,)) == 1)

print("\n== Limites ==")
appmod._LIMITES.clear()
bruto = app.test_client()
codigos = [bruto.post("/login", data={"usuario": "personal", "clave": "mala"}).status_code for _ in range(6)]
check("Rate limit login = 429", codigos[-1] == 429, codigos)
appmod._LIMITES.clear()
import time as _time  # noqa: E402
viejo = _time.time() - 7200
for i in range(1300):
    appmod._LIMITES[("login", f"10.0.0.{i}")] = [viejo]
with app.test_request_context("/", environ_base={"REMOTE_ADDR": "10.9.9.9"}):
    appmod.limitar("login", 5, 300)
check("Purga elimina IPs viejas", len(appmod._LIMITES) < 200, len(appmod._LIMITES))

print()
print("FALLOS:", fallos if fallos else "ninguno")
sys.exit(1 if fallos else 0)

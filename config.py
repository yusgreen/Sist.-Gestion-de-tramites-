import os
import secrets
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH") or os.path.join(BASE, "tramites.db")
MODELS_DIR = os.getenv("MODELS_DIR") or os.path.join(BASE, "models")

# Zona horaria de atencion: en Linux (Render) ajusta las fechas a hora de Peru.
if not os.getenv("TZ"):
    os.environ["TZ"] = "America/Lima"
if hasattr(time, "tzset"):   # no existe en Windows; alli se usa la hora del sistema
    time.tzset()

# Entorno: Render define RENDER=true; tambien se puede forzar con APP_ENV=production
EN_PRODUCCION = bool(os.getenv("RENDER")) or (os.getenv("APP_ENV") or "").lower() in {"production", "prod"}
TRUST_PROXY = os.getenv("TRUST_PROXY", "1" if EN_PRODUCCION else "0") == "1"


def _clave_secreta():
    """SECRET_KEY del entorno; si falta, se genera una y se guarda junto a la base."""
    clave = os.getenv("SECRET_KEY")
    if clave:
        return clave
    carpeta = os.path.dirname(os.path.abspath(DB_PATH))
    ruta = os.path.join(carpeta, ".secret_key")
    try:
        with open(ruta, encoding="utf-8") as f:
            guardada = f.read().strip()
        if len(guardada) >= 32:
            return guardada
    except OSError:
        pass
    nueva = secrets.token_hex(32)
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(nueva)
    except OSError:
        pass
    return nueva


SECRET_KEY = _clave_secreta()
PANEL_USER = os.getenv("PANEL_USER", "personal")
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "yau2026")   # cambiar en produccion
DNI_SALT = os.getenv("DNI_SALT", "sal-municipal-yau")      # el DNI nunca se guarda en claro

# Notificaciones (opcional). Sin SMTP_HOST, los correos solo se registran en la tabla notificaciones.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", "tramites@municipalidad-yau.gob.pe")

CAPACIDAD_AREA = 20      # expedientes simultaneos que un area atiende sin saturarse
UMBRAL_CRITICO = 0.5     # probabilidad desde la cual un tramite se marca como critico

# Seguridad / limites
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "5"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_TOTAL_UPLOAD_MB = int(os.getenv("MAX_TOTAL_UPLOAD_MB", "15"))
MAX_TOTAL_UPLOAD_BYTES = MAX_TOTAL_UPLOAD_MB * 1024 * 1024
MAX_ARCHIVOS = int(os.getenv("MAX_ARCHIVOS", "8"))
MAX_CVS = int(os.getenv("MAX_CVS", "30"))
MAX_NOMBRE = 120
MAX_EMAIL = 120
MAX_TELEFONO = 20
MAX_TEXTO_MANUAL = 20000
MAX_DETALLE = 500
MAX_PERFIL = 2000
MAX_COMENTARIO = 500
ALLOWED_UPLOAD_EXT = {".txt", ".md", ".csv", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}

# Sesion del personal (en produccion la cookie viaja solo por HTTPS)
_secure = os.getenv("SESSION_COOKIE_SECURE")
SESSION_COOKIE_SECURE = (_secure == "1") if _secure is not None else EN_PRODUCCION
SESSION_HORAS = int(os.getenv("SESSION_HORAS", "8"))

# Limites anti abuso por IP: (maximo de solicitudes, ventana en segundos)
RATE_LOGIN = (5, 300)          # 5 intentos cada 5 minutos
RATE_REGISTRO = (20, 3600)     # 20 registros por hora
RATE_CONSULTA = (60, 60)       # 60 consultas por minuto
RATE_FEEDBACK = (6, 3600)      # 6 opiniones por hora
RATE_API = (40, 60)            # 40 consultas a la API por minuto

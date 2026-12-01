# Sistema de gestión de trámites con Machine Learning – Municipalidad Provincial de Yau

Prototipo funcional (Python + Flask + scikit-learn + SQLite).

## Objetivos cubiertos
| Objetivo | Dónde |
|---|---|
| Digitalizar y clasificar documentos (OCR + texto) | `ocr.py`, `ml.clasificar_documento` (TF-IDF + Regresión Logística) |
| Priorizar trámites críticos | `ml.evaluar_tramites` (Random Forest), panel `/panel` |
| Estimar tiempo de atención | `ml.evaluar_tramites` (Gradient Boosting) |
| Preseleccionar currículos (decisión final humana) | `ml.rankear_cvs`, `/cv` |
| Notificar por correo, SMS/WhatsApp y portal | `notifier.py`, tabla `notificaciones` |
| Protección de datos y transparencia | consentimiento obligatorio, DNI con hash + sal, acceso por código + DNI, panel con login, tabla `auditoria` |

## Ejecución
```bash
pip install -r requirements.txt
python seed.py          # opcional: 30 trámites de ejemplo
python app.py           # http://127.0.0.1:5000
```
En un servidor Linux (o Render) se arranca con:
```bash
gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120
```
Los modelos se entrenan automáticamente la primera vez (o con `python -c "import ml; print(ml.entrenar())"`).
Personal: usuario `personal`, clave `yau2026` (cámbialos con variables de entorno `PANEL_USER`, `PANEL_PASSWORD`, `SECRET_KEY`, `DNI_SALT`).

## Despliegue en Render
El repositorio incluye `render.yaml` (blueprint) y `.python-version` (3.12.8, la versión con la que se entrenaron los modelos).

1. Sube el proyecto a GitHub y en Render elige **New → Blueprint** (detecta `render.yaml`). Si prefieres crearlo a mano, usa:
   - **Build command:** `pip install -r requirements.txt`
   - **Start command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120`
   - **Health check path:** `/healthz`
2. Variables de entorno:

   | Variable | Valor |
   |---|---|
   | `SECRET_KEY` | el blueprint la genera (`generateValue`); si no, una cadena larga y aleatoria |
   | `PANEL_USER` / `PANEL_PASSWORD` | credenciales reales del personal (no dejes `yau2026`) |
   | `DNI_SALT` | cadena secreta propia; **no la cambies** después (rompe las consultas por DNI) |
   | `SESSION_COOKIE_SECURE` | `1` (HTTPS) |
   | `DB_PATH` | solo si montas disco persistente, p. ej. `/var/data/tramites.db` |

3. Render define `RENDER=true`: la app confía en `X-Forwarded-For`/`X-Forwarded-Proto` (IP real para los límites y cookies `Secure`), y la cookie de sesión es segura por defecto.
4. **Persistencia:** en el plan gratuito el disco es efímero y `tramites.db` se reinicia en cada despliegue o reinicio. Para conservar trámites: plan con **disco persistente**, montarlo (p. ej. `/var/data`) y definir `DB_PATH=/var/data/tramites.db` (el bloque está comentado en `render.yaml`).
5. Datos de demostración en el servidor (opcional): abre la Shell de Render y ejecuta `python seed.py`.
6. Comprobaciones tras el primer despliegue: `https://TU-APP.onrender.com/healthz` debe responder `{"estado":"ok"}`; `/login` debe entrar con tus credenciales; un registro de prueba debe aparecer en `/consulta`.

Advertencias:
- Usa **1 worker**: los límites por IP y los modelos viven en memoria del proceso. Para varios workers necesitas Redis y precarga de modelos.
- Las **fotos** de documentos requieren Tesseract, que no viene en el entorno Python de Render. Sin él la app solo acepta `.txt/.md/.csv` y lo indica en pantalla (los `.txt` funcionan igual). Para habilitar fotos, despliega con Docker e instala `tesseract-ocr` y `tesseract-ocr-spa`.
- Revisa el log del servidor: la app avisa si quedó la clave de ejemplo del panel o el `DNI_SALT` por defecto.

## Pantallas
`/` registrar trámite · `/consulta` estado con código + DNI · `/login` · `/panel` cola priorizada · `/cv` currículos · `/metricas` indicadores y métricas de modelos · `/api/tramites/<codigo>?dni=` estado en JSON.

## Notas
- Los datos de entrenamiento son sintéticos (`data_gen.py`). En producción se reemplazan por el historial real digitalizado.
- Los plazos por trámite (`data_gen.TIPOS`) son referenciales; ajústalos a los del TUPA de la municipalidad.
- Correo real: define `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`. SMS/WhatsApp: conecta tu proveedor en `notifier._enviar_mensajeria`.
- OCR de imágenes: `pip install pytesseract pillow` e instalar Tesseract con idioma español. Si falta, la app detecta que no hay OCR y solo muestra las extensiones que puede leer.
- Escalar: con varios usuarios reales, cambiar SQLite por PostgreSQL/MySQL (Render ofrece PostgreSQL gestionado) y desplegar con Docker/gunicorn.

## Pruebas
```bash
python tests/smoke.py
```
Más de 60 comprobaciones de backend con una base temporal (no toca tus datos): validaciones del registro, subidas y límites, 413, comportamiento sin OCR, redirección abierta, CSRF, transiciones de estado, opiniones, API, límites por IP y purga de memoria. Devuelve código 0 si todo pasa; conviene ejecutarlo antes de cada despliegue.

## Seguridad y limites
- Subida de archivos: hasta 8 archivos, 5 MB por archivo y 15 MB por envío (configurable con `MAX_ARCHIVOS`, `MAX_UPLOAD_MB`, `MAX_TOTAL_UPLOAD_MB`); extensiones permitidas en `config.ALLOWED_UPLOAD_EXT`.
- Formularios con limites de longitud por campo y validacion de DNI, correo y celular (ver `config.py`).
- Límites por IP: login 5 intentos / 5 min, registro 20 / hora, consulta 60 / min, opiniones 6 / hora y API 40 / min (`config.RATE_*`). Se reinician al reiniciar el proceso; para varias instancias usa Redis. Detrás de un proxy (Render) se toma la IP real de `X-Forwarded-For`.
- CSRF: las peticiones POST/PUT/PATCH/DELETE deben venir del mismo origen (`Origin`/`Referer`) y la cookie de sesión es `HttpOnly` + `SameSite=Lax`. En producción la cookie es `Secure` por defecto; `SESSION_COOKIE_SECURE=0` la desactiva solo si sirves por HTTP.
- `SECRET_KEY`: se toma del entorno; si falta, se genera una y se guarda en `.secret_key` junto a la base (no se versiona). Cambiarla cierra todas las sesiones del personal.
- Cabeceras de seguridad (CSP sin scripts inline, X-Frame-Options, HSTS en HTTPS, no-store en datos personales).
- `/healthz` responde el estado de la base para el chequeo de salud de Render, sin sesión ni datos personales.
- Contraseña del panel comparada en tiempo constante (`hmac.compare_digest`) y sesión renovada al iniciar.
- Registro de trámites con código único y reintento; transiciones de estado validadas y auditadas; una opinión por trámite.
- SQLite en modo WAL con índices y `busy_timeout` para evitar bloqueos; las consultas SQL usan parámetros (sin concatenar entrada del usuario).
- OCR con límites de texto, tamaño de imagen y manejo de errores; los modelos se cargan una sola vez con bloqueo.
- Currículos: hasta 30 archivos por envío (`MAX_CVS`), 5 MB cada uno, solo `.txt`, `.md` y `.csv`.

## Borradores en el navegador
- Si subes archivos o escribes en el formulario de registro (`/`) o en Currículos (`/cv`) y cambias de módulo, recargas o cierras la pestaña, al volver se recuperan los textos y los archivos adjuntos (se guardan en IndexedDB del propio navegador, `static/draft.js`).
- El borrador se borra al enviar el formulario con éxito, al pulsar «Empezar de nuevo» o automáticamente a las 24 horas. Nunca se envía nada hasta que confirmes el envío.
- El formulario de registro recuerda también el paso en el que estabas; el consentimiento de datos personales siempre se debe marcar de nuevo.

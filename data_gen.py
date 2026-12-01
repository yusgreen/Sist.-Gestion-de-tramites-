"""Datos sinteticos para entrenar el prototipo.
En produccion se reemplazan por el historial real digitalizado de la municipalidad."""
import numpy as np
import pandas as pd

# plazo_legal (dias, referencial y configurable), dias base de atencion, documentos requeridos
TIPOS = {
    "Licencia de funcionamiento":  {"plazo": 15, "base": 9,  "docs": ["solicitud", "copia_dni", "recibo_pago", "declaracion_jurada"]},
    "Licencia de edificacion":     {"plazo": 30, "base": 22, "docs": ["solicitud", "copia_dni", "recibo_pago", "plano", "titulo_propiedad"]},
    "Certificado de zonificacion": {"plazo": 10, "base": 7,  "docs": ["solicitud", "copia_dni", "recibo_pago", "plano"]},
    "Fraccionamiento de arbitrios":{"plazo": 8,  "base": 4,  "docs": ["solicitud", "copia_dni", "titulo_propiedad"]},
    "Constancia de posesion":      {"plazo": 20, "base": 14, "docs": ["solicitud", "copia_dni", "declaracion_jurada", "plano"]},
    "Constancia de no adeudo":     {"plazo": 5,  "base": 2,  "docs": ["solicitud", "copia_dni", "recibo_pago"]},
}

DOC_NOMBRES = {
    "solicitud": "Solicitud", "copia_dni": "Copia de DNI", "recibo_pago": "Recibo de pago",
    "plano": "Plano de ubicación", "declaracion_jurada": "Declaración jurada",
    "titulo_propiedad": "Título de propiedad",
}

LABEL_TIPO = {
    "Licencia de funcionamiento": "Licencia de funcionamiento",
    "Licencia de edificacion": "Licencia de edificación",
    "Certificado de zonificacion": "Certificado de zonificación",
    "Fraccionamiento de arbitrios": "Fraccionamiento de arbitrios",
    "Constancia de posesion": "Constancia de posesión",
    "Constancia de no adeudo": "Constancia de no adeudo",
}

VOCAB = {
    "solicitud": "solicito senor alcalde municipalidad provincial yau tramite atender presente peticion expediente respetuosamente".split(),
    "copia_dni": "documento nacional identidad dni apellidos nombres nacimiento registro identificacion reniec sexo estado civil".split(),
    "recibo_pago": "recibo pago tesoreria monto soles cancelado caja derecho comprobante voucher importe operacion".split(),
    "plano": "plano ubicacion lote manzana escala area perimetro linderos metros cuadrados arquitectura ingeniero cota".split(),
    "declaracion_jurada": "declaro juramento declaracion jurada veracidad firmo verdadero penal responsabilidad datos consignados".split(),
    "titulo_propiedad": "titulo propiedad inscrito registros publicos partida electronica propietario predio sunarp escritura".split(),
}
RUIDO = "de la el en y a por con para que se los las un una del municipalidad fecha firma".split()


def texto_documento(clase, rng):
    palabras = list(rng.choice(VOCAB[clase], size=rng.integers(7, 13)))
    palabras += list(rng.choice(RUIDO, size=rng.integers(3, 8)))
    rng.shuffle(palabras)
    return " ".join(palabras)


def generar_documentos(n_por_clase=250, seed=1):
    rng = np.random.default_rng(seed)
    filas = [(texto_documento(c, rng), c) for c in VOCAB for _ in range(n_por_clase)]
    return pd.DataFrame(filas, columns=["texto", "clase"])


def generar_tramites(n=4000, seed=2):
    rng = np.random.default_rng(seed)
    tipos = list(TIPOS)
    df = pd.DataFrame({
        "tipo": rng.choice(tipos, size=n),
        "dias_transcurridos": rng.integers(0, 40, size=n),
        "num_derivaciones": rng.integers(0, 6, size=n),
        "docs_faltantes": rng.choice([0, 1, 2], size=n, p=[0.7, 0.2, 0.1]),
        "carga_area": np.round(rng.uniform(0.1, 1.5, size=n), 2),
    })
    df["plazo"] = df["tipo"].map(lambda t: TIPOS[t]["plazo"])
    base = df["tipo"].map(lambda t: TIPOS[t]["base"])
    df["dias_totales"] = np.round(
        base * (1 + 0.6 * df["carga_area"]) + 1.5 * df["num_derivaciones"]
        + 2.0 * df["docs_faltantes"] + rng.normal(0, 1.5, size=n)
    ).clip(1)
    ratio = df["dias_transcurridos"] / df["plazo"]
    critico = (ratio > 0.7) | ((ratio > 0.45) & (df["carga_area"] > 0.9)) | ((ratio > 0.4) & (df["num_derivaciones"] >= 4))
    ruido = rng.random(n) < 0.05                      # 5 % de etiquetas con ruido, como en datos reales
    df["critico"] = (critico ^ ruido).astype(int)
    return df


def generar_cvs():
    perfil = ("Analista de sistemas para la municipalidad: Python, SQL, bases de datos, "
              "desarrollo web, soporte tecnico, gestion documental y atencion al ciudadano")
    cvs = {
        "Postulante 01": "Tecnico en computacion con Python, SQL y desarrollo web. Soporte tecnico en entidad publica y gestion documental.",
        "Postulante 02": "Contador con experiencia en tesoreria, planillas y presupuesto municipal. Excel avanzado.",
        "Postulante 03": "Ingeniero de sistemas: bases de datos SQL, Python, Flask, atencion al ciudadano y soporte tecnico.",
        "Postulante 04": "Secretaria ejecutiva con gestion documental, archivo, mesa de partes y atencion al publico.",
        "Postulante 05": "Diseno grafico, fotografia y redes sociales para campanas institucionales.",
    }
    return perfil, cvs

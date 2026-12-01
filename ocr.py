"""Extraccion de texto de los documentos del tramite (OCR opcional)."""
import io

MAX_TEXTO = 50000
MAX_PIXELES = 40_000_000
EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


def _detectar_ocr():
    """True solo si estan las librerias y el binario de Tesseract."""
    try:
        import pytesseract
        from PIL import Image  # noqa: F401
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


DISPONIBLE = _detectar_ocr()


def extraer_texto(archivo):
    """Devuelve texto acotado; ante cualquier fallo (OCR ausente, imagen corrupta) devuelve ''."""
    try:
        nombre = (archivo.filename or "").lower()
        datos = archivo.read()
        if not datos:
            return ""
        if nombre.endswith((".txt", ".md", ".csv")):
            return datos.decode("utf-8", errors="ignore")[:MAX_TEXTO]
        if DISPONIBLE and nombre.endswith(EXT_IMAGEN):
            import pytesseract
            from PIL import Image
            # Evita bombas de descompresion y limita el trabajo del OCR
            Image.MAX_IMAGE_PIXELS = MAX_PIXELES
            with Image.open(io.BytesIO(datos)) as img:
                img.thumbnail((2200, 2200))
                texto = pytesseract.image_to_string(img, lang="spa")
            return (texto or "")[:MAX_TEXTO]
    except Exception:
        return ""
    return ""

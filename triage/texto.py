"""Utilidades de texto: normalización sin tildes y búsqueda de frases."""
import re
import unicodedata


def normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, conservando la ñ como n. Mantiene la puntuación."""
    if not texto:
        return ""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


def contiene(texto_norm: str, frase: str) -> bool:
    """Coincidencia de frase completa (con límites de palabra) sobre texto ya normalizado."""
    frase = normalizar(frase)
    patron = r"(?<![a-z0-9])" + re.escape(frase) + r"(?![a-z0-9])"
    return re.search(patron, texto_norm) is not None


def coincidencias(texto_norm: str, frases) -> list:
    return [f for f in frases if contiene(texto_norm, f)]


def dominio(remitente: str) -> str:
    m = re.search(r"@([\w.-]+)", remitente or "")
    return m.group(1).lower() if m else ""

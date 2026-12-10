import re
import unicodedata


def normalizar(texto):
    if not texto:
        return ""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


def contiene(texto_norm, frase):
    frase = normalizar(frase)
    patron = r"(?<![a-z0-9])" + re.escape(frase) + r"(?![a-z0-9])"
    return re.search(patron, texto_norm) is not None


def coincidencias(texto_norm, frases):
    return [f for f in frases if contiene(texto_norm, f)]


def dominio(remitente):
    m = re.search(r"@([\w.-]+)", remitente or "")
    return m.group(1).lower() if m else ""

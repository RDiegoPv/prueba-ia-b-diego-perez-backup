"""Extracción de fechas límite en español e inglés, incluidas las "suaves".

Solo se toma como fecha límite una fecha que tenga una pista de plazo cerca
("a más tardar", "plazo", "vence", "entra en vigor"...). Así una invitación a un
almuerzo o una fecha histórica no se confunde con un vencimiento.
Si hay varias fechas límite se usa la MÁS TEMPRANA (preferimos subir prioridad).
"""
import datetime as dt
import re

from .texto import normalizar

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
DIAS = {
    "lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
}
NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "quince": 15, "veinte": 20, "treinta": 30}

# Pistas de plazo que deben aparecer antes de la fecha (ventana de ~50 caracteres)
PISTAS = re.compile(
    r"(a mas tardar|antes del?|plazo|vence|vencimiento|fecha limite|limite|hasta el|"
    r"deadline|due|no later than|by|entra en vigor|vigente desde|vigencia|effective|"
    r"a partir del?|aplican? desde|debe[n]? (aplicarse|completarse|enviarse|entregarse|responderse)|"
    r"confirmarse|en las proximas|respuesta|responder|para el|necesita[n]?|necesitamos|requerimos|"
    r"a mas tardar|we need|reply)"
)

MES_RE = "|".join(sorted(MESES, key=len, reverse=True))
DIA_RE = "|".join(sorted(DIAS, key=len, reverse=True))
NUM_RE = r"\d+|" + "|".join(sorted(NUMEROS, key=len, reverse=True))


def _anio_probable(ref: dt.date, mes: int, dia: int):
    try:
        f = dt.date(ref.year, mes, dia)
    except ValueError:
        return None
    if f < ref - dt.timedelta(days=180):  # "15 de enero" dicho en diciembre = año siguiente
        f = f.replace(year=ref.year + 1)
    return f


def _sumar_habiles(desde: dt.date, n: int) -> dt.date:
    f = desde
    while n > 0:
        f += dt.timedelta(days=1)
        if f.weekday() < 5:
            n -= 1
    return f


def _num(txt: str) -> int:
    return int(txt) if txt.isdigit() else NUMEROS.get(txt, 0)


def _candidatos(t: str, ref: dt.date):
    """Devuelve (fecha, inicio, fin, autocontenida). autocontenida=True si la expresión ya es un plazo."""
    out = []

    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        try:
            out.append((dt.date(int(m[1]), int(m[2]), int(m[3])), m.start(), m.end(), False))
        except ValueError:
            pass

    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t):
        d, mes = int(m[1]), int(m[2])
        try:
            if m[3]:
                y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                f = dt.date(y, mes, d)
            else:
                f = _anio_probable(ref, mes, d)
            if f:
                out.append((f, m.start(), m.end(), False))
        except ValueError:
            pass

    for m in re.finditer(rf"\b(\d{{1,2}}) de ({MES_RE})(?: de(?:l)? (\d{{4}}))?", t):
        d, mes = int(m[1]), MESES[m[2]]
        try:
            f = dt.date(int(m[3]), mes, d) if m[3] else _anio_probable(ref, mes, d)
        except ValueError:
            f = None
        if f:
            out.append((f, m.start(), m.end(), False))

    for m in re.finditer(rf"\b({MES_RE}) (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?", t):
        d, mes = int(m[2]), MESES[m[1]]
        try:
            f = dt.date(int(m[3]), mes, d) if m[3] else _anio_probable(ref, mes, d)
        except ValueError:
            f = None
        if f:
            out.append((f, m.start(), m.end(), False))

    # "el viernes", "este viernes", "next friday" (si no viene ya con número de día)
    for m in re.finditer(rf"\b(?:el |este |proximo |next |this )?({DIA_RE})\b(?! \d)", t):
        delta = (DIAS[m[1]] - ref.weekday()) % 7
        if "proximo" in m[0] or "next" in m[0]:
            delta = delta or 7
        out.append((ref + dt.timedelta(days=delta), m.start(), m.end(), False))

    for m in re.finditer(r"\b(hoy|today|end of day|eod)\b", t):
        out.append((ref, m.start(), m.end(), False))
    for m in re.finditer(r"\b(pasado manana|manana|tomorrow)\b", t):
        dias = 2 if m[1] == "pasado manana" else 1
        out.append((ref + dt.timedelta(days=dias), m.start(), m.end(), False))

    for m in re.finditer(rf"\b(?:en|dentro de|within|in)? ?({NUM_RE}) (dias|days|horas|hours)( habiles| business)?", t):
        n = _num(m[1])
        if n <= 0:
            continue
        if m[2] in ("horas", "hours"):
            f = ref + dt.timedelta(days=max(0, (n - 1) // 24))
        elif m[3]:
            f = _sumar_habiles(ref, n)
        else:
            f = ref + dt.timedelta(days=n)
        out.append((f, m.start(), m.end(), False))

    viernes = ref + dt.timedelta(days=(4 - ref.weekday()) % 7)
    for m in re.finditer(r"(antes de que termine la semana|antes del fin de semana|end of (the )?week|"
                         r"fin de (esta )?semana|esta semana)", t):
        out.append((viernes, m.start(), m.end(), True))

    siguiente_mes = dt.date(ref.year + (ref.month // 12), ref.month % 12 + 1, 1)
    fin_mes = siguiente_mes - dt.timedelta(days=1)
    for m in re.finditer(r"(antes de que termine el mes|fin de mes|final de mes|end of (the )?month)", t):
        out.append((fin_mes, m.start(), m.end(), True))

    lunes_sig = ref + dt.timedelta(days=(7 - ref.weekday()) or 7)
    for m in re.finditer(r"(la proxima semana|la semana entrante|next week)", t):
        out.append((lunes_sig, m.start(), m.end(), False))

    return out


def extraer_fecha_limite(texto: str, ref: dt.date):
    """Devuelve (fecha_limite | None, evidencia | None)."""
    t = normalizar(texto)
    elegidas = []
    for fecha, ini, fin, auto in _candidatos(t, ref):
        ventana = t[max(0, ini - 55):ini]
        if auto or PISTAS.search(ventana) or PISTAS.search(t[ini:fin]):
            evidencia = t[max(0, ini - 40):fin].strip()
            elegidas.append((fecha, evidencia))
    if not elegidas:
        return None, None
    elegidas.sort(key=lambda x: x[0])
    return elegidas[0]

import datetime as dt
import re

from .texto import normalizar

NOMBRE_PRIORIDAD = {
    "P1": "Atender hoy",
    "P2": "Atender esta semana",
    "P3": "Atender cuando se pueda",
    "P4": "Solo para enterarse",
}

NOMBRE_CATEGORIA = {
    "alerta_marca": "Alerta de Visa o Mastercard",
    "mandato_boletin": "Norma o aviso de Visa o Mastercard",
    "solicitud_comercio": "Pedido o queja de un comercio",
    "facturacion_fees": "Facturas, cobros y tarifas",
    "legal_compliance": "Tema legal o de una autoridad",
    "incidente_tecnico": "Falla técnica",
    "seguridad": "Seguridad (posible engaño)",
    "interno_reunion": "Tema interno o reunión",
    "ruido": "Publicidad o aviso automático",
}

NOMBRE_BANDERA = {
    "confidential": "Confidencial",
    "suspicious": "Posible estafa",
    "prompt_injection": "Trae una orden escondida",
    "verify_before_acting": "Verificar antes de actuar",
    "resolved": "Ya resuelto",
    "duplicate": "Correo repetido",
}

EQUIPO_SIMPLE = {
    "Schemes": "el equipo que habla con Visa y Mastercard",
    "Riesgos": "el equipo que cuida que no haya fraude",
    "Operaciones": "el equipo que hace que el dinero llegue a los comercios",
    "Tecnología": "el equipo de sistemas",
    "Legal": "los abogados de la empresa",
    "Finanzas-Pricing": "el equipo de cobros, facturas y tarifas",
    "Comercial": "el equipo que atiende a los comercios",
    "SecOps": "el equipo de seguridad informática",
    "Dirección": "la jefatura",
    "Ninguno": "nadie, se puede archivar",
}

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def oraciones(texto):
    return [o.strip() for o in re.split(r"(?<=[.!?])\s+|\n+", texto or "") if o.strip()]


def recortar(oracion, max_palabras=25):
    palabras = oracion.split()
    return " ".join(palabras[:max_palabras]) + ("..." if len(palabras) > max_palabras else "")


def citar(asunto, cuerpo, frases):
    frases = [normalizar(f) for f in frases if f]
    for o in [asunto] + oraciones(cuerpo):
        on = normalizar(o)
        if any(f and f in on for f in frases):
            return recortar(o)
    return None


def fecha_larga(iso):
    if not iso:
        return ""
    f = dt.date.fromisoformat(iso) if isinstance(iso, str) else iso
    return f"{f.day} de {MESES[f.month - 1]} de {f.year}"


def dias_restantes(iso, ref):
    return (dt.date.fromisoformat(iso) - ref).days if iso else None


def explicacion_simple(t, ref):
    s = t.get("_senales", {})
    flags = set(t["flags"])
    partes = []

    if "duplicate" in flags:
        partes.append(f"Es una copia del correo {t['duplicate_of']}. Ya se atiende allá, así que este no suma trabajo.")
    if "resolved" in flags:
        partes.append("Este problema ya se arregló: este es el último mensaje de la conversación y dice que todo volvió a la normalidad.")
    elif t.get("_hilo_resuelto"):
        partes.append("Este correo avisó de un problema que ya se arregló: un mensaje posterior de la misma conversación dice que todo volvió a la normalidad.")
    if "prompt_injection" in flags:
        partes.append("El correo trae una orden escondida para engañar a la herramienta. No se le hizo caso.")
    if "suspicious" in flags:
        partes.append("Parece una estafa: alguien que se hace pasar por otro para robar datos o dinero. "
                      "No hagas clic ni envíes nada; primero que lo revise el equipo de seguridad.")
    if "confidential" in flags:
        partes.append("Es confidencial: solo lo ve el equipo responsable y no se envía a la inteligencia artificial.")

    if t["category"] == "ruido":
        partes.append("Es publicidad o un aviso automático. No hay que hacer nada.")
    elif t["category"] == "interno_reunion":
        partes.append("Es un tema interno, como una reunión o una invitación. No es trabajo urgente"
                      + (", aunque el asunto diga URGENTE." if s.get("grita_urgente") else "."))

    if s.get("incidente_activo") and not t.get("_hilo_resuelto"):
        partes.append("Algo del sistema está fallando en este momento.")
    if t["deadline"] and t["category"] not in ("ruido", "interno_reunion") and not flags & {"suspicious", "prompt_injection"}:
        dias = dias_restantes(t["deadline"], ref)
        if dias < 0:
            cuando = f"ya pasó: era el {fecha_larga(t['deadline'])}"
        elif dias == 0:
            cuando = "es hoy"
        elif dias == 1:
            cuando = f"es mañana, {fecha_larga(t['deadline'])}"
        else:
            cuando = f"es el {fecha_larga(t['deadline'])} (faltan {dias} días)"
        partes.append(f"La fecha límite {cuando}.")
    if s.get("riesgo_negocio"):
        partes.append("Un cliente dice que se puede ir si no lo ayudamos.")
    if t["escalate_to_direction"]:
        partes.append("La jefatura debe enterarse porque habla de multas, sanciones o tarifas.")

    quien = EQUIPO_SIMPLE.get(t["owner_team"], t["owner_team"])
    partes.append(f"Le corresponde a {t['owner_team']}, {quien}.")
    return f"{NOMBRE_PRIORIDAD[t['priority']]}. " + " ".join(partes)

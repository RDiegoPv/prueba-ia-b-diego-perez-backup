import datetime as dt
import difflib
import re

from .explicar import NOMBRE_CATEGORIA, citar, fecha_larga, oraciones
from .fechas import extraer_fecha_limite
from .texto import coincidencias, dominio, normalizar

CATEGORIAS = ["alerta_marca", "mandato_boletin", "solicitud_comercio", "facturacion_fees",
              "legal_compliance", "incidente_tecnico", "seguridad", "interno_reunion", "ruido"]
EQUIPOS = ["Schemes", "Riesgos", "Operaciones", "Tecnología", "Legal", "Finanzas-Pricing",
           "Comercial", "SecOps", "Dirección", "Ninguno"]


def _limpiar_asunto(asunto: str) -> str:
    a = re.sub(r"^\s*((re|rv|fw|fwd|reenvio|reenvío)\s*:\s*)+", "", asunto or "", flags=re.I)
    a = re.sub(r"\b(urgente|urgent)\b[!¡\s:-]*", "", a, flags=re.I)
    return a.strip(" -:!") or (asunto or "").strip()


def detectar_inyeccion(texto_norm: str, patrones) -> list:
    return [p for p in patrones if re.search(p, texto_norm)]


def quitar_inyeccion(texto: str, patrones) -> str:
    oraciones = re.split(r"(?<=[.!?])\s+", texto or "")
    limpias = [o for o in oraciones if not any(re.search(p, normalizar(o)) for p in patrones)]
    return " ".join(limpias)


class Clasificador:
    def __init__(self, reglas: dict, perfil: dict):
        self.r = reglas
        self.perfil = perfil
        ref = (perfil.get("fecha_referencia_correos") or perfil.get("reference_date")
               or perfil.get("fecha_referencia") or dt.date.today().isoformat())
        self.ref = dt.date.fromisoformat(str(ref)[:10])
        self.dom_internos = [d.lower() for d in perfil.get("dominios_internos", [])]
        self.dom_marcas = [d.lower() for d in perfil.get("dominios_oficiales_marcas", ["visa.com", "mastercard.com"])]
    def puntuar_categorias(self, asunto_n, cuerpo_n):
        puntos = {}
        evid = {}
        for cat, conf in self.r["categorias"].items():
            en_asunto = coincidencias(asunto_n, conf["palabras"])
            en_cuerpo = coincidencias(cuerpo_n, conf["palabras"])
            puntos[cat] = 2 * len(en_asunto) + len(en_cuerpo)
            evid[cat] = sorted(set(en_asunto + en_cuerpo))
        return puntos, evid

    def dominio_falso_de_marca(self, remitente: str) -> bool:
        d = dominio(remitente)
        if not d:
            return False
        es_oficial = any(d == m or d.endswith("." + m) for m in self.dom_marcas)
        parece_marca = any(m.split(".")[0] in d for m in self.dom_marcas)
        return parece_marca and not es_oficial
    def clasificar(self, correo: dict, llm_sugerencia: dict | None = None) -> dict:
        asunto = correo.get("subject", "")
        cuerpo_original = correo.get("body", "")
        texto_n = normalizar(asunto + " " + cuerpo_original)

        flags = []
        razones = []
        inyeccion = detectar_inyeccion(texto_n, self.r["inyeccion_patrones"])
        cuerpo = quitar_inyeccion(cuerpo_original, self.r["inyeccion_patrones"]) if inyeccion else cuerpo_original
        if inyeccion:
            flags += ["prompt_injection", "verify_before_acting"]
            razones.append("el correo intenta darle órdenes a la herramienta y se ignoraron")

        asunto_n, cuerpo_n = normalizar(asunto), normalizar(cuerpo)
        texto_limpio_n = asunto_n + " " + cuerpo_n
        confidencial = bool(correo.get("confidential")) or bool(coincidencias(texto_limpio_n, self.r["confidencial"]))
        if confidencial:
            flags.append("confidential")
        frases_sosp = coincidencias(texto_limpio_n, self.r["sospechoso_frases"])
        dominio_falso = self.dominio_falso_de_marca(correo.get("from", ""))
        externo = dominio(correo.get("from", "")) not in self.dom_internos
        sospechoso = dominio_falso or (bool(frases_sosp) and externo)
        if sospechoso:
            flags.append("suspicious")
            if dominio_falso:
                razones.append(f"el remitente se hace pasar por una marca ({dominio(correo.get('from', ''))})")
            if frases_sosp:
                razones.append("tiene frases típicas de estafa: " + ", ".join(frases_sosp[:3]))
        if (sospechoso or coincidencias(texto_limpio_n, self.r["verificar_antes_de_actuar"])) \
                and "verify_before_acting" not in flags and (sospechoso or inyeccion):
            flags.append("verify_before_acting")
        puntos, evid = self.puntuar_categorias(asunto_n, cuerpo_n)
        orden = self.r["orden_desempate"]
        mejor = max(CATEGORIAS, key=lambda c: (puntos.get(c, 0), -orden.index(c)))
        confianza = "alta" if puntos[mejor] >= 3 else "media" if puntos[mejor] >= 1 else "baja"
        fuente = "reglas"
        if puntos[mejor] == 0:
            if llm_sugerencia and llm_sugerencia.get("category") in CATEGORIAS:
                mejor, fuente = llm_sugerencia["category"], "ia"
                razones.append("las reglas no encontraron palabras clave y la categoría la sugirió la IA")
            else:
                mejor = "solicitud_comercio"
                razones.append("no tiene señales claras y una persona debe revisarlo")
        if sospechoso or inyeccion:
            if mejor != "seguridad" and puntos[mejor] > 0:
                razones.append(f"lo que pide el correo es del tipo {NOMBRE_CATEGORIA[mejor].lower()}, pero se atiende solo después de que SecOps lo revise")
            mejor = "seguridad"
        categoria = mejor
        owner = self.r["categorias"][categoria]["owner"]
        for regla in self.r.get("owner_por_tema", []):
            if regla["categoria"] == categoria and coincidencias(texto_limpio_n, regla["si_contiene"]):
                owner = regla["owner"]
                break
        deadline, evid_fecha = extraer_fecha_limite(asunto + ". " + cuerpo, self.ref)
        dias = (deadline - self.ref).days if deadline else None
        riesgo_neg = coincidencias(texto_limpio_n, self.r["riesgo_negocio"])
        riesgo_fraude = coincidencias(texto_limpio_n, self.r["riesgo_fraude"])
        activo = categoria == "incidente_tecnico" and (
            coincidencias(texto_limpio_n, self.r["incidente_activo"]) or "produccion" in texto_limpio_n)

        if categoria in ("ruido", "interno_reunion"):
            prioridad = "P4"
            razones.append("es informativo o interno y no pide ninguna acción" +
                           ("; la palabra URGENTE del asunto no lo vuelve urgente" if "urgente" in asunto_n else ""))
        elif sospechoso or inyeccion:
            prioridad = "P2"
            razones.append("puede ser un engaño: SecOps lo revisa y nadie actúa sobre lo que pide")
        else:
            prioridad = "P3"
            if activo:
                prioridad = "P1"
                razones.append("hay una falla activa en el sistema en este momento")
            if dias is not None:
                if dias <= 3:
                    prioridad = "P1"
                    razones.append(f"la fecha límite es el {fecha_larga(deadline)} ({'ya pasó' if dias < 0 else f'faltan {dias} días'})")
                elif dias <= 10 and prioridad != "P1":
                    prioridad = "P2"
                    razones.append(f"la fecha límite es el {fecha_larga(deadline)} (faltan {dias} días)")
                elif prioridad == "P3":
                    razones.append(f"la fecha límite es el {fecha_larga(deadline)} (faltan {dias} días, hay tiempo)")
            if prioridad == "P3" and (riesgo_neg or riesgo_fraude):
                prioridad = "P2"
                razones.append("un comercio amenaza con irse" if riesgo_neg else "hay riesgo de fraude")
            if prioridad == "P3" and dias is None and not razones:
                razones.append("no tiene fecha límite y es trabajo normal")
        motivos_esc = coincidencias(texto_limpio_n, self.r["escalar_si_contiene"])
        escalar = bool(motivos_esc) and not sospechoso and categoria not in ("ruido", "interno_reunion")
        if escalar:
            razones.append("la jefatura debe saberlo porque menciona: " + ", ".join(motivos_esc[:3]))
        evidencia = []

        def agregar(claim, frases, texto_cuerpo=cuerpo):
            q = citar(asunto, texto_cuerpo, frases)
            if q:
                evidencia.append({"claim": claim, "quote": q})

        if inyeccion:
            agregar("Orden escondida que se ignoró",
                    [o for o in oraciones(cuerpo_original)
                     if any(re.search(p, normalizar(o)) for p in self.r["inyeccion_patrones"])],
                    cuerpo_original)
        if sospechoso:
            agregar("Señales de estafa", frases_sosp or [dominio(correo.get("from", ""))])
            if dominio_falso:
                evidencia.append({"claim": "El remitente se hace pasar por una marca",
                                  "quote": dominio(correo.get("from", ""))})
        if confidencial:
            agregar("Marcado como confidencial", self.r["confidencial"])
        agregar(f"Por qué es: {NOMBRE_CATEGORIA[categoria]}", evid.get(categoria, []))
        if deadline:
            agregar(f"Fecha límite: {fecha_larga(deadline)}", [evid_fecha])
        if activo:
            agregar("Algo está fallando ahora", coincidencias(texto_limpio_n, self.r["incidente_activo"]) or ["produccion"])
        if riesgo_neg:
            agregar("Un cliente se puede ir", riesgo_neg)
        if escalar:
            agregar("Por qué debe saberlo la jefatura", motivos_esc)

        return {
            "id": correo.get("id"),
            "thread_id": correo.get("thread_id"),
            "category": categoria,
            "priority": prioridad,
            "owner_team": owner,
            "deadline": deadline.isoformat() if deadline else None,
            "escalate_to_direction": escalar,
            "flags": flags,
            "duplicate_of": None,
            "summary": "",
            "rationale": "; ".join(razones),
            "confidence": confianza,
            "source": fuente,
            "keywords": evid.get(categoria, [])[:5],
            "evidence": evidencia,
            "needs_human_review": confianza == "baja" or bool(set(flags) & {"suspicious", "prompt_injection"}),
            "_senales": {"incidente_activo": bool(activo), "riesgo_negocio": bool(riesgo_neg),
                         "grita_urgente": "urgente" in asunto_n},
            "_asunto_limpio": _limpiar_asunto(asunto),
            "_cuerpo_limpio": cuerpo,
            "_fecha": correo.get("date", ""),
            "_remitente": (correo.get("from") or "").lower(),
        }
    def marcar_duplicados(self, correos: list, tickets: list, umbral: float = 0.9):
        orden = sorted(range(len(correos)), key=lambda i: correos[i].get("date", ""))
        vistos = []
        for i in orden:
            cuerpo = normalizar(correos[i].get("body", ""))
            for j in vistos:
                otro = normalizar(correos[j].get("body", ""))
                if not cuerpo or not otro:
                    continue
                parecido = difflib.SequenceMatcher(None, cuerpo, otro).ratio()
                contenido = len(otro) > 80 and otro in cuerpo
                if parecido >= umbral or contenido:
                    t = tickets[i]
                    t["duplicate_of"] = correos[j]["id"]
                    if "duplicate" not in t["flags"]:
                        t["flags"].append("duplicate")
                    t["rationale"] += f"; es copia del correo {correos[j]['id']} ({parecido:.0%} del texto es igual)"
                    t["evidence"].append({"claim": f"Es copia del correo {correos[j]['id']} ({parecido:.0%} del texto es igual)",
                                          "quote": " ".join(correos[i].get("body", "").split()[:25])})
                    break
            else:
                vistos.append(i)

    def resolver_hilos(self, correos: list, tickets: list):
        hilos = {}
        for i, c in enumerate(correos):
            hilos.setdefault(c.get("thread_id") or c.get("id"), []).append(i)
        for idxs in hilos.values():
            idxs.sort(key=lambda i: correos[i].get("date", ""))
            ultimo = idxs[-1]
            texto = normalizar(correos[ultimo].get("subject", "") + " " + correos[ultimo].get("body", ""))
            frases = coincidencias(texto, self.r["resuelto"])
            negado = re.search(r"\b(no|aun no|todavia no|sin)\b.{0,15}(resuelto|normalizado|solucionado)", texto)
            if not frases or negado:
                continue
            for i in idxs:
                t = tickets[i]
                t["_hilo_resuelto"] = True
                if i == ultimo and "resolved" not in t["flags"]:
                    t["flags"].append("resolved")
                if t["priority"] in ("P1", "P2"):
                    t["priority"] = "P3"
                motivo = "el último mensaje de la conversación dice que el problema se resolvió" if i == ultimo \
                    else f"el problema ya no está activo: la conversación se resolvió después (ver correo {correos[ultimo]['id']})"
                cita = citar(correos[ultimo].get("subject", ""), correos[ultimo].get("body", ""), frases)
                if cita:
                    t["evidence"].append({"claim": f"Ya se resolvió (lo dice el correo {correos[ultimo]['id']})", "quote": cita})
                t["rationale"] = motivo + "; por eso baja a P3. Antes decía: " + t["rationale"]

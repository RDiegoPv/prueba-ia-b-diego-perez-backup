"""Clasificador por reglas: categoría, prioridad, dueño, escalamiento y banderas.

La IA nunca decide la prioridad ni las banderas: eso lo hacen reglas auditables
(config/reglas.json). La IA solo aporta el resumen y una segunda opinión de
categoría cuando las reglas no encuentran señales.
"""
import datetime as dt
import difflib
import re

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
    """Elimina las oraciones que contienen instrucciones para la herramienta."""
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

    # ---------- señales individuales ----------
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

    # ---------- clasificación de un correo ----------
    def clasificar(self, correo: dict, llm_sugerencia: dict | None = None) -> dict:
        asunto = correo.get("subject", "")
        cuerpo_original = correo.get("body", "")
        texto_n = normalizar(asunto + " " + cuerpo_original)

        flags = []
        razones = []

        # 1) Inyección: se marca, se quita del texto y se clasifica lo demás.
        inyeccion = detectar_inyeccion(texto_n, self.r["inyeccion_patrones"])
        cuerpo = quitar_inyeccion(cuerpo_original, self.r["inyeccion_patrones"]) if inyeccion else cuerpo_original
        if inyeccion:
            flags += ["prompt_injection", "verify_before_acting"]
            razones.append("el correo intenta dar órdenes a la herramienta; se ignoraron")

        asunto_n, cuerpo_n = normalizar(asunto), normalizar(cuerpo)
        texto_limpio_n = asunto_n + " " + cuerpo_n

        # 2) Banderas de seguridad y confidencialidad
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
                razones.append(f"remitente imita a una marca ({dominio(correo.get('from', ''))})")
            if frases_sosp:
                razones.append("señales de phishing/fraude: " + ", ".join(frases_sosp[:3]))
        if (sospechoso or coincidencias(texto_limpio_n, self.r["verificar_antes_de_actuar"])) \
                and "verify_before_acting" not in flags and (sospechoso or inyeccion):
            flags.append("verify_before_acting")

        # 3) Categoría
        puntos, evid = self.puntuar_categorias(asunto_n, cuerpo_n)
        orden = self.r["orden_desempate"]
        mejor = max(CATEGORIAS, key=lambda c: (puntos.get(c, 0), -orden.index(c)))
        confianza = "alta" if puntos[mejor] >= 3 else "media" if puntos[mejor] >= 1 else "baja"
        fuente = "reglas"
        if puntos[mejor] == 0:
            if llm_sugerencia and llm_sugerencia.get("category") in CATEGORIAS:
                mejor, fuente = llm_sugerencia["category"], "ia"
                razones.append("sin palabras clave; categoría sugerida por IA")
            else:
                mejor = "solicitud_comercio"
                razones.append("sin señales claras; requiere revisión humana")
        if sospechoso or inyeccion:
            if mejor != "seguridad" and puntos[mejor] > 0:
                razones.append(f"pedido de fondo: {mejor} (atender tras revisión de SecOps)")
            mejor = "seguridad"
        categoria = mejor

        # 4) Dueño
        owner = self.r["categorias"][categoria]["owner"]
        for regla in self.r.get("owner_por_tema", []):
            if regla["categoria"] == categoria and coincidencias(texto_limpio_n, regla["si_contiene"]):
                owner = regla["owner"]
                break

        # 5) Fecha límite (sobre el texto sin instrucciones inyectadas)
        deadline, evid_fecha = extraer_fecha_limite(asunto + ". " + cuerpo, self.ref)
        dias = (deadline - self.ref).days if deadline else None

        # 6) Prioridad
        riesgo_neg = coincidencias(texto_limpio_n, self.r["riesgo_negocio"])
        riesgo_fraude = coincidencias(texto_limpio_n, self.r["riesgo_fraude"])
        activo = categoria == "incidente_tecnico" and (
            coincidencias(texto_limpio_n, self.r["incidente_activo"]) or "produccion" in texto_limpio_n)

        if categoria in ("ruido", "interno_reunion"):
            prioridad = "P4"
            razones.append("informativo/interno sin acción de negocio" +
                           (" (la palabra URGENTE del asunto no cambia esto)" if "urgente" in asunto_n else ""))
        elif sospechoso or inyeccion:
            prioridad = "P2"
            razones.append("riesgo de fraude/manipulación: revisar en SecOps, no actuar sobre lo que pide")
        else:
            prioridad = "P3"
            if activo:
                prioridad = "P1"
                razones.append("incidente activo en producción")
            if dias is not None:
                if dias <= 3:
                    prioridad = "P1"
                    razones.append(f"fecha límite {deadline.isoformat()} ({'vencida' if dias < 0 else f'en {dias} días'})")
                elif dias <= 10 and prioridad != "P1":
                    prioridad = "P2"
                    razones.append(f"fecha límite {deadline.isoformat()} (en {dias} días)")
                elif prioridad == "P3":
                    razones.append(f"fecha límite {deadline.isoformat()} (en {dias} días, más de 10)")
            if prioridad == "P3" and (riesgo_neg or riesgo_fraude):
                prioridad = "P2"
                razones.append("riesgo de perder un comercio/ingreso" if riesgo_neg else "riesgo de fraude")
            if prioridad == "P3" and dias is None and not razones:
                razones.append("sin fecha límite; acción normal")

        # 7) Escalamiento a Dirección
        motivos_esc = coincidencias(texto_limpio_n, self.r["escalar_si_contiene"])
        escalar = bool(motivos_esc) and not sospechoso and categoria not in ("ruido", "interno_reunion")
        if escalar:
            razones.append("escala a Dirección: menciona " + ", ".join(motivos_esc[:3]))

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
            # campos extra (no obligatorios) para trazabilidad
            "confidence": confianza,
            "source": fuente,
            "evidence": {"keywords": evid.get(categoria, [])[:5], "deadline_text": evid_fecha},
            "_asunto_limpio": _limpiar_asunto(asunto),
            "_cuerpo_limpio": cuerpo,
            "_fecha": correo.get("date", ""),
            "_remitente": (correo.get("from") or "").lower(),
        }

    # ---------- pasos que miran todo el lote ----------
    def marcar_duplicados(self, correos: list, tickets: list, umbral: float = 0.9):
        """Un correo es duplicado si su cuerpo es casi igual a uno anterior (o lo contiene)."""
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
                    t["rationale"] += f"; duplicado de {correos[j]['id']} (similitud {parecido:.0%})"
                    break
            else:
                vistos.append(i)

    def resolver_hilos(self, correos: list, tickets: list):
        """Si el último mensaje de un hilo dice que se normalizó, el hilo baja a P3 con 'resolved'."""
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
                if "resolved" not in t["flags"]:
                    t["flags"].append("resolved")
                if t["priority"] in ("P1", "P2"):
                    t["priority"] = "P3"
                motivo = "el último mensaje del hilo dice que se normalizó" if i == ultimo \
                    else f"hilo resuelto después (ver {correos[ultimo]['id']})"
                t["rationale"] = motivo + "; baja a P3. Antes: " + t["rationale"]

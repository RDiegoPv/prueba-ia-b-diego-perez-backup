import argparse
import json
import os
import sys

from triage.clasificador import Clasificador
from triage.explicar import NOMBRE_PRIORIDAD, explicacion_simple, fecha_larga
from triage.llm import ClienteIA
from triage import reportes

ALIAS = {
    "id": ["id", "message_id", "mensaje_id"],
    "thread_id": ["thread_id", "hilo", "hilo_id", "conversation_id"],
    "date": ["date", "fecha", "received_at", "sent_at", "timestamp"],
    "from": ["from", "de", "remitente", "sender"],
    "to": ["to", "para", "destinatario"],
    "subject": ["subject", "asunto"],
    "body": ["body", "cuerpo", "texto", "content", "mensaje"],
    "confidential": ["confidential", "confidencial", "is_confidential"],
}

SENSIBLES = {"confidential", "prompt_injection", "suspicious"}


def cargar_env(ruta=".env"):
    if not os.path.exists(ruta):
        return
    with open(ruta, encoding="utf-8-sig") as f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def normalizar_correo(crudo, n):
    c = {}
    bajo = {str(k).lower(): v for k, v in crudo.items()}
    for campo, nombres in ALIAS.items():
        for nombre in nombres:
            if nombre in bajo and bajo[nombre] not in (None, ""):
                c[campo] = bajo[nombre]
                break
    for campo in ("from", "to"):
        v = c.get(campo)
        if isinstance(v, dict):
            c[campo] = v.get("email") or v.get("address") or ""
        elif isinstance(v, list):
            c[campo] = ", ".join(x.get("email", "") if isinstance(x, dict) else str(x) for x in v)
    c.setdefault("id", f"e{n:03d}")
    c.setdefault("thread_id", c["id"])
    for campo in ("subject", "body", "from", "date"):
        c[campo] = str(c.get(campo) or "")
    if isinstance(c.get("confidential"), str):
        c["confidential"] = c["confidential"].strip().lower() in ("true", "1", "si", "sí", "yes")
    return c


def leer_correos(ruta):
    with open(ruta, encoding="utf-8-sig") as f:
        contenido = f.read().strip()
    if contenido.startswith("["):
        crudos = json.loads(contenido)
    else:
        crudos = []
        for i, linea in enumerate(contenido.splitlines(), 1):
            if linea.strip():
                try:
                    crudos.append(json.loads(linea))
                except ValueError as e:
                    print(f"  Línea {i} ignorada porque no es JSON válido: {e}", file=sys.stderr)
    return [normalizar_correo(c, i) for i, c in enumerate(crudos, 1)]


def main():
    ap = argparse.ArgumentParser(description="Clasifica y prioriza correos como tickets (Pista B).")
    ap.add_argument("--input", required=True, help="correos.jsonl (un correo por línea) o lista JSON")
    ap.add_argument("--profile", required=True, help="perfil_empresa.json (usa fecha_referencia_correos)")
    ap.add_argument("--output", default="output/", help="carpeta de salida")
    ap.add_argument("--rules", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "reglas.json"))
    ap.add_argument("--labels", default=None, help="CSV de etiquetas para la mini-evaluación")
    ap.add_argument("--no-ia", action="store_true", help="no usar Gemini; solo reglas")
    ap.add_argument("--max-llamadas", type=int, default=20)
    args = ap.parse_args()

    cargar_env()
    os.makedirs(args.output, exist_ok=True)
    with open(args.rules, encoding="utf-8") as f:
        reglas = json.load(f)
    with open(args.profile, encoding="utf-8") as f:
        perfil = json.load(f)
    correos = leer_correos(args.input)
    if not correos:
        sys.exit("No se encontraron correos en la entrada.")

    clf = Clasificador(reglas, perfil)
    ia = ClienteIA(os.path.join(args.output, ".cache_ia.json"), args.max_llamadas, desactivar=args.no_ia)
    print(f"Leídos {len(correos)} correos. Fecha de referencia: {clf.ref}.")

    tickets = procesar(correos, clf, ia)
    resumen = resumen_del_dia(tickets, ia, clf.ref)
    ia.guardar_cache()
    info_ia = estadisticas_ia(tickets, ia)

    salidas = [
        reportes.escribir_tickets(tickets, args.output),
        reportes.escribir_cola(tickets, args.output, clf.ref, info_ia),
        reportes.escribir_borradores(tickets, args.output),
        reportes.escribir_tablero(tickets, args.output, clf.ref, info_ia, resumen),
        reportes.escribir_csv(tickets, args.output, clf.ref),
        reportes.escribir_excel(tickets, args.output, clf.ref, info_ia, resumen),
        reportes.escribir_powerbi(tickets, args.output, clf.ref),
        reportes.escribir_reporte_ejecutivo(tickets, args.output, clf.ref, info_ia, resumen),
    ]
    etiquetas = args.labels or os.path.join(os.path.dirname(os.path.abspath(args.input)), "etiquetas_dev.csv")
    if os.path.exists(etiquetas):
        ruta, ok, total = reportes.evaluar(tickets, etiquetas, args.output)
        salidas.append(ruta)
        print("Mini-evaluación: " + ", ".join(f"{c} {ok[c]}/{total[c]}" for c in ok if total[c]))

    conteo = {p: sum(1 for t in tickets if t["priority"] == p) for p in ("P1", "P2", "P3", "P4")}
    print("Prioridades: " + ", ".join(f"{p}={n}" for p, n in conteo.items()))
    print("Inteligencia artificial: " + info_ia["estado"])
    if info_ia["analizados"]:
        print(f"  Correos resumidos por Gemini: {info_ia['analizados']}. "
              f"Gemini y las reglas coinciden en la categoría en {info_ia['coinciden']} de {info_ia['comparados']}.")
    print("Archivos generados:")
    for s in [x for x in salidas if x]:
        print(f"  {s}")


def procesar(correos, clf, ia):
    primeros = [clf.clasificar(c) for c in correos]
    pedidos = [(c["id"], c, t["_cuerpo_limpio"]) for c, t in zip(correos, primeros)
               if not set(t["flags"]) & {"confidential", "prompt_injection"}]
    sugerencias = ia.analizar_lote(pedidos)

    tickets = []
    for c, t in zip(correos, primeros):
        sugerencia = sugerencias.get(c["id"])
        categoria_reglas = t["category"]
        decidio_ia = False
        if sugerencia and t["source"] == "reglas" and t["confidence"] == "baja":
            t = clf.clasificar(c, sugerencia)
            decidio_ia = t["source"] == "ia"
        if sugerencia and sugerencia.get("injection_attempt") and "prompt_injection" not in t["flags"]:
            t["flags"] += ["prompt_injection", "verify_before_acting"]
            t["needs_human_review"] = True
            t["rationale"] += "; la IA detectó que el correo intenta darle órdenes (revisar)"

        t["ai_used"] = bool(sugerencia)
        t["ai_category"] = (sugerencia or {}).get("category")
        t["ai_agrees"] = None if decidio_ia or not t["ai_category"] else t["ai_category"] == categoria_reglas
        t["ai_decided_category"] = decidio_ia
        t["ai_next_step"] = (sugerencia or {}).get("next_step") or None
        if sugerencia and sugerencia.get("summary"):
            t["summary"] = sugerencia["summary"]
            t["summary_source"] = "Gemini"
            if t["source"] == "reglas":
                t["source"] = "reglas+ia"
        elif "confidential" in t["flags"]:
            t["summary"] = f"Asunto confidencial para {t['owner_team']} (no se envió a la IA)"
            t["summary_source"] = "reglas"
        else:
            t["summary"] = t["_asunto_limpio"][:140]
            t["summary_source"] = "reglas"
        t["_correo"] = c
        tickets.append(t)

    clf.marcar_duplicados(correos, tickets)
    clf.resolver_hilos(correos, tickets)

    candidatos = [t for t in tickets if necesita_borrador(t)]
    textos = ia.borradores_lote([{"id": t["id"], "equipo": t["owner_team"], "fecha": fecha_para_borrador(t, clf.ref),
                                  "asunto": t["_correo"]["subject"], "cuerpo": t["_cuerpo_limpio"]} for t in candidatos])
    for t in tickets:
        t["simple_explanation"] = explicacion_simple(t, clf.ref)
        t["_borrador"], t["_borrador_fuente"] = (None, None)
        if necesita_borrador(t):
            t["_borrador"], t["_borrador_fuente"] = (textos[t["id"]], "Gemini") if textos.get(t["id"]) else plantilla(t)
        if "confidential" in t["flags"]:
            t["evidence"] = [{"claim": e["claim"], "quote": "[contenido confidencial omitido]"} for e in t["evidence"]]
    return tickets


def fecha_para_borrador(t, ref):
    if not t["deadline"]:
        return None
    if t["deadline"] < ref.isoformat():
        return f"ya venció, era el {fecha_larga(t['deadline'])}"
    return fecha_larga(t["deadline"])


def necesita_borrador(t):
    return t["priority"] == "P1" and not t["duplicate_of"] and not set(t["flags"]) & SENSIBLES and not t.get("_hilo_resuelto")


def plantilla(t):
    texto = reportes.PLANTILLAS.get(t["category"])
    if not texto:
        return None, None
    marca = "Mastercard" if "mastercard" in t["_remitente"] else "Visa" if "visa" in t["_remitente"] else "la marca"
    return texto.format(marca=marca, equipo=t["owner_team"],
                        fecha=fecha_larga(t["deadline"]) or "la fecha acordada"), "plantilla"

def resumen_del_dia(tickets, ia, ref):
    unicos = [t for t in tickets if not t["duplicate_of"]]
    lineas = []
    for t in sorted(unicos, key=reportes.orden_cola):
        if "confidential" in t["flags"]:
            continue
        partes = [NOMBRE_PRIORIDAD[t["priority"]], t["owner_team"], t["summary"]]
        if t["deadline"]:
            partes.append(f"vence {fecha_larga(t['deadline'])}")
        if t["escalate_to_direction"]:
            partes.append("menciona multas o tarifas")
        if set(t["flags"]) & {"suspicious", "prompt_injection"}:
            partes.append("posible engaño")
        if t.get("_hilo_resuelto"):
            partes.append("ya resuelto")
        lineas.append(" | ".join(partes))
    texto = ia.resumen_del_dia([f"Fecha de hoy: {fecha_larga(ref)}"] + lineas)
    if texto:
        return {"texto": texto, "fuente": "Gemini"}

    hoy = [t for t in unicos if t["priority"] == "P1"]
    semana = [t for t in unicos if t["priority"] == "P2"]
    seguridad = [t for t in tickets if set(t["flags"]) & {"suspicious", "prompt_injection"}]
    dinero = [t for t in unicos if t["escalate_to_direction"] and t["priority"] in ("P1", "P2")]
    equipos = sorted({t["owner_team"] for t in hoy})
    texto = (f"Llegaron {len(tickets)} correos. Hay {len(hoy)} para atender hoy, sobre todo de "
             f"{', '.join(equipos) or 'ningún equipo'}, y {len(semana)} para esta semana. "
             f"{len(dinero)} hablan de multas o tarifas y la jefatura debe conocerlos. "
             f"Se detectaron {len(seguridad)} posibles engaños que no se deben atender sin verificar. "
             f"El resto puede esperar.")
    return {"texto": texto, "fuente": "reglas"}


def estadisticas_ia(tickets, ia):
    comparados = [t for t in tickets if t["ai_agrees"] is not None]
    return {
        "estado": ia.estado(),
        "activa": ia.usada,
        "modelo": ia.modelo if ia.usada else None,
        "analizados": sum(1 for t in tickets if t["ai_used"]),
        "comparados": len(comparados),
        "coinciden": sum(1 for t in comparados if t["ai_agrees"]),
        "protegidos": sum(1 for t in tickets if set(t["flags"]) & {"confidential", "prompt_injection"}),
        "borradores_ia": sum(1 for t in tickets if t.get("_borrador_fuente") == "Gemini"),
    }


if __name__ == "__main__":
    main()

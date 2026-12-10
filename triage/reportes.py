import csv
import datetime as dt
import html
import json
import os

from .explicar import (EQUIPO_SIMPLE, NOMBRE_BANDERA, NOMBRE_CATEGORIA, NOMBRE_PRIORIDAD,
                       fecha_larga)

ORDEN_P = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
CAMPOS_OBLIGATORIOS = ["id", "thread_id", "category", "priority", "owner_team", "deadline",
                       "escalate_to_direction", "flags", "duplicate_of", "summary", "rationale"]

PLANTILLAS = {
    "alerta_marca": "Hola equipo de {marca}: confirmamos que recibimos el aviso. {equipo} ya prepara el plan solicitado y lo enviaremos antes del {fecha}. Quedamos atentos.",
    "mandato_boletin": "Hola: confirmamos que recibimos el mandato. {equipo} está validando el cumplimiento y responderemos antes del {fecha}.",
    "incidente_tecnico": "Equipo: el incidente está en atención. {equipo} lo está gestionando y daremos una nueva actualización en 30 minutos.",
    "legal_compliance": "Recibido. {equipo} revisa el requerimiento y responderá dentro del plazo, antes del {fecha}.",
    "solicitud_comercio": "Hola: lamentamos lo ocurrido. {equipo} ya revisa su caso y le daremos respuesta antes del {fecha}.",
    "facturacion_fees": "Recibido. {equipo} revisa el cobro y responderá antes del {fecha}.",
}


def publico(t):
    return {k: v for k, v in t.items() if not k.startswith("_")}


def orden_cola(t):
    return (ORDEN_P[t["priority"]], t["deadline"] or "9999-12-31", not t["escalate_to_direction"], t["id"])


def linea_segura(t):
    if "confidential" in t["flags"]:
        return f"Confidencial: ver en el canal restringido de {t['owner_team']}"
    return t["summary"]


def alertas(t):
    return [NOMBRE_BANDERA.get(f, f) for f in t["flags"]]


def dias_que_faltan(t, ref):
    if not t["deadline"]:
        return None
    return (dt.date.fromisoformat(t["deadline"]) - ref).days


def texto_dias(dias):
    if dias is None:
        return "Sin fecha límite"
    if dias < 0:
        return f"Venció hace {-dias} días"
    if dias == 0:
        return "Vence hoy"
    if dias == 1:
        return "Vence mañana"
    return f"Faltan {dias} días"


def conversaciones(tickets):
    hilos = {}
    for t in tickets:
        hilos.setdefault(t["thread_id"], []).append(t["id"])
    return hilos


def texto_conversacion(t, hilos):
    ids = hilos.get(t["thread_id"], [t["id"]])
    if len(ids) == 1:
        return "Correo suelto, sin respuestas"
    return f"Conversación de {len(ids)} correos: " + ", ".join(ids)


def escribir_tickets(tickets, carpeta):
    ruta = os.path.join(carpeta, "tickets.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump([publico(t) for t in tickets], f, ensure_ascii=False, indent=2)
    return ruta


def escribir_cola(tickets, carpeta, ref, info_ia):
    activos = sorted([t for t in tickets if t["priority"] in ("P1", "P2") and not t["duplicate_of"]], key=orden_cola)
    L = [f"# Cola urgente del {fecha_larga(ref)}", "",
         f"Lo primero que hay que ver hoy, en orden: {len(activos)} correos de {len(tickets)}.", "",
         f"Inteligencia artificial: {info_ia['estado']}.", "",
         "| N.º | Prioridad | Correo | Equipo | Fecha límite | Avisar a la jefatura | Alertas | Resumen |",
         "|---|---|---|---|---|---|---|---|"]
    for n, t in enumerate(activos, 1):
        avisos = [a for a in alertas(t) if a not in ("Ya resuelto", "Correo repetido")]
        L.append(f"| {n} | {t['priority']} {NOMBRE_PRIORIDAD[t['priority']]} | {t['id']} | {t['owner_team']} | "
                 f"{fecha_larga(t['deadline']) or 'Sin fecha'} | {'Sí' if t['escalate_to_direction'] else 'No'} | "
                 f"{', '.join(avisos) or 'Ninguna'} | {linea_segura(t)} |")
    resto = [t for t in tickets if t not in activos]
    dup = [t["id"] for t in resto if t["duplicate_of"]]
    res = [t["id"] for t in resto if t.get("_hilo_resuelto")]
    p3 = [t["id"] for t in resto if t["priority"] == "P3" and not t["duplicate_of"] and not t.get("_hilo_resuelto")]
    p4 = [t["id"] for t in resto if t["priority"] == "P4" and not t["duplicate_of"]]
    L += ["", "## Lo que puede esperar", "",
          f"- Atender cuando se pueda (P3): {', '.join(p3) or 'ninguno'}",
          f"- Problemas que ya se resolvieron: {', '.join(res) or 'ninguno'}",
          f"- Correos repetidos (no se atienden dos veces): {', '.join(dup) or 'ninguno'}",
          f"- Solo para enterarse (P4): {', '.join(p4) or 'ninguno'}", "",
          "Esta herramienta es de apoyo: una persona confirma antes de actuar, sobre todo en los correos con alertas."]
    ruta = os.path.join(carpeta, "cola_urgente.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return ruta


def escribir_borradores(tickets, carpeta):
    L = ["# Borradores de respuesta para los correos de prioridad P1", "",
         "Son propuestas para revisar y editar antes de enviar. No se escriben para correos sospechosos, "
         "con órdenes escondidas, confidenciales, repetidos o ya resueltos.", ""]
    for t in sorted(tickets, key=orden_cola):
        if not t.get("_borrador"):
            continue
        quien = "Escrito por Gemini" if t["_borrador_fuente"] == "Gemini" else "Plantilla fija (sin IA)"
        L += [f"## Correo {t['id']}: {t['_asunto_limpio']}", "", f"Equipo que responde: {t['owner_team']}. {quien}.", "",
              f"> {t['_borrador']}", ""]
    ruta = os.path.join(carpeta, "borradores_p1.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return ruta


def datos_tablero(tickets, ref):
    hilos = conversaciones(tickets)
    datos = []
    for t in sorted(tickets, key=orden_cola):
        conf = "confidential" in t["flags"]
        dias = dias_que_faltan(t, ref)
        datos.append({
            "id": t["id"],
            "prioridad": t["priority"],
            "prioridad_nombre": NOMBRE_PRIORIDAD[t["priority"]],
            "categoria": NOMBRE_CATEGORIA[t["category"]],
            "equipo": t["owner_team"],
            "equipo_desc": EQUIPO_SIMPLE.get(t["owner_team"], ""),
            "vence": fecha_larga(t["deadline"]),
            "dias": texto_dias(dias) if t["deadline"] else "",
            "escalar": t["escalate_to_direction"],
            "alertas": alertas(t),
            "seguridad": bool(set(t["flags"]) & {"suspicious", "prompt_injection"}),
            "apartado": bool(t["duplicate_of"]) or bool(t.get("_hilo_resuelto")),
            "copia_de": t["duplicate_of"],
            "resumen": linea_segura(t),
            "resumen_fuente": t.get("summary_source", "reglas"),
            "siguiente_paso": None if conf else t.get("ai_next_step"),
            "ia_categoria": NOMBRE_CATEGORIA.get(t.get("ai_category") or "", None),
            "ia_coincide": t.get("ai_agrees"),
            "ia_decidio": t.get("ai_decided_category", False),
            "ia_usada": t.get("ai_used", False),
            "explicacion": t["simple_explanation"],
            "evidencias": t["evidence"],
            "razon": "Omitida porque el contenido es confidencial." if conf else t["rationale"],
            "conversacion": texto_conversacion(t, hilos),
            "revision": t["needs_human_review"],
            "borrador": t.get("_borrador"),
            "borrador_fuente": t.get("_borrador_fuente"),
            "ticket": {**publico(t), "summary": linea_segura(t)} if conf else publico(t),
        })
    return datos


def escribir_tablero(tickets, carpeta, ref, info_ia, resumen):
    data_js = json.dumps(datos_tablero(tickets, ref), ensure_ascii=False).replace("</", "<\\/")
    ia_js = json.dumps({**info_ia, "resumen": resumen}, ensure_ascii=False).replace("</", "<\\/")
    plantilla = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plantilla_tablero.html")
    with open(plantilla, encoding="utf-8") as f:
        doc = f.read()
    doc = (doc.replace("{{DATA}}", data_js).replace("{{IA}}", ia_js)
           .replace("{{REF}}", html.escape(fecha_larga(ref))).replace("{{TOTAL}}", str(len(tickets))))
    ruta = os.path.join(carpeta, "tablero.html")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(doc)
    return ruta


COLUMNAS = ["N.º", "Prioridad", "Qué tan urgente es", "Correo", "Tipo de correo", "Equipo responsable",
            "Fecha límite", "Tiempo restante", "Avisar a la jefatura", "Alertas", "Copia del correo",
            "Resumen", "Quién hizo el resumen", "Siguiente paso sugerido por la IA", "Explicación sencilla",
            "Razón técnica", "Conversación"]


def filas(tickets, ref):
    hilos = conversaciones(tickets)
    for n, t in enumerate(sorted(tickets, key=orden_cola), 1):
        conf = "confidential" in t["flags"]
        dias = dias_que_faltan(t, ref)
        yield [n, t["priority"], NOMBRE_PRIORIDAD[t["priority"]], t["id"], NOMBRE_CATEGORIA[t["category"]],
               t["owner_team"], dt.date.fromisoformat(t["deadline"]) if t["deadline"] else None, texto_dias(dias),
               "Sí" if t["escalate_to_direction"] else "No", ", ".join(alertas(t)) or "Ninguna",
               t["duplicate_of"] or "", linea_segura(t), t.get("summary_source", "reglas"),
               "" if conf else (t.get("ai_next_step") or ""), t["simple_explanation"],
               "Omitida (confidencial)" if conf else t["rationale"], texto_conversacion(t, hilos)]


def escribir_csv(tickets, carpeta, ref=None):
    ref = ref or dt.date.today()
    ruta = os.path.join(carpeta, "tickets.csv")
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(COLUMNAS)
        for fila in filas(tickets, ref):
            fila[6] = fila[6].strftime("%d/%m/%Y") if fila[6] else ""
            w.writerow(fila)
    return ruta


def escribir_powerbi(tickets, carpeta, ref):
    ruta = os.path.join(carpeta, "datos_powerbi.csv")
    columnas = ["Correo", "Conversacion", "Prioridad", "Orden de prioridad", "Que tan urgente es", "Tipo de correo",
                "Equipo responsable", "Fecha limite", "Dias restantes", "Avisar a la jefatura", "Confidencial",
                "Posible estafa", "Orden escondida", "Correo repetido", "Problema ya resuelto", "Alerta de seguridad",
                "Resumen hecho por", "Gemini coincide con las reglas", "Necesita revision humana", "Resumen"]
    si_no = lambda v: "Sí" if v else "No"
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(columnas)
        for t in sorted(tickets, key=orden_cola):
            flags = set(t["flags"])
            dias = dias_que_faltan(t, ref)
            coincide = "No aplica" if t.get("ai_agrees") is None else si_no(t["ai_agrees"])
            w.writerow([t["id"], t["thread_id"], t["priority"], ORDEN_P[t["priority"]] + 1, NOMBRE_PRIORIDAD[t["priority"]],
                        NOMBRE_CATEGORIA[t["category"]], t["owner_team"], t["deadline"] or "", "" if dias is None else dias,
                        si_no(t["escalate_to_direction"]), si_no("confidential" in flags), si_no("suspicious" in flags),
                        si_no("prompt_injection" in flags), si_no(t["duplicate_of"]), si_no(t.get("_hilo_resuelto")),
                        si_no(flags & {"suspicious", "prompt_injection"}), t.get("summary_source", "reglas"), coincide,
                        si_no(t["needs_human_review"]), linea_segura(t)])
    return ruta


def escribir_excel(tickets, carpeta, ref, info_ia, resumen):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("  Aviso: falta la librería openpyxl, no se generó tickets.xlsx (instalar con pip install -r requirements.txt)")
        return None

    azul, menta, blanco = "0A2240", "2EF2C2", "FFFFFF"
    color_p = {"P1": "F8D7D8", "P2": "FDEBC8", "P3": "D6E6FB", "P4": "E8ECF1"}
    linea = Side(style="thin", color="D5DCE6")
    borde = Border(left=linea, right=linea, top=linea, bottom=linea)
    titulo = Font(name="Calibri", size=16, bold=True, color=azul)
    encabezado = Font(name="Calibri", size=11, bold=True, color=blanco)
    relleno_enc = PatternFill("solid", fgColor=azul)
    ajuste = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    hoja = wb.active
    hoja.title = "Resumen"
    hoja.sheet_view.showGridLines = False
    hoja["A1"] = "Bandeja inteligente de Lumina Pay"
    hoja["A1"].font = titulo
    hoja["A2"] = f"Correos del {fecha_larga(ref)}. Total de correos leídos: {len(tickets)}."
    hoja["A3"] = f"Inteligencia artificial: {info_ia['estado']}."
    hoja["A5"] = f"Resumen del día (escrito por {'Gemini' if resumen['fuente'] == 'Gemini' else 'las reglas, sin IA'})"
    hoja["A5"].font = Font(bold=True, color=azul, size=12)
    hoja["A6"] = resumen["texto"]
    hoja.merge_cells("A6:D6")
    hoja["A6"].alignment = ajuste
    hoja.row_dimensions[6].height = 95

    fila = 8
    for col, texto in enumerate(["Prioridad", "Qué significa", "Cuántos correos"], 1):
        c = hoja.cell(fila, col, texto)
        c.font, c.fill, c.border = encabezado, relleno_enc, borde
    significado = {"P1": "Vence en 3 días o menos, o algo está fallando",
                   "P2": "Vence en 4 a 10 días, un cliente se puede ir o hay riesgo de fraude",
                   "P3": "Sin fecha cercana o el problema ya se resolvió",
                   "P4": "Publicidad, avisos automáticos y reuniones"}
    for p in ("P1", "P2", "P3", "P4"):
        fila += 1
        valores = [f"{p} {NOMBRE_PRIORIDAD[p]}", significado[p], sum(1 for t in tickets if t["priority"] == p)]
        for col, v in enumerate(valores, 1):
            c = hoja.cell(fila, col, v)
            c.border, c.alignment = borde, ajuste
            c.fill = PatternFill("solid", fgColor=color_p[p])

    fila += 2
    for col, texto in enumerate(["Equipo", "Para hoy (P1)", "Esta semana (P2)"], 1):
        c = hoja.cell(fila, col, texto)
        c.font, c.fill, c.border = encabezado, relleno_enc, borde
    carga = {}
    for t in tickets:
        if t["priority"] in ("P1", "P2") and not t["duplicate_of"]:
            carga.setdefault(t["owner_team"], [0, 0])[0 if t["priority"] == "P1" else 1] += 1
    for equipo, (p1, p2) in sorted(carga.items(), key=lambda x: (-x[1][0], -x[1][1])):
        fila += 1
        for col, v in enumerate([equipo, p1, p2], 1):
            hoja.cell(fila, col, v).border = borde

    if info_ia["activa"]:
        fila += 2
        hoja.cell(fila, 1, "Uso de la inteligencia artificial").font = Font(bold=True, color=azul, size=12)
        for texto in [f"Correos resumidos por Gemini: {info_ia['analizados']}",
                      f"Gemini y las reglas eligieron la misma categoría en {info_ia['coinciden']} de {info_ia['comparados']} correos",
                      f"Borradores de respuesta escritos por Gemini: {info_ia['borradores_ia']}",
                      f"Correos que no se enviaron a la IA por seguridad: {info_ia['protegidos']}"]:
            fila += 1
            hoja.cell(fila, 1, texto)
    for col, ancho in zip("ABCD", (34, 58, 18, 30)):
        hoja.column_dimensions[col].width = ancho

    hoja = wb.create_sheet("Tickets")
    hoja.append(COLUMNAS)
    for c in hoja[1]:
        c.font, c.fill, c.border = encabezado, relleno_enc, borde
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    hoja.row_dimensions[1].height = 34
    for datos in filas(tickets, ref):
        hoja.append(datos)
        r = hoja.max_row
        for c in hoja[r]:
            c.border, c.alignment = borde, ajuste
        hoja.cell(r, 7).number_format = "DD/MM/YYYY"
        for col in (2, 3):
            hoja.cell(r, col).fill = PatternFill("solid", fgColor=color_p[datos[1]])
            hoja.cell(r, col).font = Font(bold=True)
    anchos = [6, 10, 22, 9, 28, 18, 13, 17, 12, 28, 11, 48, 14, 40, 60, 60, 30]
    for i, ancho in enumerate(anchos, 1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = "E2"
    hoja.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNAS))}{hoja.max_row}"

    hoja = wb.create_sheet("Cómo leer esta tabla")
    hoja.sheet_view.showGridLines = False
    hoja["A1"] = "Cómo leer esta tabla"
    hoja["A1"].font = titulo
    guia = [
        ("Prioridad", "P1 se atiende hoy, P2 esta semana, P3 cuando se pueda y P4 es solo para enterarse."),
        ("Correo", "Código del correo dentro del archivo de entrada (por ejemplo e01)."),
        ("Tipo de correo", "De qué trata el correo: alerta de una marca, norma, pedido de un comercio, cobro, tema legal, falla técnica, seguridad, tema interno o publicidad."),
        ("Equipo responsable", "Equipo que debe atender el correo."),
        ("Fecha límite", "Fecha que el correo pone como plazo. Si no la pone, queda vacía."),
        ("Avisar a la jefatura", "Sí cuando el correo habla de multas, sanciones o tarifas."),
        ("Alertas", "Confidencial, posible estafa, orden escondida, verificar antes de actuar, ya resuelto o correo repetido."),
        ("Copia del correo", "Si el correo repite otro, aquí aparece el código del original."),
        ("Resumen", "Una frase con lo que pide el correo. Lo escribe Gemini cuando la IA está activa."),
        ("Siguiente paso sugerido por la IA", "Lo que Gemini recomienda hacer. Es una sugerencia; la decide una persona."),
        ("Explicación sencilla", "Por qué el correo quedó con esa prioridad, en palabras simples."),
        ("Razón técnica", "Las reglas exactas que se aplicaron, para auditoría."),
        ("Conversación", "Si el correo es parte de una cadena de respuestas, aquí están los demás correos."),
    ]
    for i, (col, desc) in enumerate(guia, 3):
        hoja.cell(i, 1, col).font = Font(bold=True, color=azul)
        hoja.cell(i, 2, desc).alignment = ajuste
    hoja.column_dimensions["A"].width = 34
    hoja.column_dimensions["B"].width = 100

    wb.active = 1
    ruta = os.path.join(carpeta, "tickets.xlsx")
    wb.save(ruta)
    return ruta


def escribir_reporte_ejecutivo(tickets, carpeta, ref, info_ia, resumen):
    unicos = [t for t in tickets if not t["duplicate_of"]]
    urg = sorted([t for t in unicos if t["priority"] == "P1"], key=orden_cola)
    semana = sorted([t for t in unicos if t["priority"] == "P2"], key=orden_cola)
    esc = [t for t in unicos if t["escalate_to_direction"] and t["priority"] in ("P1", "P2")]
    ataques = [t for t in tickets if set(t["flags"]) & {"suspicious", "prompt_injection"}]
    ruido = [t for t in tickets if t["priority"] == "P4"]
    dup = [t for t in tickets if t["duplicate_of"]]
    res = [t for t in tickets if t.get("_hilo_resuelto")]
    equipos = {}
    for t in unicos:
        if t["priority"] in ("P1", "P2"):
            equipos.setdefault(t["owner_team"], [0, 0])[0 if t["priority"] == "P1" else 1] += 1

    autor = "escrito por Gemini" if resumen["fuente"] == "Gemini" else "generado por reglas, sin IA"
    L = [f"# Reporte ejecutivo del buzón, {fecha_larga(ref)}", "",
         f"## Resumen del día ({autor})", "", resumen["texto"], "",
         "## En números", "",
         f"Llegaron {len(tickets)} correos: {len(urg)} para hoy, {len(semana)} para esta semana y "
         f"{len(tickets) - len(urg) - len(semana)} que pueden esperar o son ruido.", "",
         "## Lo que hay que atender hoy", ""]
    L += [f"{n}. {t['owner_team']}: {linea_segura(t)}" + (f" (vence el {fecha_larga(t['deadline'])})" if t["deadline"] else "")
          for n, t in enumerate(urg, 1)] or ["- Nada urgente hoy."]
    L += ["", "## Temas de dinero que la jefatura debe conocer", ""]
    L += [f"- {linea_segura(t)} ({t['owner_team']})" for t in esc] or ["- Ninguno."]
    L += ["", "## Alertas de seguridad (no actuar sin verificar)", ""]
    L += [f"- Correo {t['id']}: {linea_segura(t)} ({', '.join(a for a in alertas(t) if a in ('Posible estafa', 'Trae una orden escondida'))})"
          for t in ataques] or ["- Ninguna."]
    L += ["", "## Carga por equipo", "", "| Equipo | Para hoy (P1) | Esta semana (P2) |", "|---|---|---|"]
    L += [f"| {e} | {v[0]} | {v[1]} |" for e, v in sorted(equipos.items(), key=lambda x: (-x[1][0], -x[1][1]))]
    L += ["", "## Trabajo que la herramienta ahorró", "",
          f"- {len(ruido)} correos de ruido o internos apartados.",
          f"- {len(dup)} correos repetidos detectados (no se atienden dos veces).",
          f"- {len(res)} correos de conversaciones que ya se resolvieron.", "",
          "## Uso de la inteligencia artificial", "", f"- Estado: {info_ia['estado']}."]
    if info_ia["activa"]:
        L += [f"- Correos resumidos por Gemini: {info_ia['analizados']}.",
              f"- Gemini y las reglas eligieron la misma categoría en {info_ia['coinciden']} de {info_ia['comparados']} correos.",
              f"- Borradores de respuesta escritos por Gemini: {info_ia['borradores_ia']}."]
    L += [f"- Correos que no se enviaron a la IA por seguridad (confidenciales u órdenes escondidas): {info_ia['protegidos']}.", "",
          "Generado automáticamente. Las decisiones marcadas para revisión las confirma una persona."]
    ruta = os.path.join(carpeta, "reporte_ejecutivo.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return ruta


def _norm_val(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v).strip().lower()


def evaluar(tickets, ruta_etiquetas, carpeta):
    with open(ruta_etiquetas, encoding="utf-8-sig") as f:
        etiquetas = list(csv.DictReader(f))
    por_id = {t["id"]: t for t in tickets}
    campos = [c for c in (etiquetas[0].keys() if etiquetas else []) if c != "id" and c in CAMPOS_OBLIGATORIOS and c != "flags"]
    aciertos = {c: 0 for c in campos}
    total = {c: 0 for c in campos}
    fallos = []
    for e in etiquetas:
        t = por_id.get(e["id"])
        if not t:
            fallos.append(f"- Correo {e['id']}: no está en la entrada")
            continue
        for c in campos:
            total[c] += 1
            if _norm_val(t[c]) == _norm_val(e[c]):
                aciertos[c] += 1
            else:
                fallos.append(f"- Correo {e['id']}, campo {c}: se esperaba {e[c] or 'vacío'} y salió {t[c]}")
    L = ["# Mini-evaluación contra etiquetas", "",
         f"Archivo de etiquetas: {os.path.basename(ruta_etiquetas)}. Correos etiquetados: {len(etiquetas)}.", "",
         "| Campo | Aciertos | Porcentaje |", "|---|---|---|"]
    for c in campos:
        if total[c]:
            L.append(f"| {c} | {aciertos[c]} de {total[c]} | {100 * aciertos[c] / total[c]:.0f} % |")
    L += ["", "## Diferencias", ""] + (fallos or ["- Ninguna."])
    ruta = os.path.join(carpeta, "evaluacion.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return ruta, aciertos, total

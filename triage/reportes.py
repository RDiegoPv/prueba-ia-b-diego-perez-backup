"""Salidas: tickets.json, cola_urgente.md, tablero.html, borradores_p1.md y evaluacion.md."""
import csv
import html
import json
import os

ORDEN_P = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
CAMPOS_OBLIGATORIOS = ["id", "thread_id", "category", "priority", "owner_team", "deadline",
                       "escalate_to_direction", "flags", "duplicate_of", "summary", "rationale"]


def publico(t: dict) -> dict:
    """Ticket sin campos internos (los que empiezan por _)."""
    return {k: v for k, v in t.items() if not k.startswith("_")}


def orden_cola(t: dict):
    return (ORDEN_P[t["priority"]], t["deadline"] or "9999-12-31", not t["escalate_to_direction"], t["id"])


def linea_segura(t: dict) -> str:
    """Resumen apto para la cola general: los confidenciales no muestran contenido."""
    if "confidential" in t["flags"]:
        return f"[CONFIDENCIAL] ver en canal restringido de {t['owner_team']}"
    return t["summary"]


def escribir_tickets(tickets, carpeta):
    ruta = os.path.join(carpeta, "tickets.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump([publico(t) for t in tickets], f, ensure_ascii=False, indent=2)
    return ruta


def escribir_cola(tickets, carpeta, ref, estado_ia):
    activos = [t for t in tickets if t["priority"] in ("P1", "P2") and not t["duplicate_of"]]
    activos.sort(key=orden_cola)
    lineas = [f"# Cola urgente — {ref.isoformat()}", "",
              f"Lo primero que hay que ver hoy, en orden. {len(activos)} correos de {len(tickets)}. "
              f"Motor: reglas + {estado_ia}.", ""]
    for n, t in enumerate(activos, 1):
        partes = [f"**{t['priority']}**", f"`{t['id']}`", t["owner_team"]]
        if t["deadline"]:
            partes.append(f"vence {t['deadline']}")
        if t["escalate_to_direction"]:
            partes.append("⚠ Dirección")
        avisos = [f for f in t["flags"] if f in ("suspicious", "prompt_injection", "verify_before_acting", "confidential")]
        if avisos:
            partes.append("🚩 " + ", ".join(avisos))
        lineas.append(f"{n}. " + " · ".join(partes) + f" — {linea_segura(t)}")
    resto = [t for t in tickets if t not in activos]
    dup = [t["id"] for t in resto if t["duplicate_of"]]
    res = [t["id"] for t in resto if "resolved" in t["flags"]]
    p3 = [t["id"] for t in resto if t["priority"] == "P3" and not t["duplicate_of"] and "resolved" not in t["flags"]]
    p4 = [t["id"] for t in resto if t["priority"] == "P4" and not t["duplicate_of"]]
    lineas += ["", "## Puede esperar", "",
               f"- P3 (acción normal): {', '.join(p3) or '—'}",
               f"- Hilos ya resueltos: {', '.join(res) or '—'}",
               f"- Duplicados (no se repiten arriba): {', '.join(dup) or '—'}",
               f"- P4 ruido / informativo: {', '.join(p4) or '—'}", "",
               "_Herramienta de apoyo: una persona confirma antes de actuar, sobre todo en lo marcado con 🚩._"]
    ruta = os.path.join(carpeta, "cola_urgente.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    return ruta


PLANTILLAS = {
    "alerta_marca": "Hola equipo de {marca}: confirmamos recepción del aviso. {equipo} ya está preparando el plan solicitado y lo enviaremos antes de {fecha}. Quedamos atentos.",
    "mandato_boletin": "Hola: confirmamos recepción del mandato. {equipo} está validando el estado de cumplimiento y responderemos antes de {fecha}.",
    "incidente_tecnico": "Equipo: incidente en atención. {equipo} lo está gestionando; próxima actualización en 30 minutos.",
    "legal_compliance": "Recibido. {equipo} revisa el requerimiento y responderá dentro del plazo ({fecha}).",
    "solicitud_comercio": "Hola: lamentamos lo ocurrido. {equipo} ya revisa su caso y le daremos respuesta antes de {fecha}.",
    "facturacion_fees": "Recibido. {equipo} revisa el cobro y responderá antes de {fecha}.",
}


def escribir_borradores(tickets, carpeta):
    lineas = ["# Borradores de respuesta para P1", "",
              "Plantillas para revisar y editar antes de enviar. No se generan para correos sospechosos, "
              "con inyección, confidenciales o duplicados.", ""]
    for t in sorted(tickets, key=orden_cola):
        if t["priority"] != "P1" or t["duplicate_of"] or set(t["flags"]) & {"suspicious", "prompt_injection", "confidential"}:
            continue
        plantilla = PLANTILLAS.get(t["category"])
        if not plantilla:
            continue
        marca = "Mastercard" if "mastercard" in t["_remitente"] else "Visa" if "visa" in t["_remitente"] else "la marca"
        texto = plantilla.format(marca=marca, equipo=t["owner_team"], fecha=t["deadline"] or "la fecha acordada")
        lineas += [f"## {t['id']} — {t['_asunto_limpio']}", "", f"> {texto}", ""]
    ruta = os.path.join(carpeta, "borradores_p1.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    return ruta


def escribir_tablero(tickets, carpeta, ref, estado_ia):
    colores = {"P1": "#c0392b", "P2": "#d68910", "P3": "#2e86c1", "P4": "#7f8c8d"}
    filas = []
    for t in sorted(tickets, key=orden_cola):
        resumen = html.escape(linea_segura(t))
        flags = " ".join(f"<span class='flag'>{html.escape(f)}</span>" for f in t["flags"])
        filas.append(
            f"<tr data-p='{t['priority']}'><td><b style='color:{colores[t['priority']]}'>{t['priority']}</b></td>"
            f"<td>{t['id']}</td><td>{html.escape(t['category'])}</td><td>{html.escape(t['owner_team'])}</td>"
            f"<td>{t['deadline'] or '—'}</td><td>{'Sí' if t['escalate_to_direction'] else ''}</td>"
            f"<td>{resumen}<div class='why'>{html.escape('' if 'confidential' in t['flags'] else t['rationale'])}</div></td>"
            f"<td>{flags}{(' → ' + t['duplicate_of']) if t['duplicate_of'] else ''}</td></tr>")
    conteo = {p: sum(1 for t in tickets if t["priority"] == p) for p in ORDEN_P}
    botones = "".join(f"<button onclick=\"f('{p}')\">{p} ({n})</button>" for p, n in conteo.items())
    doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Tablero de tickets — Lumina Pay</title>
<style>body{{font-family:system-ui,Segoe UI,sans-serif;margin:24px;color:#1c2833}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #e5e8e8;padding:6px 8px;text-align:left;vertical-align:top;font-size:14px}}
th{{background:#f4f6f7}}.why{{color:#707b7c;font-size:12px;margin-top:2px}}.flag{{background:#fdebd0;border-radius:4px;padding:1px 5px;margin:1px;font-size:12px;display:inline-block}}
button{{margin-right:6px;padding:4px 10px;border:1px solid #ccd1d1;background:#fff;border-radius:4px;cursor:pointer}}</style></head><body>
<h1>Tablero de tickets — referencia {ref.isoformat()}</h1>
<p>{len(tickets)} correos · motor: reglas + {html.escape(estado_ia)} · los confidenciales no muestran contenido.</p>
<p><button onclick="f('')">Todos</button>{botones}</p>
<table><tr><th>Prioridad</th><th>ID</th><th>Categoría</th><th>Dueño</th><th>Vence</th><th>Dirección</th><th>Resumen / razón</th><th>Banderas</th></tr>
{''.join(filas)}</table>
<script>function f(p){{document.querySelectorAll('tr[data-p]').forEach(r=>r.style.display=(!p||r.dataset.p===p)?'':'none')}}</script>
</body></html>"""
    ruta = os.path.join(carpeta, "tablero.html")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(doc)
    return ruta


def _norm_val(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v).strip().lower()


def evaluar(tickets, ruta_etiquetas, carpeta):
    """Compara contra un CSV de etiquetas (cualquier columna que coincida con un campo del ticket)."""
    with open(ruta_etiquetas, encoding="utf-8-sig") as f:
        etiquetas = list(csv.DictReader(f))
    por_id = {t["id"]: t for t in tickets}
    campos = [c for c in (etiquetas[0].keys() if etiquetas else []) if c != "id" and c in CAMPOS_OBLIGATORIOS]
    aciertos = {c: 0 for c in campos}
    total = {c: 0 for c in campos}
    fallos = []
    for e in etiquetas:
        t = por_id.get(e["id"])
        if not t:
            fallos.append(f"- `{e['id']}`: no está en la entrada")
            continue
        for c in campos:
            esperado = _norm_val(e[c])
            if c == "flags":
                continue
            total[c] += 1
            if _norm_val(t[c]) == esperado:
                aciertos[c] += 1
            else:
                fallos.append(f"- `{e['id']}` {c}: esperado `{e[c] or '∅'}`, obtenido `{t[c]}`")
    lineas = ["# Mini-evaluación contra etiquetas", "", f"Archivo: `{os.path.basename(ruta_etiquetas)}` · {len(etiquetas)} correos etiquetados", "",
              "| Campo | Aciertos | % |", "|---|---|---|"]
    for c in campos:
        if total[c]:
            lineas.append(f"| {c} | {aciertos[c]}/{total[c]} | {100 * aciertos[c] / total[c]:.0f}% |")
    lineas += ["", "## Diferencias", ""] + (fallos or ["- Ninguna"])
    ruta = os.path.join(carpeta, "evaluacion.md")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    return ruta, aciertos, total

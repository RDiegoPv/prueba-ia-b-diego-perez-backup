"""Clasificador y priorizador de tickets por correo — Prueba IA Schemes, Pista B.

Uso:
    python run.py --input data/correos.jsonl --profile data/perfil_empresa.json --output output/

Opciones:
    --rules config/reglas.json   reglas editables sin tocar código
    --labels data/etiquetas_dev.csv   mini-evaluación (si no se pasa, se busca junto al input)
    --no-ia                      no llamar a Gemini (solo reglas, 100 % reproducible)
    --max-llamadas 40            tope de llamadas a la IA por corrida (costos / cuota gratuita)
"""
import argparse
import json
import os
import sys

from triage.clasificador import Clasificador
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


def cargar_env(ruta=".env"):
    """Carga un .env simple (CLAVE=valor) si existe, sin pisar variables ya definidas."""
    if not os.path.exists(ruta):
        return
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def normalizar_correo(crudo: dict, n: int) -> dict:
    c = {}
    bajo = {str(k).lower(): v for k, v in crudo.items()}
    for campo, nombres in ALIAS.items():
        for nombre in nombres:
            if nombre in bajo and bajo[nombre] not in (None, ""):
                c[campo] = bajo[nombre]
                break
    for campo in ("from", "to"):  # admite {"name":..., "email":...} o listas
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


def leer_correos(ruta: str) -> list:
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
                    print(f"  ! línea {i} ignorada (JSON inválido): {e}", file=sys.stderr)
    return [normalizar_correo(c, i) for i, c in enumerate(crudos, 1)]


def main():
    ap = argparse.ArgumentParser(description="Clasifica y prioriza correos como tickets (Pista B).")
    ap.add_argument("--input", required=True, help="correos.jsonl (un correo por línea) o lista JSON")
    ap.add_argument("--profile", required=True, help="perfil_empresa.json (usa fecha_referencia_correos)")
    ap.add_argument("--output", default="output/", help="carpeta de salida")
    ap.add_argument("--rules", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "reglas.json"))
    ap.add_argument("--labels", default=None, help="CSV de etiquetas para la mini-evaluación")
    ap.add_argument("--no-ia", action="store_true", help="no usar Gemini; solo reglas")
    ap.add_argument("--max-llamadas", type=int, default=40)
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
    print(f"Leídos {len(correos)} correos · fecha de referencia {clf.ref} · {ia.estado()}")

    tickets = []
    for c in correos:
        t = clf.clasificar(c)
        sugerencia = None
        # Confidenciales e inyecciones NO salen hacia un servicio externo.
        if not set(t["flags"]) & {"confidential", "prompt_injection"}:
            sugerencia = ia.analizar(c, t["_cuerpo_limpio"])
            if sugerencia and t["source"] == "reglas" and t["confidence"] == "baja":
                t = clf.clasificar(c, sugerencia)
        if sugerencia and sugerencia.get("injection_attempt") and "prompt_injection" not in t["flags"]:
            t["flags"] += ["prompt_injection", "verify_before_acting"]
            t["rationale"] += "; la IA detectó un intento de dar instrucciones (revisar)"
        if sugerencia and sugerencia.get("summary"):
            t["summary"] = sugerencia["summary"]
            t["source"] = "reglas+ia" if t["source"] == "reglas" else t["source"]
        elif "confidential" in t["flags"]:
            t["summary"] = f"Asunto confidencial para {t['owner_team']} (contenido no procesado por IA)"
        else:
            t["summary"] = t["_asunto_limpio"][:140]
        tickets.append(t)

    clf.marcar_duplicados(correos, tickets)
    clf.resolver_hilos(correos, tickets)
    ia.guardar_cache()

    salidas = [
        reportes.escribir_tickets(tickets, args.output),
        reportes.escribir_cola(tickets, args.output, clf.ref, ia.estado()),
        reportes.escribir_borradores(tickets, args.output),
        reportes.escribir_tablero(tickets, args.output, clf.ref, ia.estado()),
    ]
    etiquetas = args.labels or os.path.join(os.path.dirname(os.path.abspath(args.input)), "etiquetas_dev.csv")
    if os.path.exists(etiquetas):
        ruta, ok, total = reportes.evaluar(tickets, etiquetas, args.output)
        salidas.append(ruta)
        print("Mini-evaluación: " + ", ".join(f"{c} {ok[c]}/{total[c]}" for c in ok if total[c]))

    conteo = {p: sum(1 for t in tickets if t["priority"] == p) for p in ("P1", "P2", "P3", "P4")}
    print("Prioridades: " + ", ".join(f"{p}={n}" for p, n in conteo.items()))
    print(ia.estado())
    for s in salidas:
        print(f"  → {s}")


if __name__ == "__main__":
    main()

import argparse
import datetime as dt
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from run import cargar_env, normalizar_correo, procesar
from triage.clasificador import Clasificador
from triage.explicar import NOMBRE_CATEGORIA, NOMBRE_PRIORIDAD, fecha_larga
from triage.llm import ClienteIA
from triage.reportes import alertas


def pedir(texto):
    print(texto)
    lineas = []
    while True:
        try:
            linea = input()
        except EOFError:
            break
        if linea.strip() == "":
            break
        lineas.append(linea)
    return " ".join(lineas)


def mostrar(t, ia):
    print()
    print("=" * 70)
    print(f"Prioridad:            {t['priority']} {NOMBRE_PRIORIDAD[t['priority']]}")
    print(f"Tipo de correo:       {NOMBRE_CATEGORIA[t['category']]}")
    print(f"Equipo responsable:   {t['owner_team']}")
    print(f"Fecha límite:         {fecha_larga(t['deadline']) or 'No tiene'}")
    print(f"Avisar a la jefatura: {'Sí' if t['escalate_to_direction'] else 'No'}")
    print(f"Alertas:              {', '.join(alertas(t)) or 'Ninguna'}")
    print(f"Resumen ({t['summary_source']}): {t['summary']}")
    if t.get("ai_next_step"):
        print(f"Siguiente paso (Gemini): {t['ai_next_step']}")
    if t.get("ai_category"):
        coincide = ("las reglas no tenían señales y se usó esta" if t.get("ai_decided_category")
                    else "coincide con las reglas" if t["ai_agrees"] else "no coincide con las reglas")
        print(f"Tipo según Gemini:    {NOMBRE_CATEGORIA[t['ai_category']]} ({coincide})")
    print("-" * 70)
    print("Explicado fácil:")
    print(f"  {t['simple_explanation']}")
    if t["evidence"]:
        print("Pruebas tomadas del correo:")
        for e in t["evidence"]:
            print(f"  {e['claim']}: \"{e['quote']}\"")
    if t.get("_borrador"):
        print(f"Borrador de respuesta ({t['_borrador_fuente']}):")
        print(f"  {t['_borrador']}")
    print("-" * 70)
    print(f"Inteligencia artificial: {ia.estado()}")
    print("=" * 70)


def main():
    ap = argparse.ArgumentParser(description="Prueba la herramienta con un solo correo.")
    ap.add_argument("--asunto")
    ap.add_argument("--cuerpo")
    ap.add_argument("--de", default="contacto@comercio-ejemplo.co")
    ap.add_argument("--fecha", default=None, help="fecha de referencia AAAA-MM-DD (por defecto la del perfil)")
    ap.add_argument("--profile", default=os.path.join(RAIZ, "data", "perfil_empresa.json"))
    ap.add_argument("--no-ia", action="store_true")
    ap.add_argument("--json", action="store_true", help="mostrar además el ticket en JSON")
    a = ap.parse_args()

    os.chdir(RAIZ)
    cargar_env()
    asunto = a.asunto or input("Asunto del correo: ")
    cuerpo = a.cuerpo or pedir("Cuerpo del correo (termina con una línea vacía):")
    with open(os.path.join(RAIZ, "config", "reglas.json"), encoding="utf-8") as f:
        reglas = json.load(f)
    with open(a.profile, encoding="utf-8") as f:
        perfil = json.load(f)
    if a.fecha:
        perfil["fecha_referencia_correos"] = a.fecha
    correo = normalizar_correo({"id": "prueba", "date": dt.datetime.now().isoformat(), "from": a.de,
                                "subject": asunto, "body": cuerpo}, 1)
    clf = Clasificador(reglas, perfil)
    ia = ClienteIA(os.path.join(RAIZ, "output", ".cache_ia.json"), 10, desactivar=a.no_ia)
    t = procesar([correo], clf, ia)[0]
    ia.guardar_cache()
    print(f"Fecha de referencia: {fecha_larga(clf.ref)}")
    mostrar(t, ia)
    if a.json:
        print(json.dumps({k: v for k, v in t.items() if not k.startswith("_")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

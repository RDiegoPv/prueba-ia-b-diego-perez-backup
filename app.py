import argparse
import datetime as dt
import json
import mimetypes
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)

from run import cargar_env, normalizar_correo, procesar
from triage.clasificador import Clasificador
from triage.llm import ClienteIA
from triage.reportes import datos_tablero

MAX_CUERPO = 20000
CANDADO = threading.Lock()


class Analizador:
    def __init__(self, ruta_salida, perfil, usar_ia):
        with open(os.path.join(RAIZ, "config", "reglas.json"), encoding="utf-8") as f:
            self.reglas = json.load(f)
        with open(perfil, encoding="utf-8") as f:
            self.perfil = json.load(f)
        self.salida = ruta_salida
        self.usar_ia = usar_ia
        self.contador = 0

    def analizar(self, datos):
        asunto = str(datos.get("asunto", "")).strip()[:300]
        cuerpo = str(datos.get("cuerpo", "")).strip()[:MAX_CUERPO]
        remitente = str(datos.get("de", "")).strip()[:200] or "remitente@desconocido.co"
        if not asunto and not cuerpo:
            return {"error": "Escribe al menos el asunto o el cuerpo del correo."}
        with CANDADO:
            self.contador += 1
            id_ = f"prueba{self.contador}"
            correo = normalizar_correo({"id": id_, "date": dt.datetime.now().isoformat(), "from": remitente,
                                        "subject": asunto, "body": cuerpo}, 1)
            clf = Clasificador(self.reglas, self.perfil)
            ia = ClienteIA(os.path.join(self.salida, ".cache_ia.json"), 4,
                           desactivar=not (self.usar_ia and datos.get("usar_ia", True)), espera=30, pausas=(3,))
            ticket = procesar([correo], clf, ia)[0]
            ia.guardar_cache()
        caso = datos_tablero([ticket], clf.ref)[0]
        caso["etiqueta"] = "Correo de prueba"
        caso["conversacion"] = "Escrito en la prueba en vivo"
        return {"caso": caso, "ia": ia.estado()}


def crear_manejador(analizador, carpeta):
    class Manejador(BaseHTTPRequestHandler):
        def _enviar(self, codigo, contenido, tipo):
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(contenido)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(contenido)

        def _json(self, codigo, datos):
            self._enviar(codigo, json.dumps(datos, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            ruta = self.path.split("?")[0].lstrip("/") or "tablero.html"
            if ruta == "api/estado":
                return self._json(200, {"en_vivo": True})
            if "/" in ruta or "\\" in ruta or ruta.startswith(".") or ruta.startswith("_"):
                return self._enviar(404, b"No encontrado", "text/plain; charset=utf-8")
            archivo = os.path.join(carpeta, ruta)
            if not os.path.isfile(archivo):
                return self._enviar(404, b"No encontrado", "text/plain; charset=utf-8")
            with open(archivo, "rb") as f:
                contenido = f.read()
            tipo = mimetypes.guess_type(archivo)[0] or "application/octet-stream"
            if tipo.startswith("text/"):
                tipo += "; charset=utf-8"
            self._enviar(200, contenido, tipo)

        def do_POST(self):
            if self.path != "/api/probar":
                return self._json(404, {"error": "Ruta no encontrada"})
            largo = int(self.headers.get("Content-Length") or 0)
            if largo <= 0 or largo > MAX_CUERPO * 2:
                return self._json(400, {"error": "El correo está vacío o es demasiado largo."})
            try:
                datos = json.loads(self.rfile.read(largo).decode("utf-8"))
            except ValueError:
                return self._json(400, {"error": "No se pudo leer el correo enviado."})
            try:
                self._json(200, analizador.analizar(datos))
            except Exception as e:
                self._json(500, {"error": f"No se pudo analizar el correo: {type(e).__name__}"})

        def log_message(self, formato, *args):
            if "/api/probar" in (args[0] if args else ""):
                print(f"  Correo analizado ({args[1] if len(args) > 1 else ''})")

    return Manejador


def main():
    ap = argparse.ArgumentParser(description="Abre el tablero con la prueba de correos en vivo.")
    ap.add_argument("--output", default=os.path.join(RAIZ, "output"))
    ap.add_argument("--profile", default=os.path.join(RAIZ, "data", "perfil_empresa.json"))
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-ia", action="store_true")
    ap.add_argument("--no-abrir", action="store_true", help="no abrir el navegador automáticamente")
    a = ap.parse_args()

    os.chdir(RAIZ)
    cargar_env()
    if not os.path.exists(os.path.join(a.output, "tablero.html")):
        sys.exit("Primero genera el tablero con: python run.py --input data/correos.jsonl "
                 "--profile data/perfil_empresa.json --output output/")
    analizador = Analizador(a.output, a.profile, not a.no_ia)
    servidor = ThreadingHTTPServer(("127.0.0.1", a.port), crear_manejador(analizador, os.path.abspath(a.output)))
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Tablero en vivo: {url}")
    print("Solo se puede abrir desde este computador. Para cerrarlo presiona Ctrl+C.")
    if not a.no_abrir:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nTablero cerrado.")


if __name__ == "__main__":
    main()

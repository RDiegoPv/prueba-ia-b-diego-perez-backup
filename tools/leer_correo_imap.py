import argparse
import email
import email.policy
import imaplib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from run import cargar_env
from tools.anonimizar import Anonimizador
from tools.importar_buzon import a_registro


def leer(host, usuario, clave, carpeta="INBOX", maximo=30, cliente=imaplib.IMAP4_SSL):
    imap = cliente(host)
    try:
        imap.login(usuario, clave)
        estado, _ = imap.select(carpeta, readonly=True)
        if estado != "OK":
            raise RuntimeError(f"No se pudo abrir la carpeta {carpeta}")
        _, datos = imap.search(None, "ALL")
        ids = datos[0].split()[-maximo:][::-1]
        mensajes = []
        for i in ids:
            _, partes = imap.fetch(i, "(BODY.PEEK[])")
            for p in partes:
                if isinstance(p, tuple):
                    mensajes.append(email.message_from_bytes(p[1], policy=email.policy.default))
        return mensajes
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(description="Lee tu correo en modo solo lectura (IMAP).")
    ap.add_argument("--max", type=int, default=30)
    ap.add_argument("--carpeta", default="INBOX")
    ap.add_argument("--anonimizar", action="store_true")
    ap.add_argument("--salida", default="privado/correos.jsonl")
    a = ap.parse_args()

    cargar_env()
    host = os.environ.get("EMAIL_IMAP_HOST", "imap.gmail.com")
    usuario = os.environ.get("EMAIL_USER")
    clave = os.environ.get("EMAIL_APP_PASSWORD")
    if not usuario or not clave:
        sys.exit("Falta EMAIL_USER o EMAIL_APP_PASSWORD en .env (ver .env.example).")

    mensajes = leer(host, usuario, clave, a.carpeta, a.max)
    anon = Anonimizador() if a.anonimizar else None
    os.makedirs(os.path.dirname(a.salida) or ".", exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        for n, m in enumerate(mensajes, 1):
            reg = a_registro(m, n)
            if anon:
                reg = anon.correo(reg)
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
    print(f"{len(mensajes)} correos leídos en modo solo lectura y guardados en {a.salida} (esta carpeta no se sube a GitHub)")


if __name__ == "__main__":
    main()

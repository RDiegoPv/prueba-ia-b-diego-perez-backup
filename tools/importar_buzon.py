"""Convierte TU propio buzón a correos.jsonl para probar la herramienta.

Formatos:
  - .mbox  (Gmail: takeout.google.com → Correo)
  - carpeta con archivos .eml (Outlook/Hotmail: arrastrar correos a una carpeta, o "Guardar como")

Uso:
  python tools/importar_buzon.py --mbox ruta/al/archivo.mbox --max 50
  python tools/importar_buzon.py --eml  ruta/carpeta_eml

La salida va a privado/correos.jsonl, que está en .gitignore: tus correos reales
NO se suben al repositorio. Luego:
  python run.py --input privado/correos.jsonl --profile data/perfil_empresa.json --output privado/output/ --no-ia
(usa --no-ia si no quieres que tus correos reales salgan hacia un servicio externo)
"""
import argparse
import email
import email.policy
import glob
import hashlib
import html
import json
import mailbox
import os
import re
from email.utils import parsedate_to_datetime


def texto_plano(msg) -> str:
    cuerpo = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
    if cuerpo is None:
        return ""
    try:
        contenido = cuerpo.get_content()
    except (LookupError, UnicodeDecodeError):
        contenido = cuerpo.get_payload(decode=True).decode("utf-8", "replace")
    if cuerpo.get_content_type() == "text/html":
        contenido = re.sub(r"<(script|style).*?</\1>", " ", contenido, flags=re.S | re.I)
        contenido = html.unescape(re.sub(r"<[^>]+>", " ", contenido))
    return re.sub(r"\s+", " ", contenido).strip()[:5000]


def a_registro(msg, n: int) -> dict:
    asunto = str(msg.get("subject", "") or "")
    refs = (msg.get("references") or msg.get("in-reply-to") or "").split()
    base = refs[0] if refs else re.sub(r"^((re|fw|fwd|rv)\s*:\s*)+", "", asunto, flags=re.I).lower()
    try:
        fecha = parsedate_to_datetime(msg.get("date")).isoformat()
    except (TypeError, ValueError):
        fecha = ""
    return {
        "id": f"m{n:04d}",
        "thread_id": "t" + hashlib.md5(base.encode("utf-8")).hexdigest()[:8],
        "date": fecha,
        "from": str(msg.get("from", "")),
        "to": str(msg.get("to", "")),
        "subject": asunto,
        "body": texto_plano(msg),
    }


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--mbox")
    g.add_argument("--eml")
    ap.add_argument("--max", type=int, default=100)
    ap.add_argument("--salida", default="privado/correos.jsonl")
    a = ap.parse_args()

    mensajes = []
    if a.mbox:
        for m in mailbox.mbox(a.mbox, factory=lambda f: email.message_from_binary_file(f, policy=email.policy.default)):
            mensajes.append(m)
            if len(mensajes) >= a.max:
                break
    else:
        for ruta in sorted(glob.glob(os.path.join(a.eml, "*.eml")))[: a.max]:
            with open(ruta, "rb") as f:
                crudo = f.read()
            if crudo.startswith(b"\xef\xbb\xbf"):  # quitar BOM si el archivo lo trae
                crudo = crudo[3:]
            mensajes.append(email.message_from_bytes(crudo, policy=email.policy.default))

    os.makedirs(os.path.dirname(a.salida) or ".", exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        for i, m in enumerate(mensajes, 1):
            f.write(json.dumps(a_registro(m, i), ensure_ascii=False) + "\n")
    print(f"{len(mensajes)} correos → {a.salida} (no se sube a GitHub)")


if __name__ == "__main__":
    main()

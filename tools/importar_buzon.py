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


def texto_plano(msg):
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


def a_registro(msg, n):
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
    ap.add_argument("--anonimizar", action="store_true", help="reemplaza correos, enlaces, números y montos")
    a = ap.parse_args()
    anon = None
    if a.anonimizar:
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from tools.anonimizar import Anonimizador
        anon = Anonimizador()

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
            if crudo.startswith(b"\xef\xbb\xbf"):
                crudo = crudo[3:]
            mensajes.append(email.message_from_bytes(crudo, policy=email.policy.default))

    os.makedirs(os.path.dirname(a.salida) or ".", exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        for i, m in enumerate(mensajes, 1):
            reg = a_registro(m, i)
            f.write(json.dumps(anon.correo(reg) if anon else reg, ensure_ascii=False) + "\n")
    print(f"{len(mensajes)} correos guardados en {a.salida} (esta carpeta no se sube a GitHub)")


if __name__ == "__main__":
    main()

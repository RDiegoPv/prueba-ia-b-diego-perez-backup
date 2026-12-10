import re


class Anonimizador:
    def __init__(self):
        self.mapa = {}

    def _alias_correo(self, m):
        correo = m.group(0).lower()
        dominio = correo.split("@")[1]
        if correo not in self.mapa:
            self.mapa[correo] = f"persona{len(self.mapa) + 1}@{'empresa' if '.' in dominio else 'anon'}.example"
        return self.mapa[correo]

    def texto(self, s):
        if not s:
            return s
        s = re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", self._alias_correo, s)
        s = re.sub(r"https?://\S+", "[enlace]", s)
        s = re.sub(r"(?<![\w.])(\+?\d[\d\s.-]{6,}\d)(?![\w])", "[número]", s)
        s = re.sub(r"(USD|COP|\$)\s?[\d.,]+", r"\1 [monto]", s)
        return s

    def correo(self, c):
        c = dict(c)
        for campo in ("from", "to", "subject", "body"):
            c[campo] = self.texto(c.get(campo, ""))
        return c

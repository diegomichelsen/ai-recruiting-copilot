"""Normalização de texto, e-mail, telefone e nomes (base da extração e da deduplicação)."""

from __future__ import annotations

import re
import unicodedata

OCR_DIGITO = str.maketrans({"0": "o", "1": "l", "5": "s", "4": "a", "3": "e"})


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def palavras(texto: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalizar(texto))


def corrigir_ocr(texto: str) -> str:
    """Desfaz trocas típicas do OCR dentro de palavras ('ca1xa' → 'calxa' não; 'atendiment0' → 'atendimento').

    Só mexe em tokens majoritariamente alfabéticos: datas (03/2019), escalas (6x1, 12x36) e NR-11 ficam intactos.
    """
    def troca(m: re.Match) -> str:
        tok = m.group(0)
        letras = sum(c.isalpha() for c in tok)
        digitos = sum(c.isdigit() for c in tok)
        return tok.translate(OCR_DIGITO) if digitos and letras > digitos and len(tok) > 3 else tok

    return re.sub(r"[A-Za-zÀ-ÿ0-9]+", troca, texto)


def email_canonico(email: str | None) -> str:
    return (email or "").strip().lower()


def telefone_e164(fone: str | None) -> str:
    """'(41) 98765-4321', '+55 41 98765-4321' e '41987654321' viram '+5541987654321'."""
    d = re.sub(r"\D", "", fone or "")
    if not d:
        return ""
    if not d.startswith("55") or len(d) <= 11:
        d = "55" + d
    return "+" + d


def chave_nome(nome: str) -> str:
    """Primeiro + último nome, sem acento: 'Ana Paula Souza' e 'Ana Souza' casam."""
    p = palavras(nome)
    return f"{p[0]} {p[-1]}" if len(p) >= 2 else (p[0] if p else "")


def primeiro_nome(nome: str) -> str:
    p = str(nome or "").split()
    return p[0].capitalize() if p else ""

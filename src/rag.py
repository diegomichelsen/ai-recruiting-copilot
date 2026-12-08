"""
RAG sobre as vagas, a política de contratação e o banco de perguntas (data/base_conhecimento/*.md), com citação de fonte.

- Cada seção "## " de cada arquivo vira um trecho indexado (BM25, sem dependências externas).
- `buscar()` devolve os trechos mais relevantes com a citação ("vagas.md › VG-01 · Operador(a) de caixa").
- A nota cita a seção da vaga e da política que justifica cada requisito; as perguntas de entrevista
  vêm do banco de perguntas recuperado por competência (sem texto inventado).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from src.texto import palavras

STOP = set("""a o as os um uma de do da dos das em no na nos nas por para com sem e ou que se ao aos sua seu suas seus mais menos
ate tambem cada como quando onde esta este essa esse isso pela pelo pelas pelos ja nao sim ser tem foi sao vale valem""".split())


def tokens(texto: str) -> list[str]:
    saida = []
    for t in palavras(texto):
        if t in STOP or len(t) < 2:
            continue
        if len(t) > 3 and t.endswith("s") and not t.isdigit():
            t = t[:-1]
        saida.append(t[:6])  # radical simples: "logística"/"logístico" → "logist"
    return saida


@dataclass
class Trecho:
    fonte: str
    titulo: str
    texto: str
    toks: list[str]

    @property
    def citacao(self) -> str:
        return f"{self.fonte} › {self.titulo}"


class BaseConhecimento:
    def __init__(self, pasta: Path, limiar: float = 1.0, top_k: int = 3):
        self.limiar, self.top_k = limiar, top_k
        self.trechos: list[Trecho] = []
        for arq in sorted(Path(pasta).glob("*.md")):
            for bloco in re.split(r"^## ", arq.read_text(encoding="utf-8"), flags=re.M)[1:]:
                titulo, _, corpo = bloco.partition("\n")
                corpo = corpo.strip()
                self.trechos.append(Trecho(arq.name, titulo.strip(), corpo, tokens(titulo + " " + corpo)))
        n = len(self.trechos)
        self.media = sum(len(t.toks) for t in self.trechos) / max(n, 1)
        df: dict[str, int] = {}
        for t in self.trechos:
            for tok in set(t.toks):
                df[tok] = df.get(tok, 0) + 1
        self.idf = {tok: math.log(1 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}

    def _bm25(self, consulta: list[str], t: Trecho, k1: float = 1.4, b: float = 0.75) -> float:
        s = 0.0
        for tok in set(consulta):
            f = t.toks.count(tok)
            if f:
                s += self.idf.get(tok, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * len(t.toks) / self.media))
        return s

    def buscar(self, consulta: str, arquivo: str | None = None, top_k: int | None = None) -> list[dict]:
        q = tokens(consulta)
        notas = sorted(((self._bm25(q, t), t) for t in self.trechos if not arquivo or t.fonte == arquivo), key=lambda x: -x[0])
        return [{"fonte": t.fonte, "titulo": t.titulo, "citacao": t.citacao, "texto": t.texto, "score": round(s, 2)}
                for s, t in notas[: top_k or self.top_k] if s >= self.limiar]

    def trecho(self, citacao: str) -> Trecho | None:
        return next((t for t in self.trechos if t.citacao == citacao), None)

    def frases(self, citacao: str) -> list[str]:
        t = self.trecho(citacao)
        return [f.strip() for f in re.split(r"(?<=[.!?])\s+", t.texto) if f.strip()] if t else []

    def fundamentada(self, frases: list[str], fontes: list[str], minimo: float = 0.8) -> bool:
        """True se cada frase tem ≥ `minimo` dos seus termos nos trechos citados (mede alucinação)."""
        base: set[str] = set()
        for c in fontes:
            t = self.trecho(c)
            if t:
                base |= set(t.toks)
        if not base:
            return False
        for frase in frases:
            toks = set(tokens(frase))
            if toks and len(toks & base) / len(toks) < minimo:
                return False
        return True

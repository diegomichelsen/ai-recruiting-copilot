"""
Conectores das fontes de currículos (simulados na demo, mesma interface de um conector real).

Cada conector lê registros publicados numa janela de tempo (desde, até]. O motor chama com retry e
backoff; o cursor da fonte só avança quando a leitura dá certo, então uma falha não perde registro:
o próximo ciclo relê a janela pendente. A janela tem sobreposição (SOBREPOSICAO_MIN) para pegar
registro atrasado, e a reentrega resultante é barrada pela idempotência (fonte + id de origem).

Fontes: caixa de e-mail vagas@ (IMAP em produção), página de carreiras (formulário), pasta do Drive
com currículos em papel digitalizados nas lojas (OCR) e o banco de talentos de processos anteriores.
"""

from __future__ import annotations

import csv
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("recrutamento")

FONTES = {
    "email": {"nome": "E-mail vagas@", "campo_data": "recebido_em", "detalhe": "candidaturas com currículo anexo (PDF, DOCX, foto) e pedidos LGPD",
              "base_legal": "procedimentos preliminares (art. 7º, V)"},
    "formulario": {"nome": "Página de carreiras", "campo_data": "enviado_em", "detalhe": "formulário com vaga, contato, preferência de horário e consentimento",
                   "base_legal": "procedimentos preliminares (art. 7º, V)"},
    "drive": {"nome": "Drive das lojas", "campo_data": "digitalizado_em", "detalhe": "currículos em papel entregues nas lojas, digitalizados (OCR)",
              "base_legal": "termo de consentimento assinado"},
    "banco_talentos": {"nome": "Banco de talentos", "campo_data": "importado_em", "detalhe": "candidatos de processos anteriores, com data do consentimento",
                       "base_legal": "consentimento (art. 7º, I)"},
}


class ErroFonte(Exception):
    pass


def data(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


@dataclass
class Dados:
    """Tudo que os conectores, a agenda e a equidade leem. Na avaliação, cada caso monta o seu."""

    registros: dict[str, list[dict]]
    agenda: dict = field(default_factory=lambda: {"pessoas": {}, "ocupado": []})
    autodeclaracao: dict[str, dict] = field(default_factory=dict)
    incidentes: list[dict] = field(default_factory=list)


def carregar_dados(pasta_dados: Path) -> Dados:
    pasta = Path(pasta_dados) / "fontes"
    registros = {}
    for nome in FONTES:
        regs = json.loads((pasta / f"{nome}.json").read_text(encoding="utf-8"))
        faltando = [r for r in regs if not r.get("id_origem") or not r.get(FONTES[nome]["campo_data"])]
        if faltando:
            log.warning("%s: %d registros sem id de origem ou data foram descartados", nome, len(faltando))
        registros[nome] = [r for r in regs if r not in faltando]
    agenda = json.loads((Path(pasta_dados) / "agenda.json").read_text(encoding="utf-8"))
    auto = {}
    caminho = Path(pasta_dados) / "autodeclaracao.csv"
    if caminho.exists():
        with caminho.open(encoding="utf-8") as f:
            auto = {r["email"]: r for r in csv.DictReader(f)}
    inc = pasta / "incidentes.json"
    incidentes = json.loads(inc.read_text(encoding="utf-8"))["falhas"] if inc.exists() else []
    return Dados(registros, agenda, auto, incidentes)


class Conector:
    def __init__(self, nome: str, registros: list[dict], incidentes: list[dict]):
        self.nome, self.meta = nome, FONTES[nome]
        self.registros = registros
        # falhas restantes por ciclo (o contador cai a cada tentativa: falha transitória some no retry)
        self._falhas = {i["ciclo"]: [i["falhas_seguidas"], i["erro"]] for i in incidentes if i["fonte"] == nome}

    def buscar(self, desde: datetime | None, ate: datetime, ciclo: int) -> list[dict]:
        falha = self._falhas.get(ciclo)
        if falha and falha[0] > 0:
            falha[0] -= 1
            raise ErroFonte(falha[1])
        campo = self.meta["campo_data"]
        return [{**r, "fonte": self.nome} for r in self.registros if (desde is None or data(r[campo]) > desde) and data(r[campo]) <= ate]


def buscar_com_retry(conector: Conector, desde, ate, ciclo: int, tentativas: int, espera_ms: int, evento=None) -> tuple[list[dict] | None, int, str | None]:
    """Devolve (registros, tentativas usadas, erro). Backoff exponencial: espera, 2×espera, 4×espera…"""
    erro = None
    for t in range(1, tentativas + 1):
        try:
            return conector.buscar(desde, ate, ciclo), t, None
        except ErroFonte as e:
            erro = str(e)
            if evento:
                evento(f"{conector.meta['nome']}: tentativa {t}/{tentativas} falhou ({erro})", "WARNING")
            if t < tentativas and espera_ms:
                time.sleep(espera_ms * 2 ** (t - 1) / 1000)
    return None, tentativas, erro

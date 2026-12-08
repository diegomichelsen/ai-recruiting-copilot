"""Configuração 12-factor: tudo vem de variável de ambiente, com padrão seguro para a demo."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

VERSAO = "1.0.0"
RAIZ = Path(__file__).resolve().parent.parent


def _float(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, padrao))
    except ValueError:
        return padrao


def _int(nome: str, padrao: int) -> int:
    return int(_float(nome, padrao))


@dataclass(frozen=True)
class Config:
    """Parâmetros do copiloto. Caminhos relativos partem da raiz do repositório."""

    pasta_dados: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DADOS", RAIZ / "data")))
    pasta_saida: Path = field(default_factory=lambda: Path(os.getenv("PASTA_SAIDA", RAIZ / "output")))
    pasta_docs: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DOCS", RAIZ / "docs")))
    banco: str = field(default_factory=lambda: os.getenv("BANCO_SQLITE", ""))  # vazio = output/recrutamento.db
    # Janela de captação: o agendador roda a cada N horas; a sobreposição evita perder registro atrasado
    intervalo_horas: int = field(default_factory=lambda: _int("INTERVALO_HORAS", 6))
    sobreposicao_min: int = field(default_factory=lambda: _int("SOBREPOSICAO_MIN", 60))
    tentativas_fonte: int = field(default_factory=lambda: _int("TENTATIVAS_FONTE", 3))
    espera_retry_ms: int = field(default_factory=lambda: _int("ESPERA_RETRY_MS", 0))  # backoff base (0 na demo)
    # Faixas da nota 0-100 (abaixo de FAIXA_B vai para revisão humana; a IA nunca reprova)
    faixa_a: int = field(default_factory=lambda: _int("FAIXA_A", 75))   # prioridade: entrevistar
    faixa_b: int = field(default_factory=lambda: _int("FAIXA_B", 55))   # potencial: avaliar
    min_ocr: float = field(default_factory=lambda: _float("MIN_CONFIANCA_OCR", 0.7))  # abaixo: pessoa confere a leitura
    # LGPD
    retencao_dias: int = field(default_factory=lambda: _int("RETENCAO_DIAS", 180))  # banco de talentos sem atualização
    # Agenda de entrevistas
    duracao_entrevista_min: int = field(default_factory=lambda: _int("DURACAO_ENTREVISTA_MIN", 30))
    antecedencia_horas: int = field(default_factory=lambda: _int("ANTECEDENCIA_HORAS", 24))
    horarios_propostos: int = field(default_factory=lambda: _int("HORARIOS_PROPOSTOS", 3))
    janela_agenda_dias: int = field(default_factory=lambda: _int("JANELA_AGENDA_DIAS", 7))  # dias úteis à frente
    # Tempo economizado (estimativa: parâmetros explícitos, ajuste à sua operação)
    min_triagem_manual: float = field(default_factory=lambda: _float("MIN_TRIAGEM_MANUAL", 6))     # ler e classificar 1 currículo
    min_revisao_copiloto: float = field(default_factory=lambda: _float("MIN_REVISAO_COPILOTO", 1.5))  # conferir a nota explicada
    min_agenda_manual: float = field(default_factory=lambda: _float("MIN_AGENDA_MANUAL", 15))      # e-mails até fechar o horário
    min_agenda_copiloto: float = field(default_factory=lambda: _float("MIN_AGENDA_COPILOTO", 1))
    # RAG
    limiar_rag: float = field(default_factory=lambda: _float("LIMIAR_RAG", 1.0))
    # Gate da avaliação automática (CI falha abaixo disso)
    min_acerto_faixa: float = field(default_factory=lambda: _float("MIN_ACERTO_FAIXA", 0.85))
    min_razao_equidade: float = field(default_factory=lambda: _float("MIN_RAZAO_EQUIDADE", 0.8))  # regra dos 4/5 (monitoramento)
    # Integrações (sem valor: simuladas, sem quebrar o job)
    ambiente: str = field(default_factory=lambda: os.getenv("AMBIENTE", "local"))
    n8n_webhook_base: str = field(default_factory=lambda: os.getenv("N8N_WEBHOOK_BASE", "http://localhost:5678/webhook"))
    slack_webhook_url: str = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL", ""))
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_porta: int = field(default_factory=lambda: _int("SMTP_PORTA", 587))
    smtp_usuario: str = field(default_factory=lambda: os.getenv("SMTP_USUARIO", ""))
    smtp_senha: str = field(default_factory=lambda: os.getenv("SMTP_SENHA", ""))
    email_relatorio: str = field(default_factory=lambda: os.getenv("EMAIL_RELATORIO", "rh@sabia.exemplo"))
    atraso_demo_ms: int = field(default_factory=lambda: _int("DEMO_ATRASO_MS", 0))

    @property
    def pasta_fontes(self) -> Path:
        return self.pasta_dados / "fontes"

    @property
    def pasta_base(self) -> Path:
        return self.pasta_dados / "base_conhecimento"

    @property
    def caminho_banco(self) -> str:
        return self.banco or str(self.pasta_saida / "recrutamento.db")

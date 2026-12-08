"""
Observabilidade: execução cronometrada por etapa, log de eventos e log estruturado (JSON por linha).

- `Execucao.evento()` registra mensagens com tempo relativo, etapa e ciclo (vão para o painel e para o log).
- `with ex.etapa("nome")` mede a duração de cada etapa; `resumo_etapas()` soma por etapa (ms, chamadas).
- `LogEstruturado` grava output/auditoria.jsonl (uma decisão por candidatura por linha, sem dado pessoal além
  do necessário), pronto para Loki/Datadog/CloudWatch.
- `enviar_alerta()` manda para o Slack quando SLACK_WEBHOOK_URL existe; sem ela o envio é simulado.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("recrutamento")


class Execucao:
    def __init__(self, silencioso: bool = False):
        self.silencioso = silencioso  # a avaliação roda dezenas de motores: não polui o log da execução
        self.inicio = time.perf_counter()
        self.etapas: list[dict] = []
        self.eventos: list[dict] = []
        self.ciclo: int | None = None
        self._etapa_atual = "início"
        self._lock = threading.Lock()

    def evento(self, mensagem: str, nivel: str = "INFO", **extra) -> None:
        with self._lock:
            self.eventos.append({"t": round((time.perf_counter() - self.inicio) * 1000), "etapa": self._etapa_atual, "ciclo": self.ciclo,
                                 "nivel": nivel, "msg": mensagem, **extra})
        if not self.silencioso:
            log.log(getattr(logging, nivel, logging.INFO), "[%s] %s", self._etapa_atual, mensagem)

    @contextmanager
    def etapa(self, nome: str):
        anterior, self._etapa_atual = self._etapa_atual, nome
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.etapas.append({"etapa": nome, "ciclo": self.ciclo, "ms": round((time.perf_counter() - t0) * 1000, 2)})
            self._etapa_atual = anterior

    def resumo_etapas(self) -> list[dict]:
        soma: dict[str, dict] = {}
        for e in self.etapas:
            s = soma.setdefault(e["etapa"], {"etapa": e["etapa"], "ms": 0.0, "chamadas": 0})
            s["ms"] += e["ms"]
            s["chamadas"] += 1
        return [{**s, "ms": round(s["ms"], 1)} for s in soma.values()]

    @property
    def duracao_ms(self) -> int:
        return round((time.perf_counter() - self.inicio) * 1000)


class LogEstruturado:
    def __init__(self, caminho: Path | None):
        self.caminho = caminho
        self._lock = threading.Lock()
        if caminho:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text("", encoding="utf-8")

    def __call__(self, registro: dict) -> None:
        if not self.caminho:
            return
        with self._lock, self.caminho.open("a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")


def enviar_alerta(mensagem: str, slack_webhook_url: str) -> str:
    """Retorna 'slack' quando enviado ou 'simulado' quando não há webhook (ou ele falhou)."""
    if not slack_webhook_url:
        return "simulado"
    try:
        import httpx

        httpx.post(slack_webhook_url, json={"text": f":busts_in_silhouette: Recrutamento · {mensagem}"}, timeout=10).raise_for_status()
        return "slack"
    except Exception as erro:  # noqa: BLE001
        log.warning("Falha ao enviar alerta ao Slack (%s): registrado como simulado", erro)
        return "simulado"

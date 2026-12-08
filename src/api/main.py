"""
API do copiloto de recrutamento: as etapas do ciclo expostas para o n8n, as decisões do RH e o simulador ao vivo.

    uvicorn src.api.main:app --port 8000
        http://localhost:8000/painel/   painel do RH (▶ Executar dispara os ciclos pelos webhooks do n8n)
        http://localhost:8000/docs      Swagger

Fluxo ao vivo: o simulador chama /simulador/disparar → para cada janela de 6 h ele chama o webhook do
n8n (/webhook/recrutamento) → o workflow chama /ciclo/abrir, /ciclo/{n}/captar … /ciclo/{n}/fechar e,
se houver prioridade ou fonte com falha, /alertas/enviar. No fim, o webhook /relatorios gera e envia
os relatórios. O painel acompanha lendo /estado. Sem n8n no ar, o mesmo fluxo roda direto na API.
A IA nunca decide: avançar, guardar no banco de talentos ou não seguir exigem o nome de uma pessoa.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.avaliacao import avaliar
from src.config import VERSAO, Config
from src.copiloto import montar_motor, montar_payload, rh_trabalha
from src.motor import ETAPAS, FILA, ErroFluxo, Motor
from src.observabilidade import Execucao
from src.relatorios import gerar_relatorios
from src.simulacao import trabalhar_fila

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("recrutamento")

CFG = Config()
app = FastAPI(title="Copiloto de recrutamento", version=VERSAO,
              description="Triagem de currículos com nota explicada, fila do RH, agenda de entrevistas e LGPD. Etapas expostas para o n8n. Dados 100% fictícios.")
_estado: dict[str, Any] = {"motor": None, "ex": None, "relatorios": {}, "entregas": [], "avaliacao": None,
                           "execucao": {"rodando": False, "modo": None, "inicio": None, "fim": None, "ciclo": None}}
_lock = threading.Lock()


def motor() -> Motor:
    with _lock:
        if _estado["motor"] is None:
            _estado["ex"] = Execucao()
            _estado["motor"] = montar_motor(CFG, _estado["ex"], reiniciar=False)
        return _estado["motor"]


def agora_simulado(m: Motor) -> str:
    """Hora 'de negócio' da demo: o fim da última janela processada (decisões humanas entram nessa linha do tempo)."""
    ciclos = m.banco.ciclos()
    fim = datetime.fromisoformat(ciclos[-1]["fim"]) if ciclos else m.inicio
    return (fim - timedelta(minutes=30)).isoformat(timespec="seconds")


# ---------------------------------------------------------------- modelos
class Abrir(BaseModel):
    ciclo: int | None = Field(None, description="janela a processar; vazio = próxima pendente (uso do agendador)")


class Decisao(BaseModel):
    por: str = Field(description="nome de quem decide (obrigatório: a IA não decide)")


class NaoSeguir(Decisao):
    motivo: str = Field(min_length=10, max_length=500, description="motivo ligado aos requisitos da vaga")


class Anotacao(Decisao):
    texto: str = Field(min_length=1, max_length=1000)


class Confirmacao(BaseModel):
    opcao: int = Field(ge=0, description="índice do horário escolhido")
    por: str = "candidato"


class Exclusao(BaseModel):
    email: str


class AlertaRef(BaseModel):
    ciclo: int


class Disparo(BaseModel):
    reiniciar: bool = True
    atraso_ms: int | None = None
    via_n8n: bool = True


@app.get("/health")
def health() -> dict:
    m = motor()
    return {"status": "ok", "versao": VERSAO, "resumidor": m.resumidor.nome if m.resumidor else "explicação determinística", "banco": m.banco.caminho}


# ---------------------------------------------------------------- etapas chamadas pelo n8n
def _etapa(fn, *args):
    try:
        return fn(*args)
    except ErroFluxo as e:
        raise HTTPException(409, str(e)) from e


@app.post("/ciclo/abrir", tags=["n8n"])
def abrir(corpo: Abrir | None = None) -> dict:
    r = motor().abrir((corpo or Abrir()).ciclo)
    _estado["execucao"]["ciclo"] = r.get("ciclo")
    return r


@app.post("/ciclo/{n}/{etapa}", tags=["n8n"])
def etapa(n: int, etapa: str) -> dict:
    if etapa not in ETAPAS:
        raise HTTPException(404, f"Etapa desconhecida: {etapa}. Use {', '.join(ETAPAS)}")
    m = motor()
    if etapa == "fechar":
        return _etapa(m.fechar, n, False)
    return _etapa(getattr(m, etapa), n)


@app.post("/alertas/enviar", tags=["n8n"])
def alertas_enviar(ref: AlertaRef) -> dict:
    m = motor()
    enviados = [m.enviar_alerta(a, " via n8n") for a in m.alertas if a["ciclo"] == ref.ciclo and a["modo"] == "pendente"]
    return {"enviados": len(enviados), "alertas": enviados}


@app.post("/alertas/falha-fluxo", tags=["n8n"])
def falha_fluxo(corpo: dict[str, Any]) -> dict:
    """Chamado pelo workflow de erro do n8n (Error Trigger) quando qualquer nó do ciclo falha de vez."""
    m = motor()
    wf = (corpo.get("workflow") or {}).get("name", "workflow")
    erro = ((corpo.get("execution") or {}).get("error") or {}).get("message", "erro sem mensagem")
    a = {"ciclo": _estado["execucao"].get("ciclo"), "tipo": "falha_fluxo", "mensagem": f"n8n: {wf} falhou ({erro})", "modo": "pendente"}
    m.alertas.append(a)
    return m.enviar_alerta(a, " via n8n")


@app.post("/relatorios/{tipo}", tags=["n8n"])
def relatorio(tipo: str, enviar: bool = True) -> dict:
    if tipo not in ("diario", "semanal"):
        raise HTTPException(404, "Use diario ou semanal")
    m = motor()
    if not m.banco.ciclos():
        raise HTTPException(409, "Nenhum ciclo processado ainda")
    # ao vivo, os relatórios vão para output/relatorios (o docs/ guarda a última execução publicada)
    rel, entregas = gerar_relatorios(montar_payload(m, _estado["ex"]), replace(CFG, pasta_docs=CFG.pasta_saida), enviar, tipos=(tipo,))
    _estado["relatorios"][tipo] = {**rel[tipo], "html": f"/output/relatorios/{tipo}.html", "pdf": f"/output/relatorios/{tipo}.pdf"}
    _estado["entregas"] = [e for e in _estado["entregas"] if tipo not in e.get("arquivo", "")] + entregas
    m.ex.evento(f"Relatório {'diário' if tipo == 'diario' else 'semanal'} gerado via n8n (HTML + PDF) · e-mail: {entregas[0]['modo'] if entregas else 'não enviado'}")
    return {"tipo": tipo, "periodo": rel[tipo]["periodo"], "kpis": rel[tipo]["kpis"], "html": _estado["relatorios"][tipo]["html"],
            "pdf": _estado["relatorios"][tipo]["pdf"], "email": entregas[0]["modo"] if entregas else None}


# ---------------------------------------------------------------- fila e decisões do RH
@app.get("/candidaturas", tags=["rh"])
def listar(vaga: str | None = None, faixa: str | None = None, status: str | None = None) -> list[dict]:
    filtros = {k: v for k, v in {"vaga_id": vaga, "faixa": faixa, "status": status}.items() if v}
    return motor().banco.candidaturas(**filtros)


@app.get("/fila", tags=["rh"])
def fila() -> list[dict]:
    return sorted([c for c in motor().banco.candidaturas() if c["status"] in FILA], key=lambda c: -(c["nota"] or 0))


@app.get("/candidaturas/{cid}", tags=["rh"])
def candidatura(cid: str) -> dict:
    m = motor()
    c = m.banco.candidatura(cid)
    if not c:
        raise HTTPException(404, "Candidatura não encontrada")
    return {**c, "historico": m.banco.historico(cid), "entrevista": m.banco.entrevista_de(cid)}


def _acao(fn, cid, *args):
    try:
        return fn(cid, *args)
    except KeyError as e:
        raise HTTPException(404, "Não encontrado") from e
    except ErroFluxo as e:
        raise HTTPException(409, str(e)) from e


@app.post("/candidaturas/{cid}/avancar", tags=["rh"])
def avancar(cid: str, d: Decisao) -> dict:
    """Aprova a entrevista; no próximo ciclo o copiloto propõe horários livres ao candidato."""
    m = motor()
    return _acao(m.avancar, cid, d.por, agora_simulado(m))


@app.post("/candidaturas/{cid}/banco-talentos", tags=["rh"])
def banco_talentos(cid: str, d: Decisao) -> dict:
    m = motor()
    return _acao(m.guardar_banco, cid, d.por, agora_simulado(m))


@app.post("/candidaturas/{cid}/nao-seguir", tags=["rh"])
def nao_seguir(cid: str, d: NaoSeguir) -> dict:
    """Só uma pessoa encerra uma candidatura, com motivo ligado aos requisitos (409 se 'por' não for uma pessoa)."""
    m = motor()
    return _acao(m.nao_seguir, cid, d.por, agora_simulado(m), d.motivo)


@app.post("/candidaturas/{cid}/conferir-extracao", tags=["rh"])
def conferir(cid: str, d: Decisao) -> dict:
    m = motor()
    return _acao(m.conferir_extracao, cid, d.por, agora_simulado(m))


@app.post("/candidaturas/{cid}/anotacoes", tags=["rh"])
def anotar(cid: str, a: Anotacao) -> dict:
    m = motor()
    return _acao(m.anotar, cid, a.texto, a.por, agora_simulado(m))


@app.post("/entrevistas/{eid}/confirmar", tags=["rh"])
def confirmar(eid: str, c: Confirmacao) -> dict:
    m = motor()
    return _acao(m.confirmar_horario, eid, c.opcao, agora_simulado(m), None, c.por)


@app.post("/lgpd/exclusao", tags=["lgpd"])
def exclusao(e: Exclusao) -> dict:
    """Pedido do titular: anonimiza dados, encerra candidaturas e cancela entrevistas. Fica no registro LGPD."""
    m = motor()
    return m.excluir_titular(e.email, agora_simulado(m))


@app.get("/lgpd/registro", tags=["lgpd"])
def registro_lgpd() -> list[dict]:
    return motor().banco.lgpd()


# ---------------------------------------------------------------- simulador
def _n8n_disponivel() -> bool:
    try:
        return httpx.get(CFG.n8n_webhook_base.replace("/webhook", "/healthz"), timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _rodar(d: Disparo, via_n8n: bool) -> None:
    m, ex = motor(), _estado["ex"]
    atraso = (CFG.atraso_demo_ms if d.atraso_ms is None else d.atraso_ms) / 1000
    cliente = httpx.Client(timeout=120)
    try:
        ex.evento(f"Simulação ao vivo: {len(m.janelas)} janelas de {CFG.intervalo_horas} h " + ("pelo webhook do n8n" if via_n8n else "direto na API (n8n fora do ar)"))
        for n in m.janelas:
            _estado["execucao"]["ciclo"] = n
            if via_n8n:
                cliente.post(f"{CFG.n8n_webhook_base}/recrutamento", json={"ciclo": n}).raise_for_status()
            else:
                m.rodar_ciclo(n)
            dia = rh_trabalha(m, n)
            if dia:
                trabalhar_fila(m, dia)
            time.sleep(atraso)
        for tipo in ("diario", "semanal"):
            if via_n8n:
                cliente.post(f"{CFG.n8n_webhook_base}/relatorios", json={"tipo": tipo}).raise_for_status()
            else:
                relatorio(tipo)
    except Exception:  # noqa: BLE001
        log.exception("Falha na simulação")
        ex.evento("Simulação interrompida por erro (veja o log da API)", "ERROR")
    finally:
        cliente.close()
        _estado["execucao"].update(rodando=False, fim=time.time())


@app.post("/simulador/disparar", tags=["simulador"])
def disparar(d: Disparo | None = None) -> dict:
    d = d or Disparo()
    if _estado["execucao"]["rodando"]:
        raise HTTPException(409, "Simulação já em andamento")
    m = motor()
    if d.reiniciar:
        _estado["ex"] = Execucao()
        m.ex = _estado["ex"]
        m.reiniciar()
        _estado["relatorios"], _estado["entregas"] = {}, []
    via_n8n = d.via_n8n and _n8n_disponivel()
    _estado["execucao"].update(rodando=True, modo="n8n" if via_n8n else "api", inicio=time.time(), fim=None, ciclo=None)
    threading.Thread(target=_rodar, args=(d, via_n8n), daemon=True).start()
    return {"iniciado": True, "via_n8n": via_n8n, "ciclos": len(m.janelas)}


@app.get("/estado", tags=["simulador"])
def estado() -> dict:
    m = motor()
    if _estado["avaliacao"] is None:
        _estado["avaliacao"] = avaliar(CFG)
    p = montar_payload(m, _estado["ex"], _estado["relatorios"], _estado["avaliacao"], _estado["entregas"], parcial=_estado["execucao"]["rodando"])
    p["execucao"] = dict(_estado["execucao"])
    return p


CFG.pasta_saida.mkdir(parents=True, exist_ok=True)
app.mount("/output", StaticFiles(directory=str(CFG.pasta_saida)), name="output")
app.mount("/painel", StaticFiles(directory=str(CFG.pasta_docs), html=True), name="painel")


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/painel/")

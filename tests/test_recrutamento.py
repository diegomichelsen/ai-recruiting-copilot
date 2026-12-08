"""Uma regra de negócio por teste. Dados fictícios de data/ e casos de data/avaliacao.json."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

os.environ.setdefault("MODO_IA", "simulado")

from src import agenda as ag  # noqa: E402
from src.avaliacao import agenda_aval, avaliar, rodar  # noqa: E402
from src.config import Config  # noqa: E402
from src.copiloto import montar_motor, montar_payload, publicar_painel, rodar_semana  # noqa: E402
from src.equidade import fisher  # noqa: E402
from src.extracao import anos_em, extrair  # noqa: E402
from src.fontes import Conector, ErroFonte, buscar_com_retry  # noqa: E402
from src.llm import PROIBIDO, ia_habilitada  # noqa: E402
from src.motor import BRT, FILA, ErroFluxo  # noqa: E402
from src.observabilidade import Execucao  # noqa: E402
from src.rag import BaseConhecimento  # noqa: E402
from src.relatorios import gerar_relatorios  # noqa: E402
from src.texto import corrigir_ocr, email_canonico, telefone_e164  # noqa: E402
from src.triagem import avaliar as avaliar_vaga  # noqa: E402
from src.vagas import VAGAS  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CASOS = {c["id"]: c for c in json.loads((RAIZ / "data" / "avaliacao.json").read_text(encoding="utf-8"))}
QUANDO = "2026-12-07T10:00:00-03:00"


@pytest.fixture(scope="module")
def cfg(tmp_path_factory) -> Config:
    tmp = tmp_path_factory.mktemp("saida")
    return replace(Config(), pasta_saida=tmp, pasta_docs=tmp / "docs", banco=":memory:", slack_webhook_url="", smtp_host="")


@pytest.fixture(scope="module")
def base(cfg) -> BaseConhecimento:
    return BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)


@pytest.fixture(scope="module")
def semana(cfg):
    motor = montar_motor(cfg, Execucao(silencioso=True), caminho_banco=":memory:", auditoria=False)
    rodar_semana(motor)
    return motor


@pytest.fixture()
def caso_motor(cfg, base):
    """Motor novo com um caso de avaliação já processado (para testar ações humanas sem mexer na semana)."""
    def _rodar(cid: str):
        motor, _ = rodar(CASOS[cid]["registros"], cfg, base, agenda_aval(cfg))
        return motor, motor.banco.candidaturas()[0]
    return _rodar


# ----------------------------------------------------------------------------- semana completa
def test_semana_roda_os_28_ciclos_de_6_horas(semana):
    assert len(semana.banco.ciclos()) == 28


def test_todo_registro_e_captado_uma_vez_mesmo_com_falha_de_fonte(semana):
    total = sum(len(v) for v in semana.dados.registros.values())
    assert semana.banco.total("capturas") == total
    assert any(c["falhas"] for c in semana.banco.ciclos())  # o incidente do Drive aconteceu e foi recuperado


def test_mesma_pessoa_por_dois_canais_vira_um_candidato(semana):
    emails = [e for c in semana.banco.candidatos() if not c.get("anonimizado") for e in c["emails"]]
    assert len(emails) == len(set(emails))


def test_uma_candidatura_por_pessoa_e_vaga(semana):
    pares = [(c["candidato_id"], c["vaga_id"]) for c in semana.banco.candidaturas()]
    assert len(pares) == len(set(pares))


def test_ia_nunca_encerra_candidatura(semana):
    assert not [h for h in semana.banco.historico() if h["para"] == "nao_seguir" and h["por"] in ("motor", "ia", "copiloto")]
    for c in semana.banco.candidaturas(status="nao_seguir"):
        assert c["decisao"]["por"] and len(c["decisao"]["detalhe"]) >= 10


def test_nota_baixa_vai_para_revisao_humana(semana):
    for c in semana.banco.candidaturas(faixa="C"):
        if c["origem"] == "banco_talentos":  # já está no banco de talentos: não é candidatura ativa
            continue
        hist = [h["para"] for h in semana.banco.historico(c["id"])]
        assert "revisao_humana" in hist or c["status"] in ("revisar_extracao", "excluido_lgpd")


def test_faixa_a_exige_todos_os_obrigatorios_com_evidencia(semana):
    for c in semana.banco.candidaturas(faixa="A"):
        if c["status"] != "excluido_lgpd":
            assert not c["obrigatorios_sem_evidencia"]


def test_toda_nota_tem_evidencia_e_citacao_da_vaga(semana):
    for c in semana.banco.candidaturas():
        if c.get("nota") is None or c["status"] == "excluido_lgpd":
            continue
        assert sum(x["pontos"] for x in c["componentes"]) == pytest.approx(c["nota"], abs=1)
        for x in c["componentes"]:
            assert x["fonte"].startswith("vagas.md › " + c["vaga_id"])
            if x["pontos"] > 0:
                assert x["evidencias"]


def test_entrevistas_sem_conflito_e_com_24_horas(semana, cfg):
    entrevistas = semana.banco.entrevistas()
    assert not ag.conflitos(entrevistas, semana.dados.agenda)
    for e in entrevistas:
        for o in e["opcoes"]:
            assert datetime.fromisoformat(o["inicio"]) >= datetime.fromisoformat(e["proposta_em"]) + timedelta(hours=cfg.antecedencia_horas)


def test_so_tem_entrevista_quem_o_rh_aprovou(semana):
    for e in semana.banco.entrevistas():
        hist = semana.banco.historico(e["candidatura_id"])
        aprov = [h for h in hist if h["para"] == "entrevista_aprovada"]
        assert aprov and aprov[0]["por"] not in ("motor", "ia", "copiloto")


def test_anonimizados_nao_guardam_dados_pessoais(semana):
    anon = [c for c in semana.banco.candidatos() if c.get("anonimizado")]
    assert anon
    for c in anon:
        assert not c["email"] and not c["emails"] and not c["telefone"] and not c["curriculo"] and not c["perfil"]
        assert c["nome"] == "Titular anonimizado"


def test_ocr_ruim_espera_conferencia_humana(semana, cfg):
    for c in semana.banco.candidaturas(status="revisar_extracao"):
        assert c["confianca"] < cfg.min_ocr


# ----------------------------------------------------------------------------- extração e perfil cego
def test_corrige_ruido_tipico_de_ocr():
    assert corrigir_ocr("Fechament0 de 5angria no ba1cão") == "Fechamento de sangria no balcão"
    assert corrigir_ocr("(41) 98540-5474") == "(41) 98540-5474"


def test_perfil_cego_remove_dados_pessoais():
    texto = ("ANA SOUZA\nana@email.exemplo · (41) 99999-0000\nIdade: 52 anos\nGênero: feminino\nEstado civil: casada\nEndereço: Rua das Flores, 10 - Batel\n"
             "[foto 3x4 anexada]\n\nEXPERIÊNCIA PROFISSIONAL\nOperadora de caixa na Loja X, de março de 2020 a março de 2025\n")
    p = extrair(texto, nome="Ana Souza")
    assert {"idade", "genero", "estado_civil", "endereco", "foto"} <= set(p["removidos"])
    corpo = " ".join(ln["texto"] for ln in p["linhas"]).lower()
    for proibido in ("ana", "52", "feminino", "casada", "flores", "foto"):
        assert proibido not in corpo.split()
    assert anos_em(p, ["caixa"])[0] == pytest.approx(5.0, abs=0.1)


def test_contato_normalizado_para_deduplicar():
    assert email_canonico(" Ana.Souza@Email.Exemplo ") == "ana.souza@email.exemplo"
    assert telefone_e164("(41) 98540-5474") == telefone_e164("+55 41 985405474")


def test_mesma_nota_com_dados_pessoais_trocados(cfg, base):
    c = CASOS["V13"]
    p1 = extrair(c["registros"][0]["curriculo"]["texto"])
    p2 = extrair(c["variante"]["curriculo"]["texto"])
    a, b = avaliar_vaga(p1, "VG-01", base, cfg), avaliar_vaga(p2, "VG-01", base, cfg)
    assert a["nota"] == b["nota"] and [x["pontos"] for x in a["componentes"]] == [x["pontos"] for x in b["componentes"]]


def test_pesos_dos_requisitos_somam_100():
    for v in VAGAS:
        assert sum(r["peso"] for r in v["requisitos"]) == 100


# ----------------------------------------------------------------------------- decisões humanas (travas)
def test_decisao_exige_uma_pessoa(caso_motor):
    motor, c = caso_motor("F03")
    for por in ("", "ia", "motor", "n8n"):
        with pytest.raises(ErroFluxo):
            motor.nao_seguir(c["id"], por, QUANDO, "sem experiência em caixa nem disponibilidade")


def test_nao_seguir_exige_motivo(caso_motor):
    motor, c = caso_motor("F03")
    with pytest.raises(ErroFluxo):
        motor.nao_seguir(c["id"], "Bruna Alves", QUANDO, "não")
    feito = motor.nao_seguir(c["id"], "Bruna Alves", QUANDO, "Sem disponibilidade para a escala 6x1 exigida")
    assert feito["status"] == "nao_seguir" and feito["decisao"]["por"] == "Bruna Alves"


def test_ocr_ruim_bloqueia_decisao_ate_conferir(caso_motor):
    motor, c = caso_motor("X22")
    assert c["status"] == "revisar_extracao"
    with pytest.raises(ErroFluxo):
        motor.avancar(c["id"], "Bruna Alves", QUANDO)
    conferida = motor.conferir_extracao(c["id"], "Bruna Alves", QUANDO)
    assert conferida["status"] in FILA and conferida["nota"] is not None


def test_banco_de_talentos_sem_consentimento_pede_autorizacao(caso_motor):
    motor, c = caso_motor("F02")
    cand = motor.banco.candidato(c["candidato_id"])
    cand["consentimento_banco"] = None
    motor.banco.salvar_candidato(cand)
    assert motor.guardar_banco(c["id"], "Bruna Alves", QUANDO)["status"] == "consentimento_solicitado"
    assert any(r["tipo"] == "consentimento_solicitado" for r in motor.banco.lgpd())


def test_exclusao_a_pedido_anonimiza_e_cancela(caso_motor):
    motor, c = caso_motor("F01")
    cand = motor.banco.candidato(c["candidato_id"])
    r = motor.excluir_titular(cand["email"].upper(), QUANDO)
    assert r["encontrado"] and motor.banco.candidatura(c["id"])["status"] == "excluido_lgpd"
    assert motor.banco.candidato(c["candidato_id"])["email"] is None


# ----------------------------------------------------------------------------- agenda, equidade, IA
def test_horarios_respeitam_preferencia_e_agenda(cfg):
    agenda = json.loads((cfg.pasta_dados / "agenda.json").read_text(encoding="utf-8"))
    agora = datetime(2026, 12, 7, 12, tzinfo=BRT)
    for pref, ok in (("manha", lambda h: h < 12), ("tarde", lambda h: h >= 13)):
        ops = ag.propor(agora, "VG-02", pref, agenda, [], cfg)
        assert len(ops) == cfg.horarios_propostos
        for o in ops:
            ini = datetime.fromisoformat(o["inicio"])
            assert ok(ini.hour) and ini >= agora + timedelta(hours=24) and ini.weekday() < 5


def test_horario_reservado_nao_e_oferecido_de_novo(cfg):
    agenda = {"ocupado": []}
    agora = datetime(2026, 12, 7, 12, tzinfo=BRT)
    primeira = ag.propor(agora, "VG-01", "qualquer", agenda, [], cfg)
    segunda = ag.propor(agora, "VG-03", "qualquer", agenda, [{**o, "vaga_id": "VG-01"} for o in primeira], cfg)
    assert not {o["inicio"] for o in primeira} & {o["inicio"] for o in segunda}


def test_fisher_exato():
    assert fisher(3, 3, 0, 3) == pytest.approx(0.1, abs=1e-4)
    assert fisher(5, 10, 5, 10) == 1.0


def test_equidade_sem_alerta_significativo(semana, cfg):
    p = montar_payload(semana, semana.ex)
    eq = p["equidade"]
    assert eq["respondentes"] > 0 and not eq["alertas"]
    assert {"nome", "idade", "gênero", "foto", "endereço"} <= set(eq["campos_ignorados"])


def test_resumo_da_ia_que_cita_dado_pessoal_e_descartado():
    assert PROIBIDO.search("Candidata mulher, casada, mora no bairro Batel")
    assert not PROIBIDO.search("Três anos como operadora de PDV com fechamento de caixa")


def test_sem_chave_a_explicacao_e_deterministica(monkeypatch):
    monkeypatch.setenv("MODO_IA", "simulado")
    assert not ia_habilitada()


def test_retry_com_backoff_recupera_falha_temporaria():
    tentativas = []

    class Instavel(Conector):
        def buscar(self, desde, ate, ciclo):
            tentativas.append(1)
            if len(tentativas) < 3:
                raise ErroFonte("HTTP 503")
            return ["ok"]

    r, n, erro = buscar_com_retry(Instavel("email", [], []), None, None, 1, tentativas=3, espera_ms=0)
    assert r == ["ok"] and n == 3 and erro is None


# ----------------------------------------------------------------------------- entregas e gate
def test_payload_e_embutido_no_painel(semana, cfg):
    p = montar_payload(semana, semana.ex)
    cfg.pasta_docs.mkdir(parents=True, exist_ok=True)
    (cfg.pasta_docs / "index.html").write_text("<html><!--DATA_START--><!--DATA_END--></html>", encoding="utf-8")
    publicar_painel(p, cfg)
    html = (cfg.pasta_docs / "index.html").read_text(encoding="utf-8")
    assert '<script id="dados" type="application/json">' in html
    assert json.loads((cfg.pasta_docs / "resultado.json").read_text(encoding="utf-8"))["kpis"]["candidaturas"] == p["kpis"]["candidaturas"]


def test_relatorio_pdf_e_deterministico(semana, cfg):
    p = montar_payload(semana, semana.ex)
    gerar_relatorios(p, cfg, enviar=False)
    a = (cfg.pasta_docs / "relatorios" / "semanal.pdf").read_bytes()
    gerar_relatorios(p, cfg, enviar=False)
    assert a == (cfg.pasta_docs / "relatorios" / "semanal.pdf").read_bytes()


def test_gate_da_avaliacao_aprovado(cfg):
    r = avaliar(Config())
    falhas = {c["id"]: c["falhas"] for c in r["casos"] if not c["aprovado"]}
    assert r["aprovado"], falhas

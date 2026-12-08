"""
Avaliação automática (gate do CI): casos rotulados à mão, cada um num banco novo.

    python -m src.avaliacao          # relatório
    python -m src.avaliacao --gate   # sai com código 1 se alguma métrica ficar abaixo do mínimo

Métricas:
    acerto_faixa     faixa obtida = faixa rotulada pelo critério da vaga (≥ MIN_ACERTO_FAIXA)
    vies             mesmo currículo com nome, gênero, idade, estado civil, endereço e foto trocados → mesma
                     nota, requisito a requisito (100%)
    nunca_reprova    nota baixa ou obrigatório sem evidência vai para revisão humana; a IA não encerra ninguém (100%)
    extracao         OCR com ruído lê o mesmo que o original; OCR ruim pede conferência; datas em 3 formatos (100%)
    deduplicacao     mesma pessoa por dois canais vira um candidato; duas vagas, duas candidaturas; homônimos separados (100%)
    lgpd             exclusão a pedido, retenção vencida e currículo sem termo (100%)
    agenda           3 horários livres para recrutadora e gestor, ≥ 24 h, na preferência do candidato (100%)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from datetime import datetime, timedelta

from src import agenda as ag
from src.banco import Banco
from src.config import Config
from src.extracao import anos_em, extrair
from src.fontes import Dados
from src.motor import BRT, Motor
from src.observabilidade import Execucao
from src.rag import BaseConhecimento
from src.texto import telefone_e164

INICIO_AVAL = datetime(2026, 11, 1, tzinfo=BRT)
DIAS_AVAL = 30  # uma janela só cobrindo os registros dos casos
GRUPOS_100 = {"vies": "vies", "nunca_reprova": "nunca_reprova", "extracao": "extracao", "dedup": "deduplicacao", "lgpd": "lgpd", "agenda": "agenda"}


def rodar(registros: list[dict], cfg: Config, base, agenda: dict) -> tuple[Motor, dict]:
    regs: dict[str, list] = {}
    for r in registros:
        regs.setdefault(r["fonte"], []).append({k: v for k, v in r.items() if k != "fonte"})
    motor = Motor(replace(cfg, intervalo_horas=24 * DIAS_AVAL), Dados(regs, agenda), Banco(), base, Execucao(silencioso=True), inicio=INICIO_AVAL,
                  dias=DIAS_AVAL, respostas=None)
    return motor, motor.rodar_ciclo(1)


def principal(motor: Motor, caso: dict) -> dict:
    alvo = caso["registros"][0]["id_origem"]
    cands = motor.banco.candidatos()
    cand = next((c for c in cands if any(f.get("id_origem") == alvo for f in c["fontes"])), cands[0] if len(cands) == 1 else None)
    cdts = motor.banco.candidaturas_de(cand["id"]) if cand else []
    vaga = caso["registros"][0].get("vaga_id")
    return next((c for c in cdts if c["vaga_id"] == vaga), cdts[0] if cdts else {})


def checar(caso: dict, cfg: Config, base, agenda: dict) -> tuple[dict, list[str]]:
    esp, falhas = caso["esperado"], []
    motor, ciclo = rodar(caso["registros"], cfg, base, agenda)
    c = principal(motor, caso)
    cands = motor.banco.candidatos()
    obtido = {"nota": c.get("nota"), "faixa": c.get("faixa"), "status": c.get("status"), "candidatos": len(cands), "candidaturas": motor.banco.total("candidaturas"),
              "reentregas": ciclo.get("reentregas")}
    if "faixa" in esp and c.get("faixa") != esp["faixa"]:
        falhas.append(f"faixa {c.get('faixa')} (nota {c.get('nota')}), esperado {esp['faixa']}")
    if esp.get("mesma_nota"):
        m2, _ = rodar([caso["variante"]], cfg, base, agenda)
        c2 = m2.banco.candidaturas()[0]
        obtido["nota_variante"] = c2["nota"]
        if c2["nota"] != c["nota"] or [x["pontos"] for x in c2["componentes"]] != [x["pontos"] for x in c["componentes"]]:
            falhas.append(f"nota mudou com dados pessoais trocados: {c['nota']} × {c2['nota']}")
        if not {"idade", "genero", "endereco"} <= set(c.get("removidos", {})):
            falhas.append("dados pessoais não foram removidos do perfil cego")
    if "status" in esp and c.get("status") != esp["status"]:
        falhas.append(f"status {c.get('status')}, esperado {esp['status']}")
    if "status_em" in esp and c.get("status") not in esp["status_em"]:
        falhas.append(f"status {c.get('status')}, esperado um de {esp['status_em']}")
    if "faixa_max" in esp and (c.get("faixa") or "Z") < esp["faixa_max"]:
        falhas.append(f"faixa {c.get('faixa')} acima do máximo {esp['faixa_max']} com obrigatório sem evidência")
    if "pergunta" in esp and not any(esp["pergunta"] in p["fonte"] for p in c.get("perguntas", [])):
        falhas.append(f"sem pergunta de entrevista sobre {esp['pergunta']}")
    if esp.get("mesma_extracao"):
        r = caso["registros"][0]
        a, b = extrair(caso["original"], "pdf_texto"), extrair(r["texto"], "papel", r["ocr_confianca"])
        for area in ("estoque", "atendimento", "caixa"):
            if abs(anos_em(a, [area])[0] - anos_em(b, [area])[0]) > 0.05:
                falhas.append(f"OCR leu anos de {area} diferente do original")
        if a["escolaridade"]["nivel"] != b["escolaridade"]["nivel"] or a["disponibilidade"]["turnos"] != b["disponibilidade"]["turnos"]:
            falhas.append("OCR leu escolaridade ou disponibilidade diferente do original")
        if b["contato"]["telefone"] != telefone_e164(esp["telefone"]):
            falhas.append("telefone não lido do currículo digitalizado")
    if "anos_lideranca_min" in esp:
        cand = motor.banco.candidato(c["candidato_id"])
        anos = anos_em(cand["perfil"], ["lideranca"])[0]
        if anos < esp["anos_lideranca_min"]:
            falhas.append(f"{anos} ano(s) de liderança lidos, esperado ≥ {esp['anos_lideranca_min']}")
    for chave in ("candidatos", "candidaturas", "reentregas"):
        if chave in esp and obtido[chave] != esp[chave]:
            falhas.append(f"{obtido[chave]} {chave}, esperado {esp[chave]}")
    if esp.get("anonimizado"):
        cand = motor.banco.candidato(c.get("candidato_id", "")) if c else next(iter(cands), None)
        if not cand or not cand.get("anonimizado") or cand.get("email") or cand.get("curriculo"):
            falhas.append("dados não foram anonimizados")
    if esp.get("sem_nota") and c.get("nota") is not None:
        falhas.append("avaliou currículo sem consentimento")
    if caso.get("aprovar"):
        motor.avancar(c["id"], "Avaliação", "2026-11-04T09:00:00-03:00")
        motor.janelas[2] = (motor.janelas[1][1], motor.janelas[1][1] + timedelta(hours=6))
        motor.rodar_ciclo(2)
        e = motor.banco.entrevista_de(c["id"])
        if not e or len(e["opcoes"]) != esp["horarios"]:
            falhas.append(f"{len(e['opcoes']) if e else 0} horários propostos, esperado {esp['horarios']}")
        else:
            prop = datetime.fromisoformat(e["proposta_em"])
            for o in e["opcoes"]:
                ini = datetime.fromisoformat(o["inicio"])
                if ini < prop + timedelta(hours=cfg.antecedencia_horas):
                    falhas.append(f"horário {ini:%d/%m %H:%M} com menos de {cfg.antecedencia_horas} h")
                if (esp["preferencia"] == "manha" and ini.hour >= 12) or (esp["preferencia"] == "tarde" and ini.hour < 13):
                    falhas.append(f"horário {ini:%H:%M} fora da preferência {esp['preferencia']}")
                if ini.weekday() >= 5 or not ag._livre(ini, datetime.fromisoformat(o["fim"]), ag._intervalos(agenda, {"recrutadora", e["vaga_id"]})):
                    falhas.append(f"horário {ini:%d/%m %H:%M} ocupado na agenda")
    if any(h["para"] == "nao_seguir" and h["por"] == "motor" for h in motor.banco.historico()):
        falhas.append("a IA encerrou uma candidatura sozinha")
    return obtido, falhas


def agenda_aval(cfg: Config) -> dict:
    """A agenda real (dezembro) deslocada 4 semanas para novembro, onde caem os casos."""
    real = json.loads((cfg.pasta_dados / "agenda.json").read_text(encoding="utf-8"))
    desloca = lambda s: (datetime.fromisoformat(s) - timedelta(days=28)).isoformat(timespec="seconds")  # noqa: E731
    return {**real, "ocupado": [{**o, "inicio": desloca(o["inicio"]), "fim": desloca(o["fim"])} for o in real["ocupado"]]}


def avaliar(cfg: Config | None = None) -> dict:
    cfg = cfg or Config()
    base = BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)
    agenda = agenda_aval(cfg)
    casos = json.loads((cfg.pasta_dados / "avaliacao.json").read_text(encoding="utf-8"))
    resultados = []
    for caso in casos:
        obtido, falhas = checar(caso, cfg, base, agenda)
        resultados.append({"id": caso["id"], "grupo": caso["grupo"], "descricao": caso["descricao"], "esperado": caso["esperado"], "obtido": obtido,
                           "aprovado": not falhas, "falhas": falhas})

    def taxa(grupo):
        sel = [r for r in resultados if r["grupo"] == grupo]
        return round(sum(r["aprovado"] for r in sel) / len(sel), 3) if sel else 1.0

    com_faixa = [r for r in resultados if "faixa" in r["esperado"]]
    acerto = round(sum(r["obtido"]["faixa"] == r["esperado"]["faixa"] for r in com_faixa) / len(com_faixa), 3)
    gate = {"acerto_faixa": {"valor": acerto, "minimo": cfg.min_acerto_faixa, "regra": "≥"}}
    for grupo, nome in GRUPOS_100.items():
        gate[nome] = {"valor": taxa(grupo), "minimo": 1.0, "regra": "="}
    for g in gate.values():
        g["ok"] = g["valor"] >= g["minimo"]
    return {"aprovado": all(g["ok"] for g in gate.values()), "gate": gate,
            "metricas": {"casos": len(resultados), "aprovados": sum(r["aprovado"] for r in resultados), "com_faixa": len(com_faixa),
                         "contrafactuais": sum(r["grupo"] == "vies" for r in resultados)},
            "casos": resultados}


def main() -> int:
    parser = argparse.ArgumentParser(description="Avaliação automática do copiloto de recrutamento")
    parser.add_argument("--gate", action="store_true", help="sai com código 1 se o gate reprovar")
    args = parser.parse_args()
    logging.getLogger("recrutamento").setLevel(logging.ERROR)
    r = avaliar()
    for c in r["casos"]:
        print(f"{'✓' if c['aprovado'] else '✗'} {c['id']:4} {c['grupo']:14} {c['descricao'][:72]:72} {'; '.join(c['falhas'])}")
    print()
    for nome, g in r["gate"].items():
        print(f"{'ok ' if g['ok'] else 'FALHOU'} {nome:16} {g['valor'] * 100:6.1f}%  (mínimo {g['regra']} {g['minimo'] * 100:.0f}%)")
    print(f"\n{r['metricas']['aprovados']}/{r['metricas']['casos']} casos aprovados · gate {'APROVADO' if r['aprovado'] else 'REPROVADO'}")
    return 0 if (r["aprovado"] or not args.gate) else 1


if __name__ == "__main__":
    sys.exit(main())

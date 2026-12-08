"""
Copiloto de recrutamento: executa a semana da demo e publica o painel.

    python -m src.copiloto              # 28 ciclos + RH simulado + relatórios + avaliação + painel
    python -m src.copiloto --sem-envio  # não registra e-mail/Slack (só gera os arquivos)

Etapas por ciclo (src/motor.py): captar → extrair → deduplicar → lgpd → triar → agendar → fechar.
Em dia útil, às 09:00, a recrutadora simulada trabalha a fila (src/simulacao.py); a segunda-feira
07/12 é o "hoje" da demo, com a fila do fim de semana esperando. No fim saem os relatórios.

Arquivos gerados:
    output/recrutamento.db        SQLite com candidatos, candidaturas, entrevistas, histórico e LGPD
    output/candidaturas.xlsx      fila do RH, todas as candidaturas e entrevistas (para o ATS/planilha)
    output/convites/*.ics         convites de calendário das entrevistas marcadas
    output/auditoria.jsonl        uma decisão de triagem por linha (sem dado pessoal)
    output/execucao.log           log da execução
    output/email_*.eml            e-mails dos relatórios (simulados sem SMTP)
    docs/relatorios/*.html|pdf    relatórios diário e semanal para o RH
    docs/resultado.json           payload do painel (também embutido em docs/index.html)
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import re
import statistics
import sys
from datetime import datetime, timedelta, timezone

from src import agenda as ag
from src.banco import Banco
from src.config import VERSAO, Config
from src.equidade import CAMPOS_IGNORADOS, ROTULO_CAMPO, medir
from src.fontes import FONTES, carregar_dados
from src.llm import ResumidorClaude, ia_habilitada
from src.motor import FILA, ROTULO_STATUS, Motor
from src.observabilidade import Execucao, LogEstruturado
from src.rag import BaseConhecimento
from src.relatorios import funil, gerar_relatorios
from src.simulacao import trabalhar_fila
from src.vagas import EMPRESA, RECRUTADORA, VAGAS

log = logging.getLogger("recrutamento")
CAMPOS = ["id", "candidato_id", "vaga_id", "vaga_titulo", "origem", "status", "nota", "faixa", "rotulo_faixa", "componentes", "motivo", "perguntas", "politica",
          "obrigatorios_sem_evidencia", "removidos", "confianca", "ocr", "vaga_sugerida", "alternativas", "base_legal", "criado_em", "criado_ciclo", "dia",
          "historico_nota", "anotacoes", "decisao", "resumo_ia", "extracao_conferida"]


def montar_motor(cfg: Config, ex: Execucao | None = None, caminho_banco: str | None = None, auditoria: bool = True, reiniciar: bool = True) -> Motor:
    dados = carregar_dados(cfg.pasta_dados)
    banco = Banco(caminho_banco or cfg.caminho_banco)
    if reiniciar:
        banco.reiniciar()
    base = BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)
    resumidor = None
    if ia_habilitada():
        try:
            resumidor = ResumidorClaude()
        except Exception as erro:  # noqa: BLE001
            log.warning("Claude indisponível (%s): explicação determinística", erro)
    trilha = LogEstruturado(cfg.pasta_saida / "auditoria.jsonl") if auditoria else None
    return Motor(cfg, dados, banco, base, ex or Execucao(), trilha, gravar_convites=True, resumidor=resumidor)


def hoje_de(motor: Motor) -> str:
    return (motor.janelas[max(motor.janelas)][1] - timedelta(seconds=1)).date().isoformat()


def rh_trabalha(motor: Motor, n: int) -> str | None:
    """Se o ciclo n fecha a manhã de um dia útil (antes de hoje), devolve a data em que o RH trabalha a fila."""
    ini, fim = motor.janelas[n]
    dia = ini.date().isoformat()
    return dia if fim.hour == 12 and ini.weekday() < 5 and dia != hoje_de(motor) else None


def rodar_semana(motor: Motor, ao_fechar=None) -> None:
    for n in motor.janelas:
        motor.rodar_ciclo(n)
        dia = rh_trabalha(motor, n)
        if dia:
            trabalhar_fila(motor, dia)
        if ao_fechar:
            ao_fechar(n)


# ----------------------------------------------------------------------------- payload
def candidatura_publica(c: dict, cand: dict, historico: list[dict], entrevista: dict | None) -> dict:
    x = {k: c.get(k) for k in CAMPOS}
    perfil = cand.get("perfil") or {}
    x.update(nome=cand["nome"], primeiro_nome=cand.get("primeiro_nome"), email=cand.get("email"), telefone=cand.get("telefone"),
             fontes_nomes=cand.get("fontes_nomes", []), consentimento_banco=bool(cand.get("consentimento_banco")), preferencia_horario=cand.get("preferencia_horario"),
             anonimizado=cand.get("anonimizado", False),
             curriculo=None if not cand.get("curriculo") else {"arquivo": cand["curriculo"]["arquivo"], "formato": cand["curriculo"]["formato"],
                                                               "recebido_em": cand["curriculo"]["recebido_em"], "linhas": perfil.get("linhas", [])})
    x["historico"] = [{k: h[k] for k in ("quando", "ciclo", "de", "para", "por", "detalhe")} for h in historico]
    x["entrevista"] = None if not entrevista else {k: entrevista.get(k) for k in ("id", "status", "opcoes", "inicio", "fim", "proposta_em", "agendada_em", "entrevistadores", "local")}
    return x


def tempo_economizado(k: dict, cfg: Config) -> dict:
    triadas, agendadas = k["triadas"], k["entrevistas_agendadas"]
    manual = triadas * cfg.min_triagem_manual + agendadas * cfg.min_agenda_manual
    copiloto = triadas * cfg.min_revisao_copiloto + agendadas * cfg.min_agenda_copiloto
    return {"minutos_manual": round(manual), "minutos_copiloto": round(copiloto), "horas_economizadas": round((manual - copiloto) / 60, 1),
            "premissas": {"min_triagem_manual": cfg.min_triagem_manual, "min_revisao_copiloto": cfg.min_revisao_copiloto,
                          "min_agenda_manual": cfg.min_agenda_manual, "min_agenda_copiloto": cfg.min_agenda_copiloto}}


def calcular_kpis(motor: Motor, cdts: list[dict], hist: list[dict], ciclos: list[dict], hoje: str) -> dict:
    atingiu: dict[str, set] = {}
    for h in hist:
        atingiu.setdefault(h["alvo"], set()).add(h["para"])
    triadas = [c for c in cdts if c.get("nota") is not None and c["status"] != "excluido_lgpd"]
    fila = [c for c in cdts if c["status"] in FILA]
    decisoes = [c for c in cdts if c.get("decisao")]
    horas_decisao = [(datetime.fromisoformat(c["decisao"]["em"]) - datetime.fromisoformat(c["criado_em"])).total_seconds() / 3600 for c in decisoes]
    resposta = [(motor.janelas[c["criado_ciclo"]][1] - datetime.fromisoformat(c["criado_em"])).total_seconds() / 3600
                for c in cdts if c["origem"] != "banco_talentos" and c["criado_ciclo"] in motor.janelas]
    entrevistas = motor.banco.entrevistas()
    ms = [c["ms"] for c in ciclos]
    k = {
        "registros": sum(c["captados"] for c in ciclos), "candidatos": motor.banco.total("candidatos"), "candidaturas": len(cdts), "triadas": len(triadas),
        "mesclados": sum(c["mesclados"] for c in ciclos), "reentregas": sum(c["reentregas"] for c in ciclos),
        "curriculos_atualizados": sum(c["curriculos_atualizados"] for c in ciclos), "sem_curriculo": sum(c["sem_curriculo"] for c in ciclos),
        "ocr": sum(c["ocr"] for c in ciclos), "ocr_baixo": sum(c["ocr_baixo"] for c in ciclos), "dados_removidos": sum(c["dados_removidos"] for c in ciclos),
        "vaga_sugerida": sum(1 for c in cdts if c.get("vaga_sugerida") and c.get("vaga_id")),
        "a": sum(c.get("faixa") == "A" for c in triadas), "b": sum(c.get("faixa") == "B" for c in triadas), "c": sum(c.get("faixa") == "C" for c in triadas),
        "fila_hoje": len(fila), "fila_prioridade": sum(c.get("faixa") == "A" and c["status"] == "aguardando_decisao" for c in fila),
        "fila_revisao": sum(c["status"] == "revisao_humana" for c in fila), "fila_ocr": sum(c["status"] == "revisar_extracao" for c in fila),
        "novas_hoje": sum(c["dia"] == hoje for c in cdts),
        "avancadas": sum("entrevista_aprovada" in atingiu.get(c["id"], set()) for c in cdts),
        "avancadas_c": sum("entrevista_aprovada" in atingiu.get(c["id"], set()) and c.get("faixa") == "C" for c in cdts),
        "entrevistas_agendadas": sum(e["status"] == "agendada" for e in entrevistas), "aguardando_resposta": sum(e["status"] == "proposta" for e in entrevistas),
        "conflitos_agenda": len(ag.conflitos(entrevistas, motor.dados.agenda)),
        "banco_talentos": sum(c["status"] == "banco_talentos" for c in cdts), "consentimento_solicitado": sum(c["status"] == "consentimento_solicitado" for c in cdts),
        "nao_seguir": sum(c["status"] == "nao_seguir" for c in cdts), "reprovadas_pela_ia": 0,
        "excluidos_lgpd": sum(1 for x in motor.banco.lgpd() if x["tipo"] in ("exclusao", "retencao")),
        "pedidos_exclusao": sum(1 for x in motor.banco.lgpd() if x["tipo"].startswith("exclusao")),
        "retencao": sum(1 for x in motor.banco.lgpd() if x["tipo"] == "retencao"),
        "aguardando_consentimento": sum(c["status"] == "aguardando_consentimento" for c in cdts),
        "decisoes_humanas": len(decisoes), "horas_ate_decisao": round(statistics.median(horas_decisao), 1) if horas_decisao else None,
        "horas_ate_confirmacao": round(statistics.mean(resposta), 1) if resposta else None, "mensagens_automaticas": len(motor.mensagens),
        "ciclos": len(ciclos), "ciclos_com_falha": sum(1 for c in ciclos if c["falhas"]),
        "retries": sum(max(0, f["tentativas"] - 1) for c in ciclos for f in c["fontes"].values()),
        "ciclo_ms_medio": round(sum(ms) / len(ms), 1) if ms else None, "ciclo_ms_max": max(ms) if ms else None,
    }
    k["reprovadas_pela_ia"] = sum(1 for h in hist if h["para"] == "nao_seguir" and h["por"] in ("motor", "ia", "copiloto"))
    return k


def montar_payload(motor: Motor, ex: Execucao, relatorios: dict | None = None, avaliacao: dict | None = None, entregas: list | None = None,
                   parcial: bool = False) -> dict:
    cfg = motor.cfg
    cdts = motor.banco.candidaturas()
    candidatos = {c["id"]: c for c in motor.banco.candidatos()}
    hist = motor.banco.historico()
    por_alvo: dict[str, list] = {}
    for h in hist:
        por_alvo.setdefault(h["alvo"], []).append(h)
    entrevistas = motor.banco.entrevistas()
    ent_por = {e["candidatura_id"]: e for e in entrevistas if e["status"] != "cancelada"}
    ciclos = motor.banco.ciclos()
    hoje = hoje_de(motor)
    fila = sorted([c for c in cdts if c["status"] in FILA], key=lambda x: (-(x["nota"] or 0), x["id"]))
    kpis = calcular_kpis(motor, cdts, hist, ciclos, hoje)
    kpis.update(tempo_economizado(kpis, cfg))
    vagas = []
    for v in VAGAS:
        cv = [c for c in cdts if c.get("vaga_id") == v["id"]]
        notas = [c["nota"] for c in cv if c.get("nota") is not None and c["status"] != "excluido_lgpd"]
        vagas.append({"id": v["id"], "titulo": v["titulo"], "area": v["area"], "local": v["local"], "modelo": v["modelo"], "posicoes": v["posicoes"],
                      "gestor": v["gestor"], "resumo": v["resumo"], "requisitos": [{k: q[k] for k in ("id", "descricao", "tipo", "peso", "obrigatorio")} for q in v["requisitos"]],
                      "funil": funil([c for c in cv], hist), "histograma": [sum(1 for x in notas if b <= x < b + 10 or (b == 90 and x == 100)) for b in range(0, 100, 10)],
                      "nota_media": round(sum(notas) / len(notas)) if notas else None})
    fontes = [{"id": k, "nome": v["nome"], "detalhe": v["detalhe"], "base_legal": v["base_legal"], "registros": len(motor.dados.registros.get(k, [])),
               "unidade": "registros"} for k, v in FONTES.items()]
    fontes += [{"id": "agenda", "nome": "Agenda (recrutadora + gestores)", "detalhe": "compromissos ocupados para propor horários livres", "base_legal": "interno",
                "registros": len(motor.dados.agenda.get("ocupado", [])), "unidade": "compromissos"},
               {"id": "rag", "nome": "Base de conhecimento (RAG)", "detalhe": "vagas, política de contratação e banco de perguntas", "base_legal": "interno",
                "registros": len(motor.base.trechos), "unidade": "trechos"},
               {"id": "autodeclaracao", "nome": "Autodeclaração (opcional)", "detalhe": "gênero e faixa etária, separada do currículo, só para medir equidade",
                "base_legal": "consentimento", "registros": len(motor.dados.autodeclaracao), "unidade": "respostas"}]
    semana_agenda = [o for o in motor.dados.agenda.get("ocupado", []) if "2026-12-07" <= o["inicio"][:10] <= "2026-12-11"]
    return {
        "meta": {"gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "versao": VERSAO, "ambiente": cfg.ambiente, "python": platform.python_version(),
                 "duracao_ms": ex.duracao_ms, "resumidor": motor.resumidor.nome if motor.resumidor else "explicação determinística", "hoje": hoje, "empresa": EMPRESA,
                 "recrutadora": RECRUTADORA, "semana": [motor.inicio.date().isoformat(), hoje], "parcial": parcial, "total_ciclos": len(motor.janelas),
                 "parametros": {"intervalo_horas": cfg.intervalo_horas, "faixa_a": cfg.faixa_a, "faixa_b": cfg.faixa_b, "min_ocr": cfg.min_ocr,
                                "retencao_dias": cfg.retencao_dias, "duracao_entrevista_min": cfg.duracao_entrevista_min, "antecedencia_horas": cfg.antecedencia_horas,
                                "horarios_propostos": cfg.horarios_propostos, "min_razao_equidade": cfg.min_razao_equidade}},
        "fontes": fontes, "kpis": kpis, "vagas": vagas, "funil": funil(cdts, hist),
        "distribuicao": {"faixa": {f: kpis[f.lower()] for f in "ABC"},
                         "status": {ROTULO_STATUS.get(s, s): sum(c["status"] == s for c in cdts) for s in dict.fromkeys(c["status"] for c in cdts)},
                         "fonte": {FONTES[k]["nome"]: sum(1 for c in cdts if c["origem"] == k) for k in FONTES}},
        "ciclos": ciclos, "fila_hoje": [c["id"] for c in fila], "alertas": motor.alertas,
        "candidaturas": [candidatura_publica(c, candidatos[c["candidato_id"]], por_alvo.get(c["id"], []), ent_por.get(c["id"])) for c in cdts],
        "pendentes": [{"id": c["id"], "nome": c["nome"], "pendente": c["pendente"], "fontes_nomes": c["fontes_nomes"], "criado_em": c["criado_em"]}
                      for c in candidatos.values() if c.get("pendente") and not c.get("anonimizado")],
        "entrevistas": entrevistas, "agenda": {"pessoas": motor.dados.agenda.get("pessoas", {}), "ocupado": semana_agenda},
        "equidade": {**medir(cdts, candidatos, motor.dados.autodeclaracao, hist, cfg), "campos_ignorados": [ROTULO_CAMPO[c] for c in CAMPOS_IGNORADOS]},
        "lgpd": motor.banco.lgpd(), "mensagens": {t: sum(1 for m in motor.mensagens if m["tipo"] == t) for t in dict.fromkeys(m["tipo"] for m in motor.mensagens)},
        "base": {t.citacao: t.texto for t in motor.base.trechos},
        "relatorios": relatorios or {}, "avaliacao": avaliacao or {}, "entregas": entregas or [], "etapas": ex.resumo_etapas(), "eventos": ex.eventos,
    }


# ----------------------------------------------------------------------------- entregas
def exportar_excel(payload: dict, destino) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    cols = [("Nota", "nota"), ("Faixa", "rotulo_faixa"), ("Nome", "nome"), ("Vaga", "vaga_titulo"), ("Status", "status"), ("E-mail", "email"), ("Telefone", "telefone"),
            ("Origem", "origem"), ("Motivo (explicação da nota)", "motivo")]
    por_id = {c["id"]: c for c in payload["candidaturas"]}
    abas = [("Fila do RH", [por_id[i] for i in payload["fila_hoje"]], cols), ("Candidaturas", payload["candidaturas"], cols)]
    for i, (titulo, linhas, colunas) in enumerate(abas):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = titulo
        ws.append([c for c, _ in colunas])
        for c in linhas:
            ws.append([ROTULO_STATUS.get(c.get(k), c.get(k)) if k == "status" else c.get(k) for _, k in colunas])
    ws = wb.create_sheet("Entrevistas")
    ws.append(["Entrevista", "Candidato", "Vaga", "Status", "Início", "Entrevistadores", "Local"])
    for e in payload["entrevistas"]:
        ws.append([e["id"], e["candidato"], e["vaga_titulo"], e["status"], (e.get("inicio") or "")[:16].replace("T", " "), e["entrevistadores"], e["local"]])
    for ws in wb.worksheets:
        for cel in ws[1]:
            cel.font = Font(bold=True, color="FFFFFF")
            cel.fill = PatternFill("solid", fgColor="3B2A6B")
        ws.freeze_panes = "A2"
        for j in range(1, ws.max_column + 1):
            largura = max(len(str(ws.cell(r, j).value or "")) for r in range(1, min(ws.max_row, 60) + 1))
            ws.column_dimensions[get_column_letter(j)].width = min(70, largura + 2)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return {"nome": "Exportação para o ATS (Excel)", "destino": f"output/{destino.name}", "itens": len(payload["candidaturas"]), "modo": "arquivo"}


def publicar_painel(payload: dict, cfg: Config) -> None:
    cfg.pasta_docs.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    (cfg.pasta_docs / "resultado.json").write_text(texto + "\n", encoding="utf-8")
    index = cfg.pasta_docs / "index.html"
    if index.exists():
        html = index.read_text(encoding="utf-8")
        seguro = texto.replace("</", "<\\/")
        bloco = f'<!--DATA_START--><script id="dados" type="application/json">{seguro}</script><!--DATA_END-->'
        index.write_text(re.sub(r"<!--DATA_START-->.*?<!--DATA_END-->", lambda _: bloco, html, flags=re.S), encoding="utf-8")


def executar(cfg: Config | None = None, enviar: bool = True) -> dict:
    cfg = cfg or Config()
    ex = Execucao()
    motor = montar_motor(cfg, ex)
    ex.evento(f"Copiloto de recrutamento · {EMPRESA} (fictícia) · {len(VAGAS)} vagas · {len(motor.janelas)} ciclos de {cfg.intervalo_horas} h · fontes: "
              f"{', '.join(v['nome'] for v in FONTES.values())} · explicação: {motor.resumidor.nome if motor.resumidor else 'determinística'}")
    rodar_semana(motor)
    ex.ciclo = None
    with ex.etapa("relatorios"):
        p0 = montar_payload(motor, ex)
        relatorios, entregas = gerar_relatorios(p0, cfg, enviar)
        ex.evento(f"Relatórios diário e semanal gerados (HTML + PDF) · e-mail para {cfg.email_relatorio}: {entregas[0]['modo'] if entregas else 'não enviado'}")
    with ex.etapa("avaliacao"):
        from src.avaliacao import avaliar

        aval = avaliar(cfg)
        ex.evento(f"Avaliação automática: {aval['metricas']['aprovados']}/{aval['metricas']['casos']} casos · gate {'aprovado' if aval['aprovado'] else 'REPROVADO'}",
                  "INFO" if aval["aprovado"] else "ERROR")
    payload = montar_payload(motor, ex)
    entregas = [exportar_excel(payload, cfg.pasta_saida / "candidaturas.xlsx")] + entregas
    entregas.append({"nome": "Convites de calendário (.ics)", "destino": "output/convites/", "itens": payload["kpis"]["entrevistas_agendadas"], "modo": "arquivo"})
    entregas.append({"nome": "E-mails automáticos ao candidato", "destino": "confirmação, pedido de currículo, horários, LGPD", "itens": len(motor.mensagens),
                     "modo": "smtp" if cfg.smtp_host else "simulado"})
    entregas.append({"nome": "Alertas no Slack (prioridades e falhas de fonte)", "destino": "#recrutamento", "itens": len(motor.alertas),
                     "modo": "slack" if cfg.slack_webhook_url else "simulado"})
    k = payload["kpis"]
    ex.evento(f"Concluído · {k['registros']} registros → {k['candidatos']} candidatos, {k['candidaturas']} candidaturas · A {k['a']} · B {k['b']} · C {k['c']} · "
              f"fila do RH {k['fila_hoje']} · {k['entrevistas_agendadas']} entrevistas marcadas · {k['horas_economizadas']} h economizadas (estimativa)")
    payload = montar_payload(motor, ex, relatorios, aval, entregas)
    publicar_painel(payload, cfg)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Copiloto de recrutamento (demo com dados fictícios)")
    parser.add_argument("--sem-envio", action="store_true", help="não registra e-mail nem alertas (só gera os arquivos)")
    args = parser.parse_args()
    cfg = Config()
    cfg.pasta_saida.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(cfg.pasta_saida / "execucao.log", mode="w", encoding="utf-8")])
    try:
        p = executar(cfg, enviar=not args.sem_envio)
    except Exception:
        log.exception("Falha no copiloto")
        return 1
    k = p["kpis"]
    print(f"\n{k['registros']} registros · {k['candidatos']} candidatos · {k['candidaturas']} candidaturas · A {k['a']} B {k['b']} C {k['c']} · fila {k['fila_hoje']} · "
          f"{k['entrevistas_agendadas']} entrevistas · avaliação {p['avaliacao']['metricas']['aprovados']}/{p['avaliacao']['metricas']['casos']} · {p['meta']['duracao_ms']} ms")
    return 0 if p["avaliacao"].get("aprovado") else 1


if __name__ == "__main__":
    sys.exit(main())

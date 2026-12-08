"""
Gera os workflows do n8n em n8n/workflows/ (importados e publicados no `docker compose up`).

    python scripts/gerar_workflows.py

Manter os workflows como código evita JSON editado à mão e garante ids fixos: cada
`docker compose up` reimporta por cima, sem duplicar.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent / "n8n" / "workflows"
API = "http://api:8000"
NS = uuid.UUID("7b2e4c91-3d58-4a0f-9e16-2c8d5f7a1b34")
ID_CICLO, ID_RELATORIOS, ID_ERROS = "recrCiclo000001", "recrRelator0001", "recrErros000001"
ABRIR = "0. Abrir janela de 6 h"
CICLO = "{{ $('" + ABRIR + "').item.json.ciclo }}"


def uid(nome: str) -> str:
    return str(uuid.uuid5(NS, nome))


def nota(nome, texto, pos, largura=640, altura=200, cor=None):
    p = {"content": texto, "width": largura, "height": altura}
    if cor:
        p["color"] = cor
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.stickyNote", "typeVersion": 1, "position": pos, "parameters": p}


def webhook(nome, caminho, pos):
    # responseMode lastNode: o simulador só recebe o 200 depois que o ciclo inteiro rodou (janelas em ordem)
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": pos, "webhookId": uid("hook-" + caminho),
            "parameters": {"httpMethod": "POST", "path": caminho, "responseMode": "lastNode", "options": {}}}


def http(nome, rota, pos, corpo=None, retry=False):
    p = {"method": "POST", "url": f"={API}{rota}", "options": {"timeout": 120000}}
    if corpo:
        p.update({"sendBody": True, "specifyBody": "json", "jsonBody": corpo})
    no = {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos, "parameters": p}
    if retry:  # retry do próprio n8n por cima do retry com backoff de cada conector
        no.update({"retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000})
    return no


def se(nome, esquerda, operador, direita, pos):
    cond = {"id": uid(nome + "-c"), "leftValue": esquerda, "rightValue": direita, "operator": operador}
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": pos,
            "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                                          "conditions": [cond], "combinator": "and"}, "options": {}}}


def noop(nome, pos):
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": pos, "parameters": {}}


def ligar(*pares):
    con: dict = {}
    for origem, destino, *saida in pares:
        idx = saida[0] if saida else 0
        lista = con.setdefault(origem, {"main": []})["main"]
        while len(lista) <= idx:
            lista.append([])
        lista[idx].append({"node": destino, "type": "main", "index": 0})
    return con


def workflow(id_, nome, nos, conexoes, erro=None):
    s = {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": True, "saveDataSuccessExecution": "all",
         "saveDataErrorExecution": "all"}
    if erro:
        s["errorWorkflow"] = erro
    return {"id": id_, "name": nome, "active": False, "pinData": {}, "nodes": nos, "connections": conexoes, "settings": s}


def ciclo():
    etapas = [("1. Captar currículos (retry + cursor)", "captar"), ("2. Extrair (parser + OCR, perfil cego)", "extrair"),
              ("3. Deduplicar (idempotência)", "deduplicar"), ("4. LGPD (exclusão, retenção, termo)", "lgpd"),
              ("5. Triar (nota 0-100 + RAG da vaga)", "triar"), ("6. Agendar (horários livres)", "agendar"), ("7. Fechar ciclo", "fechar")]
    x0 = 120
    nos = [
        nota("Sobre", "## Copiloto de recrutamento 24 h\nA cada 6 h: capta currículos (e-mail, página de carreiras, Drive das lojas, banco de talentos) → extrai "
             "(parser + OCR) e tira do perfil nome, idade, gênero, foto e endereço → deduplica → aplica a LGPD → dá nota 0-100 com evidência por requisito "
             "e citação da vaga → propõe horários para quem **o RH aprovou** → alerta prioridades e fonte com falha.\n\n"
             "**Como ver rodando:** botão ▶ Executar do painel em http://localhost:8000 (uma execução por janela, na aba *Executions*) ou *Execute workflow* aqui.",
             [-520, -380], 1960, 220),
        nota("Gatilhos", "### Gatilhos\nAgendador real a cada 6 h, webhook do simulador ou execução manual. Todos caem no mesmo fluxo.", [-520, -120], 420, 560, 7),
        {"id": uid("cron"), "name": "A cada 6 horas", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [-440, 0],
         "parameters": {"rule": {"interval": [{"field": "hours", "hoursInterval": 6}]}}},
        webhook("Simulador · janela de 6 h", "recrutamento", [-440, 180]),
        {"id": uid("manual"), "name": "Executar próxima janela", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [-440, 360], "parameters": {}},
        http(ABRIR, "/ciclo/abrir", [-160, 180], "={{ JSON.stringify({ ciclo: ($json.body && $json.body.ciclo) || null }) }}"),
        se("Janela pendente?", "={{ $json.ciclo }}", {"type": "number", "operation": "exists", "singleValue": True}, "", [x0, 180]),
        noop("Nada a processar", [x0 + 240, 380]),
    ]
    for i, (nome, rota) in enumerate(etapas):
        nos.append(http(nome, f"/ciclo/{CICLO}/{rota}", [x0 + 240 + 250 * i, 180], retry=(rota == "captar")))
    xf = x0 + 240 + 250 * len(etapas)
    nos += [
        se("Prioridade ou fonte com falha?", "={{ $json.tem_alerta }}", {"type": "boolean", "operation": "true", "singleValue": True}, "", [xf, 180]),
        http("8. Alertar RH (Slack)", "/alertas/enviar", [xf + 260, 60], "={{ JSON.stringify({ ciclo: $json.ciclo }) }}"),
        noop("Sem alerta neste ciclo", [xf + 260, 300]),
        nota("Humano", "### A IA não decide\nNinguém é reprovado pelo fluxo: nota baixa vai para revisão humana. Avançar, guardar no banco de talentos ou não seguir "
             "são decisões da recrutadora no painel, com nome e motivo.", [x0 + 1360, 380], 560, 160, 5),
        nota("Vies", "### Equidade e LGPD\nNome, idade, gênero, estado civil, foto e endereço ficam fora da nota. Exclusão a pedido e retenção de 180 dias "
             "rodam em todo ciclo.", [x0 + 610, 380], 520, 160, 3),
    ]
    con = ligar(("A cada 6 horas", ABRIR), ("Simulador · janela de 6 h", ABRIR), ("Executar próxima janela", ABRIR), (ABRIR, "Janela pendente?"),
                ("Janela pendente?", etapas[0][0], 0), ("Janela pendente?", "Nada a processar", 1),
                *[(etapas[i][0], etapas[i + 1][0]) for i in range(len(etapas) - 1)], (etapas[-1][0], "Prioridade ou fonte com falha?"),
                ("Prioridade ou fonte com falha?", "8. Alertar RH (Slack)", 0), ("Prioridade ou fonte com falha?", "Sem alerta neste ciclo", 1))
    return workflow(ID_CICLO, "Recrutamento · ciclo 24 h (currículo → nota explicada → agenda)", nos, con, erro=ID_ERROS)


def relatorios():
    nos = [
        nota("Sobre", "## Relatórios para o RH\nDiário às 07:00 e semanal às segundas 07:30: HTML + PDF com funil por vaga, tempo economizado, entrevistas, "
             "equidade e LGPD, enviados por e-mail ao RH (simulado sem SMTP).", [-60, -280], 900, 160),
        {"id": uid("diario"), "name": "Todo dia 07:00", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, -40],
         "parameters": {"rule": {"interval": [{"field": "cronExpression", "expression": "0 7 * * *"}]}}},
        {"id": uid("semanal"), "name": "Segunda 07:30", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, 340],
         "parameters": {"rule": {"interval": [{"field": "cronExpression", "expression": "30 7 * * 1"}]}}},
        webhook("Simulador · fim da semana", "relatorios", [0, 150]),
        se("Semanal?", "={{ $json.body.tipo }}", {"type": "string", "operation": "equals"}, "semanal", [260, 150]),
        http("Relatório diário (HTML + PDF + e-mail)", "/relatorios/diario", [540, 20]),
        http("Relatório semanal (HTML + PDF + e-mail)", "/relatorios/semanal", [540, 280]),
    ]
    con = ligar(("Todo dia 07:00", "Relatório diário (HTML + PDF + e-mail)"), ("Segunda 07:30", "Relatório semanal (HTML + PDF + e-mail)"),
                ("Simulador · fim da semana", "Semanal?"), ("Semanal?", "Relatório semanal (HTML + PDF + e-mail)", 0),
                ("Semanal?", "Relatório diário (HTML + PDF + e-mail)", 1))
    return workflow(ID_RELATORIOS, "Recrutamento · relatórios diário e semanal", nos, con, erro=ID_ERROS)


def erros():
    nos = [
        nota("Sobre", "## Alerta de falha do fluxo\nQualquer erro não recuperado nos workflows de recrutamento cai aqui e vira alerta no Slack (simulado sem webhook).",
             [-60, -220], 700, 150),
        {"id": uid("erro"), "name": "Erro em workflow", "type": "n8n-nodes-base.errorTrigger", "typeVersion": 1, "position": [0, 0], "parameters": {}},
        http("Alertar RH (Slack)", "/alertas/falha-fluxo", [280, 0], "={{ JSON.stringify($json) }}"),
    ]
    return workflow(ID_ERROS, "Recrutamento · alerta de falha do fluxo", nos, ligar(("Erro em workflow", "Alertar RH (Slack)")))


if __name__ == "__main__":
    PASTA.mkdir(parents=True, exist_ok=True)
    for nome, wf in (("ciclo-recrutamento", ciclo()), ("relatorios", relatorios()), ("alerta-falha", erros())):
        (PASTA / f"{nome}.json").write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"n8n/workflows/{nome}.json · {len(wf['nodes'])} nós")

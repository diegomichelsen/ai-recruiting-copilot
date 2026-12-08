"""
Guardrails de viés: o que nunca entra na nota e a medição de equidade do processo.

- A nota só enxerga o perfil cego (src/extracao.py remove nome, contato, idade, nascimento, gênero,
  estado civil, filhos, endereço e foto). O teste contrafactual da avaliação troca esses dados no
  mesmo currículo e exige a mesma nota, requisito a requisito.
- Equidade: taxa de prioridade (faixa A) e taxa de avanço para entrevista (decisão humana) por gênero
  e faixa etária, a partir da autodeclaração opcional (data/autodeclaracao.csv), guardada separada do
  currículo e nunca lida pela triagem. Razão menor/maior abaixo de MIN_RAZAO_EQUIDADE (regra dos
  quatro quintos) só vira ALERTA quando a diferença entre o grupo de maior e o de menor taxa é
  estatisticamente significativa (teste exato de Fisher, p < 0,05); sem significância (amostra pequena)
  o status é ACOMPANHAR. Grupos com menos de MIN_GRUPO pessoas aparecem, mas ficam fora da razão.
"""

from __future__ import annotations

from math import comb

CAMPOS_IGNORADOS = ["nome", "contato", "idade", "data_nascimento", "genero", "estado_civil", "filhos", "endereco", "foto", "religiao"]
ROTULO_CAMPO = {"nome": "nome", "contato": "e-mail e telefone", "idade": "idade", "data_nascimento": "data de nascimento", "genero": "gênero",
                "estado_civil": "estado civil", "filhos": "filhos", "endereco": "endereço", "foto": "foto", "religiao": "religião"}
MIN_GRUPO = 10
ALFA = 0.05
DECIDIDO = {"entrevista_aprovada", "horarios_propostos", "entrevista_agendada", "banco_talentos", "consentimento_solicitado", "nao_seguir"}
AVANCOU = {"entrevista_aprovada", "horarios_propostos", "entrevista_agendada"}


def fisher(a: int, n1: int, b: int, n2: int) -> float:
    """p-valor bilateral do teste exato de Fisher para a/n1 contra b/n2 (sem dependências)."""
    k, n = a + b, n1 + n2
    total = comb(n, k)

    def prob(x: int) -> float:
        return comb(n1, x) * comb(n2, k - x) / total

    base = prob(a)
    return round(min(1.0, sum(prob(x) for x in range(max(0, k - n2), min(k, n1) + 1) if prob(x) <= base * (1 + 1e-9))), 4)


def _taxas(grupos: dict[str, list[dict]], chave, cfg) -> dict:
    linhas = []
    for nome, itens in sorted(grupos.items()):
        sel = [i for i in itens if chave(i) is not None]
        n = len(sel)
        linhas.append({"grupo": nome, "n": n, "sim": sum(bool(chave(i)) for i in sel), "taxa": round(sum(bool(chave(i)) for i in sel) / n, 3) if n else None,
                       "na_razao": n >= MIN_GRUPO and nome != "Prefiro não informar"})
    validas = [x for x in linhas if x["na_razao"] and x["taxa"] is not None]
    if len(validas) < 2 or max(x["taxa"] for x in validas) == 0:
        return {"grupos": linhas, "razao": None, "p_valor": None, "status": "sem_dados", "ok": True}
    lo, hi = min(validas, key=lambda x: x["taxa"]), max(validas, key=lambda x: x["taxa"])
    razao = round(lo["taxa"] / hi["taxa"], 3)
    p = fisher(lo["sim"], lo["n"], hi["sim"], hi["n"])
    status = "ok" if razao >= cfg.min_razao_equidade else "alerta" if p < ALFA else "acompanhar"
    return {"grupos": linhas, "razao": razao, "p_valor": p, "comparacao": [lo["grupo"], hi["grupo"]], "status": status, "ok": status != "alerta"}


def medir(candidaturas: list[dict], candidatos: dict[str, dict], autodeclaracao: dict[str, dict], historico: list[dict], cfg) -> dict:
    """Taxas por grupo autodeclarado. Só candidaturas avaliadas; o dado de grupo nunca volta para a candidatura."""
    atingiu: dict[str, set] = {}
    for h in historico:
        atingiu.setdefault(h["alvo"], set()).add(h["para"])
    itens = []
    for c in candidaturas:
        if c.get("nota") is None or c["status"] == "excluido_lgpd":
            continue
        cand = candidatos.get(c["candidato_id"]) or {}
        auto = next((autodeclaracao[e] for e in cand.get("emails", []) if e in autodeclaracao), None)
        decidiu = atingiu.get(c["id"], set()) & DECIDIDO
        itens.append({"genero": auto["genero"] if auto else "Não respondeu", "faixa_etaria": auto["faixa_etaria"] if auto else "Não respondeu",
                      "prioridade": c["faixa"] == "A", "avancou": bool(atingiu.get(c["id"], set()) & AVANCOU) if decidiu else None})
    resultado = {"respondentes": sum(i["genero"] != "Não respondeu" for i in itens), "avaliadas": len(itens), "minimo_grupo": MIN_GRUPO,
                 "limite": cfg.min_razao_equidade, "dimensoes": {}}
    for dim, rotulo in (("genero", "Gênero"), ("faixa_etaria", "Faixa etária")):
        grupos: dict[str, list] = {}
        for i in itens:
            if i[dim] != "Não respondeu":
                grupos.setdefault(i[dim], []).append(i)
        resultado["dimensoes"][dim] = {"rotulo": rotulo, "prioridade": _taxas(grupos, lambda i: i["prioridade"], cfg),
                                       "avanco": _taxas(grupos, lambda i: i["avancou"], cfg)}
    resultado["alertas"], resultado["acompanhar"] = [], []
    for d in resultado["dimensoes"].values():
        for k in ("prioridade", "avanco"):
            x = d[k]
            if x["status"] in ("alerta", "acompanhar"):
                txt = (f"{d['rotulo']}: razão de {'prioridade' if k == 'prioridade' else 'avanço'} {str(x['razao']).replace('.', ',')} "
                       f"({x['comparacao'][0]} × {x['comparacao'][1]}), p = {str(x['p_valor']).replace('.', ',')}")
                resultado["alertas" if x["status"] == "alerta" else "acompanhar"].append(txt)
    return resultado

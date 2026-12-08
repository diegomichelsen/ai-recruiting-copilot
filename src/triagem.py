"""
Nota 0-100 explicada: cada requisito da vaga ganha pontos só com evidência no perfil cego.

    pontos do requisito = peso × cobertura (0 a 1)
    cobertura: experiência (anos na área ÷ mínimo), escolaridade (nível; cursando o exigido = 0,5),
               disponibilidade (fração dos turnos), habilidade (termos achados ÷ mínimo), idioma (nível)

- RAG: o texto do requisito é citado de vagas.md e a regra aplicada de politica_contratacao.md;
  para cada requisito incompleto o banco de perguntas é consultado e a pergunta vai para a entrevista.
- Faixas: A (prioridade) ≥ FAIXA_A, B (potencial) ≥ FAIXA_B, C abaixo. Obrigatório sem evidência impede A.
- Nenhuma faixa reprova: C vai para revisão humana. Quem decide é sempre uma pessoa.
- A função só recebe o perfil cego (src/extracao.py): nome, idade, gênero, endereço e foto não chegam aqui.
"""

from __future__ import annotations

from src.extracao import NIVEIS, anos_em
from src.texto import palavras
from src.vagas import POR_ID

ROTULO_FAIXA = {"A": "Prioridade", "B": "Potencial", "C": "Revisão humana"}
ROTULO_TURNO = {"manha": "manhã", "tarde": "tarde", "noite": "noite", "fim_de_semana": "fins de semana"}
CONSULTA = {"experiencia": "experiência", "escolaridade": "escolaridade formação", "disponibilidade": "disponibilidade escala turno",
            "habilidade": "", "idioma": "inglês"}


def _contem(linha: str, termo: str) -> bool:
    return f" {' '.join(palavras(termo))} " in f" {' '.join(palavras(linha))} "


def cobertura(req: dict, perfil: dict) -> tuple[float, list[str], str]:
    """(cobertura 0-1, linhas de evidência, detalhe legível)."""
    t = req["tipo"]
    if t == "experiencia":
        anos, linhas = anos_em(perfil, req["areas"])
        c = min(1.0, anos / req["anos_min"]) if req["anos_min"] else float(anos > 0)
        return round(c, 2), linhas, f"{str(anos).replace('.', ',')} ano(s) nas áreas pedidas (mínimo {str(req['anos_min']).replace('.', ',')})"
    if t == "escolaridade":
        e = perfil["escolaridade"]
        minimo = NIVEIS[req["nivel_min"]]
        c = 1.0 if e["nivel"] >= minimo else 0.5 if e["nivel"] >= minimo - 0.5 else 0.0
        return c, [e["linha"]] if e["linha"] else [], e["rotulo"]
    if t == "disponibilidade":
        tem = set(perfil["disponibilidade"]["turnos"])
        pedidos = req["turnos"]
        ok = [x for x in pedidos if x in tem]
        c = len(ok) / len(pedidos)
        falta = [ROTULO_TURNO[x] for x in pedidos if x not in tem]
        det = "não informada no currículo" if not tem else ("cobre " + ", ".join(ROTULO_TURNO[x] for x in ok) if ok else "turno diferente do pedido") + \
            (f"; falta {', '.join(falta)}" if falta and tem else "")
        return round(c, 2), [perfil["disponibilidade"]["linha"]] if ok and perfil["disponibilidade"]["linha"] else [], det
    if t == "habilidade":
        achados, linhas = [], []
        for termo in req["termos"]:
            for ln in perfil["linhas"]:
                if ln["secao"] != "objetivo" and _contem(ln["texto"], termo):
                    achados.append(termo)
                    if ln["texto"] not in linhas:
                        linhas.append(ln["texto"])
                    break
        c = min(1.0, len(achados) / req.get("min_termos", 1))
        return round(c, 2), linhas[:3], (f"encontrado: {', '.join(achados)}" if achados else "nenhum termo encontrado")
    if t == "idioma":
        i = perfil["idiomas"].get(req["idioma"])
        if not i:
            return 0.0, [], "não informado"
        minimo = {"basico": 1, "intermediario": 2, "avancado": 3, "fluente": 4}[req["nivel_min"]]
        c = 1.0 if i["nivel"] >= minimo else 0.4 if i["nivel"] == minimo - 1 else 0.0
        return c, [i["linha"]], i["rotulo"]
    raise ValueError(f"tipo de requisito desconhecido: {t}")


def avaliar(perfil: dict, vaga_id: str, base, cfg) -> dict:
    vaga = POR_ID[vaga_id]
    cit_vaga = f"vagas.md › {vaga['id']} · {vaga['titulo']}"
    componentes, faltando, perguntas = [], [], []
    for req in vaga["requisitos"]:
        c, linhas, detalhe = cobertura(req, perfil)
        comp = {"requisito": req["id"], "descricao": req["descricao"], "tipo": req["tipo"], "obrigatorio": req["obrigatorio"], "peso": req["peso"],
                "cobertura": c, "pontos": round(req["peso"] * c, 1), "evidencias": linhas, "detalhe": detalhe, "fonte": cit_vaga}
        componentes.append(comp)
        if req["obrigatorio"] and c == 0:
            faltando.append(req["descricao"])
        if c < 1:
            achado = base.buscar(req["descricao"] + " " + CONSULTA[req["tipo"]], arquivo="perguntas_entrevista.md", top_k=1)
            if achado and achado[0]["citacao"] not in {p["fonte"] for p in perguntas}:
                perguntas.append({"requisito": req["descricao"], "pergunta": achado[0]["texto"], "fonte": achado[0]["citacao"],
                                  "motivo": "sem evidência no currículo" if c == 0 else "evidência parcial"})
    nota = round(sum(c["pontos"] for c in componentes))
    faixa = "A" if nota >= cfg.faixa_a else "B" if nota >= cfg.faixa_b else "C"
    if faixa == "A" and faltando:
        faixa = "B"
    fortes = [c for c in sorted(componentes, key=lambda x: -x["pontos"]) if c["cobertura"] == 1][:2]
    fracos = [c for c in componentes if c["cobertura"] < 1]
    partes = [f"{nota}/100 · {ROTULO_FAIXA[faixa]}."]
    if fortes:
        partes.append("Comprovado: " + "; ".join(f"{c['descricao'].split(' (')[0].lower()} ({c['detalhe']})" if c["tipo"] == "experiencia"
                                                  else c["descricao"].split(" (")[0].lower() for c in fortes) + ".")
    if fracos:
        partes.append("A confirmar na entrevista: " + "; ".join(c["descricao"].split(" (")[0].lower() for c in fracos[:3]) + ".")
    if faltando:
        partes.append("Obrigatório sem evidência: vai para a pessoa decidir.")
    regra = "Nota baixa vai para revisão" if faixa == "C" or faltando else "Faixas da nota"
    politica = [f"politica_contratacao.md › {regra}", "politica_contratacao.md › Critérios proibidos"]
    if not perguntas:
        achado = base.buscar(vaga["requisitos"][0]["descricao"], arquivo="perguntas_entrevista.md", top_k=1)
        if achado:
            perguntas.append({"requisito": vaga["requisitos"][0]["descricao"], "pergunta": achado[0]["texto"], "fonte": achado[0]["citacao"],
                              "motivo": "aprofundar o requisito de maior peso"})
    return {"vaga_id": vaga_id, "nota": nota, "faixa": faixa, "rotulo_faixa": ROTULO_FAIXA[faixa], "componentes": componentes,
            "obrigatorios_sem_evidencia": faltando, "motivo": " ".join(partes), "politica": politica, "perguntas": perguntas[:4]}


def melhor_vaga(perfil: dict, base, cfg, vagas: list[str] | None = None) -> tuple[dict, list[dict]]:
    """Para currículo sem vaga indicada: avalia contra todas as vagas abertas e sugere a mais compatível."""
    res = [avaliar(perfil, v, base, cfg) for v in (vagas or list(POR_ID))]
    res.sort(key=lambda r: (-r["nota"], r["vaga_id"]))
    return res[0], [{"vaga_id": r["vaga_id"], "nota": r["nota"], "faixa": r["faixa"]} for r in res]

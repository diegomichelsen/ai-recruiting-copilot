"""
Extração do currículo: OCR (quando é imagem), leitura das seções e perfil cego.

- OCR: o texto digitalizado chega com a confiança do motor de OCR; trocas típicas (0↔o, 1↔l, 4↔a)
  são desfeitas dentro das palavras. Abaixo de MIN_CONFIANCA_OCR uma pessoa confere a leitura.
- Perfil cego: nome, contato, idade, data de nascimento, gênero, estado civil, filhos, endereço e foto
  são removidos ANTES da nota (src/triagem.py só recebe as linhas que sobraram). As categorias
  removidas ficam registradas para auditoria, nunca o conteúdo.
- Leitura: experiências (três formatos de data), anos por área com meses sobrepostos contados uma
  vez, escolaridade, idioma e disponibilidade de turnos. Cada dado guarda a linha que o comprova.
"""

from __future__ import annotations

import re

from src.texto import corrigir_ocr, normalizar, palavras, telefone_e164

REF = (2026, 12)  # "atual" nas experiências
MESES = {m: i + 1 for i, m in enumerate(["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"])}
AREAS = {
    "caixa": ["caixa", "pdv"],
    "atendimento": ["atendent", "atendimento", "recepcion", "balconist"],
    "vendas": ["vended", "vendas"],
    "estoque": ["estoqu", "reposit", "conferent", "logistic", "almoxarif", "separad", "expedic"],
    "lideranca": ["lider", "supervis", "encarregad", "coorden", "gerent"],
    "ecommerce": ["e-commerce", "ecommerce", "marketplace", "loja virtual"],
}
NIVEIS = {"fundamental": 1, "medio": 2, "superior_cursando": 3, "superior": 4, "pos": 5}
ROTULO_NIVEL = {0.5: "Fundamental incompleto", 1: "Fundamental completo", 1.5: "Médio em curso", 2: "Médio completo", 2.5: "Técnico",
                3: "Superior em curso", 4: "Superior completo", 5: "Pós-graduação"}
NIVEL_IDIOMA = {"basico": 1, "intermediario": 2, "avancado": 3, "fluente": 4}
SECOES = {"objetivo": "objetivo", "resumo": "objetivo", "experiencia profissional": "experiencia", "experiencia": "experiencia", "experiencias": "experiencia",
          "formacao": "formacao", "formacao academica": "formacao", "escolaridade": "formacao", "cursos e idiomas": "cursos", "cursos": "cursos",
          "idiomas": "cursos", "habilidades": "habilidades", "habilidades atualizado": "habilidades", "competencias": "habilidades",
          "disponibilidade": "disponibilidade"}
# categorias que nunca entram na nota (política de contratação › Critérios proibidos)
SENSIVEIS = [
    ("foto", r"\[?\s*foto\b"),
    ("idade", r"^idade\b|\btenho \d{2} anos\b|\b\d{2} anos de idade\b"),
    ("data_nascimento", r"^(data de )?nascimento\b|\bnascid[oa] em\b"),
    ("genero", r"^(sexo|genero)\b"),
    ("estado_civil", r"^estado civil\b|\b(casad[oa]|solteir[oa]|divorciad[oa]|viuv[oa])\b"),
    ("filhos", r"\b(mae|pai) de\b|\bfilhos?\b"),
    ("endereco", r"^endereco\b|^(rua|av|avenida)\b"),
    ("religiao", r"^religiao\b"),
]
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
RE_FONE = re.compile(r"\(?\b\d{2}\)?\s*9\d{4}[-\s]?\d{4}\b")
RE_P0 = re.compile(r"\((\d{2})/(\d{4})\s*[–—-]\s*(?:(\d{2})/(\d{4})|atual|atualmente|[o0] momento|hoje)\)")
RE_P1 = re.compile(r"^(\d{4})\s*-\s*(\d{4}|atual|atualmente)\s*\|\s*(.+?)\s*\|\s*(.+)$")
RE_P2 = re.compile(r"^(.+?) n[ao] (.+?), de (\w+) de (\d{4}) (?:(?:a|4) (\w+) de (\d{4})|ate [o0] momento)")


def _meses(ini: tuple[int, int], fim: tuple[int, int]) -> set[int]:
    a, b = ini[0] * 12 + ini[1] - 1, fim[0] * 12 + fim[1] - 1
    return set(range(a, b)) if b > a else set()


def areas_do_cargo(cargo: str) -> list[str]:
    n = normalizar(cargo)
    return [a for a, stems in AREAS.items() if any(s in n for s in stems)]


def ler_experiencia(original: str) -> dict | None:
    n = normalizar(original).strip(" •-")
    m = RE_P0.search(n)
    if m:
        ini = (int(m.group(2)), int(m.group(1)))
        fim = (int(m.group(4)), int(m.group(3))) if m.group(4) else REF
        cab = n[: m.start()].strip()
        cargo, _, empresa = re.split(r"\s+[—–-]\s+", cab, maxsplit=1)[0], None, (re.split(r"\s+[—–-]\s+", cab, maxsplit=1) + [""])[1]
    else:
        m = RE_P1.match(n)
        if m:
            # só o ano: conta do meio do ano de início ao meio do ano de saída (leitura conservadora)
            ini = (int(m.group(1)), 7)
            fim = REF if m.group(2).startswith("atual") else (int(m.group(2)), 7)
            cargo, empresa = m.group(3), m.group(4)
            if fim == ini:
                fim = (ini[0], 12)
        else:
            m = RE_P2.match(n)
            if not m or m.group(3) not in MESES:
                return None
            ini = (int(m.group(4)), MESES[m.group(3)])
            fim = (int(m.group(6)), MESES.get(m.group(5), 1)) if m.group(6) else REF
            cargo, empresa = m.group(1), m.group(2)
    meses = _meses(ini, fim)
    if not meses:
        return None
    return {"cargo": cargo.strip(), "empresa": (empresa or "").strip(), "ini": f"{ini[0]}-{ini[1]:02d}", "fim": None if fim == REF else f"{fim[0]}-{fim[1]:02d}",
            "anos": round(len(meses) / 12, 1), "areas": areas_do_cargo(cargo), "linha": original.strip(), "_meses": sorted(meses)}


def ler_escolaridade(linhas: list[str]) -> dict:
    melhor = {"nivel": 0, "rotulo": "Não informado", "linha": None}
    for orig in linhas:
        n = normalizar(orig)
        curso = re.search(r"cursando|andamento|incomplet", n)
        if re.search(r"pos-graduacao|pos graduacao|\bmba\b|especializacao", n):
            v = 5
        elif re.search(r"bacharel|superior|graduacao|tecnologo|licenciatura", n):
            v = 2 if "trancad" in n else 3 if curso else 4
        elif re.search(r"tecnico em", n):
            v = 2.5
        elif re.search(r"ensino medio|2o grau|segundo grau", n):
            v = 1.5 if curso else 2
        elif re.search(r"fundamental|1o grau|primeiro grau", n):
            v = 0.5 if curso else 1
        else:
            continue
        if v > melhor["nivel"]:
            melhor = {"nivel": v, "rotulo": ROTULO_NIVEL[v], "linha": orig.strip()}
    return melhor


def ler_disponibilidade(linhas: list[str]) -> dict:
    turnos: set[str] = set()
    usadas = []
    for orig in linhas:
        n = normalizar(orig)
        antes = set(turnos)
        if re.search(r"qualquer|todos os turnos|total", n):
            turnos |= {"manha", "tarde", "noite", "fim_de_semana"}
        if "integral" in n or "horario comercial" in n:
            turnos |= {"manha", "tarde"}
        if "manha" in n:
            turnos.add("manha")
        if "tarde" in n:
            turnos.add("tarde")
        if re.search(r"noite|noturn", n):
            turnos.add("noite")
        if re.search(r"fins? de semana|finais de semana|sabado|domingo|6x1|12x36", n):
            turnos.add("fim_de_semana")
        if turnos != antes:
            usadas.append(orig.strip())
    return {"turnos": sorted(turnos), "linha": " · ".join(usadas) or None}


def ler_idiomas(linhas: list[str]) -> dict:
    out = {}
    for orig in linhas:
        m = re.search(r"(ingles|espanhol)\W*(basico|intermediario|avancado|fluente)", normalizar(orig))
        if m:
            out[m.group(1)] = {"nivel": NIVEL_IDIOMA[m.group(2)], "rotulo": m.group(2), "linha": orig.strip()}
    return out


def sensivel(linha_norm: str) -> str | None:
    for cat, padrao in SENSIVEIS:
        if re.search(padrao, linha_norm):
            return cat
    return None


def extrair(texto: str, formato: str = "pdf_texto", ocr_confianca: float | None = None, nome: str = "") -> dict:
    """Lê o currículo e devolve contato (fora da nota), perfil cego e dados extraídos com a linha de evidência."""
    ocr = ocr_confianca is not None
    brutas = [ln for ln in str(texto or "").splitlines()]
    if ocr:  # a linha de contato fica crua: corrigir dígitos quebraria e-mail
        brutas = [ln if "@" in ln else corrigir_ocr(ln) for ln in brutas]
    emails = RE_EMAIL.findall(texto or "")
    fones = [telefone_e164(f) for f in RE_FONE.findall(texto or "")]
    chave_nome = set(palavras(nome))
    removidos: dict[str, int] = {}
    cegas, secao, por_secao = [], "topo", {}
    for i, orig in enumerate(brutas):
        n = normalizar(orig).strip()
        if not n:
            continue
        cab = " ".join(palavras(n))
        if cab in SECOES and len(n) < 40:
            secao = SECOES[cab]
            continue
        cat = None
        if RE_EMAIL.search(orig) or RE_FONE.search(orig):
            cat = "contato"
        elif i == 0 or (chave_nome and set(palavras(n)) and set(palavras(n)) <= chave_nome):
            cat = "nome"
        else:
            cat = sensivel(n)
        if cat:
            removidos[cat] = removidos.get(cat, 0) + 1
            continue
        cegas.append({"secao": secao, "texto": orig.strip()})
        por_secao.setdefault(secao, []).append(orig.strip())
    exps = []
    for ln in cegas:
        e = ler_experiencia(ln["texto"])
        if e:
            exps.append(e)
    escolaridade = ler_escolaridade(por_secao.get("formacao", []) + por_secao.get("cursos", []))
    disp_linhas = por_secao.get("disponibilidade", []) + [x["texto"] for x in cegas if normalizar(x["texto"]).startswith("disponib")]
    estrutura = 1.0 if (exps or any("primeiro emprego" in normalizar(x["texto"]) for x in cegas)) and escolaridade["nivel"] else 0.5
    confianca = round(min(ocr_confianca if ocr else 1.0, estrutura), 2)
    return {
        "contato": {"email": emails[0].lower() if emails else None, "telefone": fones[0] if fones else None},
        "formato": formato, "ocr": ocr, "confianca": confianca, "confianca_ocr": ocr_confianca, "estrutura_ok": estrutura == 1.0,
        "removidos": dict(sorted(removidos.items())), "linhas": cegas,
        "experiencias": exps, "escolaridade": escolaridade, "disponibilidade": ler_disponibilidade(disp_linhas),
        "idiomas": ler_idiomas(por_secao.get("cursos", []) + por_secao.get("habilidades", [])),
    }


def anos_em(perfil: dict, areas: list[str]) -> tuple[float, list[str]]:
    """Anos nas áreas pedidas, sem contar duas vezes meses sobrepostos, e as linhas que comprovam."""
    meses: set[int] = set()
    linhas = []
    for e in perfil["experiencias"]:
        if set(e["areas"]) & set(areas):
            meses |= set(e["_meses"])
            linhas.append(e["linha"])
    return round(len(meses) / 12, 1), linhas


def publico(perfil: dict) -> dict:
    """Perfil sem campos internos (para o painel e o banco)."""
    return {**perfil, "experiencias": [{k: v for k, v in e.items() if not k.startswith("_")} for e in perfil["experiencias"]]}

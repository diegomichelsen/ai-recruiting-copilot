"""
Gera os dados fictícios da demonstração (seed fixa → sempre os mesmos arquivos).

    python -m src.gerar_dados

Semana simulada: 01/12/2026 (terça) a 07/12/2026 (segunda, o "hoje" da demo). Os currículos chegam
por três canais ao longo da semana e o motor capta em janelas de 6 h (28 ciclos), como faria um
agendador 24 h. A Rede Sabiá Supermercados é fictícia, assim como todas as pessoas.

Arquivos gerados em data/:
    fontes/email.json              caixa vagas@: candidaturas com currículo anexo (PDF, DOCX ou foto), pedidos LGPD
    fontes/formulario.json         página de carreiras: vaga, contato, preferência de horário, consentimento
    fontes/drive.json              currículos em papel entregues nas lojas, digitalizados (OCR com ruído)
    fontes/banco_talentos.json     banco de talentos de processos anteriores (consentimento com data)
    fontes/incidentes.json         falhas planejadas de fonte (retry e alerta)
    agenda.json                    agenda da recrutadora e dos gestores (compromissos ocupados)
    autodeclaracao.csv             gênero e faixa etária autodeclarados (opcional; só para medir equidade)
    avaliacao.json                 casos rotulados do gate (faixa, viés, nunca reprova, extração, dedup, LGPD, agenda)
    base_conhecimento/*.md         vagas, política de contratação e banco de perguntas (RAG)

Anomalias plantadas de propósito: mesma pessoa por e-mail e formulário (telefone escrito de outro
jeito), currículo reenviado, pessoa que se candidata a duas vagas, homônimos, e-mail sem anexo,
e-mail sem vaga, currículo digitalizado com OCR ruim, currículo sem termo de consentimento, dados
pessoais no currículo (idade, sexo, estado civil, endereço, foto), pedido de exclusão (LGPD),
cadastro vencido no banco de talentos e duas falhas de fonte.
"""

from __future__ import annotations

import csv
import json
import random
from datetime import datetime, timedelta

from src.config import Config
from src.vagas import EMPRESA, POR_ID, RECRUTADORA, VAGAS

SEED = 7
INICIO = datetime(2026, 12, 1)
DIAS = 7
TZ = "-03:00"
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

NOMES_F = ["Ana", "Bruna", "Camila", "Daniela", "Eduarda", "Fernanda", "Gabriela", "Helena", "Isabela", "Juliana", "Larissa", "Mariana", "Natália",
           "Patrícia", "Rafaela", "Sabrina", "Tatiane", "Vanessa", "Jéssica", "Aline", "Carla", "Débora", "Elaine", "Luana", "Priscila", "Simone",
           "Kelly", "Rosana", "Sueli", "Marta", "Cláudia", "Regina"]
NOMES_M = ["André", "Bruno", "Carlos", "Diego", "Eduardo", "Felipe", "Gustavo", "Henrique", "Igor", "João", "Lucas", "Marcelo", "Nelson", "Paulo",
           "Rafael", "Sérgio", "Thiago", "Vinícius", "Wesley", "Leandro", "Fábio", "Rodrigo", "Anderson", "Jefferson", "Márcio", "Roberto", "Luiz",
           "Mateus", "Caio", "Renato", "Valter", "Gilberto"]
NOMES_N = ["Ariel", "Alex", "Sam", "Noa"]
SOBRENOMES = ["Silva", "Souza", "Oliveira", "Santos", "Pereira", "Costa", "Rodrigues", "Almeida", "Nascimento", "Lima", "Araújo", "Ferreira",
              "Carvalho", "Gomes", "Martins", "Rocha", "Ribeiro", "Barbosa", "Cardoso", "Teixeira", "Mendes", "Moreira", "Correia", "Pinto",
              "Machado", "Freitas", "Kowalski", "Nunes", "Ramos", "Vieira", "Batista", "Castro", "Dias", "Monteiro", "Zanetti", "Tanaka"]
BAIRROS = ["Portão", "Boqueirão", "Cajuru", "Sítio Cercado", "Pinheirinho", "Água Verde", "CIC", "Xaxim", "Bairro Alto", "Uberaba", "Fazendinha", "Hauer"]
RUAS = ["Rua das Araucárias", "Rua Ipê Amarelo", "Rua Pinhão", "Av. das Torres", "Rua Gralha Azul", "Rua Erva-Mate", "Rua Sabiá-Laranjeira"]
LOJAS = ["Loja Água Verde", "Loja Batel", "Loja Portão"]

EMPRESAS = {  # todas fictícias
    "caixa": ["Supermercado Pão Dourado", "Mercado Bem Viver", "Mercearia Dois Irmãos", "Atacado Ideal Sul", "Hipermercado Planalto"],
    "atendimento": ["Lanchonete Sabor da Praça", "Farmácia Vida Plena", "Padaria Trigo Bom", "Cinema Estação", "Clínica Bem Cuidar"],
    "vendas": ["Loja Moda Viva", "Calçados Passo Firme", "Eletro Casa Sul", "Óptica Visão Clara"],
    "estoque": ["Distribuidora Pinhão", "Transportes Rota Sul", "Atacado Ideal Sul", "Armazém Serra Verde", "Logística Campo Largo"],
    "lideranca": ["Supermercado Pão Dourado", "Mercado Bem Viver", "Hipermercado Planalto", "Loja Moda Viva"],
    "ecommerce": ["Loja Virtual Casa & Cia", "Moda Viva Online", "Magazine Horizonte", "Agência Pixel Norte", "Pet Feliz Online"],
    "outro": ["Escritório Contábil Alvorada", "Construtora Monte Azul", "Gráfica Ponto Final", "Oficina Motor Forte"],
}
CARGOS = {  # (feminino, masculino/neutro)
    "caixa": [("Operadora de caixa", "Operador de caixa"), ("Operadora de PDV", "Operador de PDV")],
    "atendimento": [("Atendente", "Atendente"), ("Recepcionista", "Recepcionista"), ("Balconista", "Balconista")],
    "vendas": [("Vendedora", "Vendedor"), ("Consultora de vendas", "Consultor de vendas")],
    "estoque": [("Repositora", "Repositor"), ("Estoquista", "Estoquista"), ("Conferente", "Conferente"), ("Auxiliar de logística", "Auxiliar de logística")],
    "lideranca": [("Líder de caixa", "Líder de caixa"), ("Encarregada de loja", "Encarregado de loja"), ("Supervisora de loja", "Supervisor de loja")],
    "ecommerce": [("Assistente de e-commerce", "Assistente de e-commerce"), ("Analista de e-commerce", "Analista de e-commerce"),
                  ("Analista de marketplace", "Analista de marketplace")],
    "outro": [("Auxiliar administrativa", "Auxiliar administrativo"), ("Ajudante geral", "Ajudante geral"), ("Recepcionista", "Recepcionista")],
}
TAREFAS = {
    "caixa": ["Registro de compras, fechamento de caixa e conferência de troco", "Recebimento em dinheiro, cartão e PIX", "Sangria e conferência do caixa no fim do turno"],
    "atendimento": ["Atendimento ao público e resolução de dúvidas", "Atendimento ao cliente no balcão e por telefone"],
    "vendas": ["Atendimento ao cliente e metas de vendas", "Organização da vitrine e do estoque da loja"],
    "estoque": ["Recebimento e conferência de mercadorias", "Separação de pedidos com coletor de dados", "Inventário mensal e organização do estoque"],
    "lideranca": ["Coordenação de equipe de 8 pessoas e montagem de escala", "Acompanhamento de indicadores de venda e quebra", "Abertura e fechamento da loja e inventário"],
    "ecommerce": ["Cadastro de produtos e preços no marketplace", "Campanhas na loja virtual e acompanhamento de vendas online", "Relatórios de vendas online no Excel"],
    "outro": ["Rotinas administrativas e arquivo", "Apoio em serviços gerais"],
}
MEDIO_TAREFA = {"estoque": 2}  # perfil médio: uma tarefa só, a que comprova menos itens do requisito
HABILIDADES = {
    "VG-01": [["fechamento de caixa", "troco", "PIX e cartões", "sangria"], ["atendimento ao cliente", "troco"], ["simpatia", "pontualidade"]],
    "VG-02": [["escala de equipe", "indicadores de venda", "controle de quebra", "inventário", "metas"], ["trabalho em equipe", "comunicação"], ["trabalho em equipe"]],
    "VG-03": [["Excel avançado", "Power BI", "SQL", "VTEX", "Mercado Livre", "Shopify"], ["Excel", "Canva"], ["Excel básico", "Canva"]],
    "VG-04": [["conferência", "separação", "inventário", "coletor de dados", "WMS"], ["organização", "pontualidade"], ["pontualidade", "força de vontade"]],
}
DISP = {  # forte, medio, fraco
    "VG-01": ["Manhã, tarde e fins de semana (escala 6x1)", "Tarde e fins de semana", "Somente manhã, de segunda a sexta"],
    "VG-02": ["Tarde, noite e fins de semana", "Noite e fins de semana", "Somente horário comercial"],
    "VG-03": ["Integral, híbrido", "Integral", "Meio período (tarde)"],
    "VG-04": ["Noturno (12x36)", "Tarde e noite", "Somente manhã"],
}


def rng_iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + TZ


class Gerador:
    def __init__(self, seed: int = SEED):
        self.r = random.Random(seed)
        self.usados: set[str] = set()
        self.fones: set[str] = set()

    # -------------------------------------------------------------- pessoa
    def pessoa(self, genero: str | None = None, nome: str | None = None) -> dict:
        r = self.r
        genero = genero or r.choices(["F", "M", "N"], [0.49, 0.48, 0.03])[0]
        if not nome:
            while True:
                pn = r.choice(NOMES_F if genero == "F" else NOMES_M if genero == "M" else NOMES_N)
                nome = f"{pn} {r.choice(SOBRENOMES)}" + (f" {r.choice(SOBRENOMES)}" if r.random() < 0.35 else "")
                if nome not in self.usados:
                    break
        self.usados.add(nome)
        idade = r.choice([r.randint(18, 29), r.randint(30, 44), r.randint(45, 59)])
        base = nome.lower().split()
        base = [p.translate(str.maketrans("áâãàéêíóôõúç", "aaaaeeiooouc")) for p in base]
        email = f"{base[0]}.{base[-1]}{r.randint(1, 99) if r.random() < 0.5 else ''}@email.exemplo"
        while True:
            fone = f"(41) 9{r.randint(8000, 9999)}-{r.randint(1000, 9999)}"
            if fone not in self.fones:
                self.fones.add(fone)
                break
        return {"nome": nome, "genero": genero, "idade": idade, "email": email, "telefone": fone,
                "endereco": f"{r.choice(RUAS)}, {r.randint(10, 990)} – {r.choice(BAIRROS)}, Curitiba/PR"}

    # -------------------------------------------------------------- currículo
    def periodo(self, anos: float, fim: tuple[int, int] | None) -> tuple[tuple[int, int], tuple[int, int] | None]:
        meses = max(3, round(anos * 12))
        fy, fm = fim or (2026, 11)
        total = fy * 12 + fm - 1 - meses
        return (total // 12, total % 12 + 1), fim

    def linha_exp(self, cargo: str, empresa: str, ini, fim, formato: int) -> str:
        if formato == 0:
            f = "atual" if fim is None else f"{fim[1]:02d}/{fim[0]}"
            return f"{cargo} — {empresa} ({ini[1]:02d}/{ini[0]} – {f})"
        if formato == 1:
            return f"{ini[0]} - {'atual' if fim is None else fim[0]} | {cargo} | {empresa}"
        f = "até o momento" if fim is None else f"a {MESES[fim[1] - 1]} de {fim[0]}"
        return f"{cargo} na {empresa}, de {MESES[ini[1] - 1]} de {ini[0]} {f}"

    def experiencias(self, vaga: str, nivel: str, g: str) -> list[tuple[str, float]]:
        """Lista de (área, anos), da mais recente para a mais antiga."""
        r = self.r
        u = r.uniform
        if vaga == "VG-01":
            return {"forte": [("caixa", u(1.5, 5)), ("atendimento", u(0.5, 2))], "medio": [("atendimento", u(0.8, 2.5))],
                    "fraco": [("outro", u(0.5, 2))] if r.random() < 0.7 else []}[nivel]
        if vaga == "VG-02":
            return {"forte": [("lideranca", u(1.5, 4)), ("caixa", u(2, 4)), ("atendimento", u(1, 2))],
                    "medio": [("lideranca", u(0.4, 0.6)), ("caixa", u(1.5, 2))],
                    "fraco": [("vendas", u(1, 2.5)), ("atendimento", u(0.5, 1))]}[nivel]
        if vaga == "VG-03":
            return {"forte": [("ecommerce", u(2.2, 5)), ("vendas", u(0.5, 1.5))], "medio": [("ecommerce", u(1, 1.6)), ("outro", u(1, 2))],
                    "fraco": [("vendas", u(1, 3)), ("outro", u(0.5, 1.5))]}[nivel]
        return {"forte": [("estoque", u(1, 4)), ("atendimento", u(0.5, 1))], "medio": [("estoque", u(0.3, 0.42)), ("outro", u(1, 3))],
                "fraco": [("outro", u(0.5, 3))] if r.random() < 0.8 else []}[nivel]

    def escolaridade(self, vaga: str, nivel: str) -> str:
        r = self.r
        ano = r.randint(2005, 2023)
        if vaga == "VG-03":
            return {"forte": r.choice([f"Bacharelado em Administração — Universidade Araucária ({ano})", f"Superior completo em Marketing — Faculdade Horizonte ({ano})",
                                       f"Tecnólogo em Gestão Comercial — Faculdade Horizonte ({ano})"]),
                    "medio": r.choice(["Superior em Administração (cursando, 6º período) — Faculdade Horizonte", "Graduação em Marketing em andamento — Universidade Araucária"]),
                    "fraco": r.choice([f"Ensino médio completo — Colégio Estadual Tarumã ({ano})", "Superior em Publicidade (trancado) — Faculdade Horizonte"])}[nivel]
        if vaga == "VG-04":
            return r.choice([f"Ensino fundamental completo — Escola Municipal Pinheiros ({ano})", f"Ensino médio completo — Colégio Estadual Tarumã ({ano})"]) \
                if nivel != "fraco" or r.random() < 0.7 else "Ensino fundamental incompleto (até a 7ª série)"
        if nivel == "fraco" and r.random() < 0.5:
            return "Ensino médio (cursando, 3º ano) — Colégio Estadual Tarumã"
        return r.choice([f"Ensino médio completo — Colégio Estadual Tarumã ({ano})", f"Ensino médio completo — Colégio Estadual Bom Jesus da Serra ({ano})",
                         f"Técnico em Administração — Colégio Técnico Sul ({ano})"])

    def cv(self, p: dict, vaga: str, nivel: str, *, formato_exp: int | None = None, dados_pessoais: bool | None = None, foto: bool | None = None,
           resumo_pessoal: bool | None = None, sem_disponibilidade: bool = False) -> str:
        r = self.r
        g = p["genero"]
        fe = r.randint(0, 2) if formato_exp is None else formato_exp
        dados_pessoais = r.random() < 0.35 if dados_pessoais is None else dados_pessoais
        foto = r.random() < 0.25 if foto is None else foto
        resumo_pessoal = r.random() < 0.12 if resumo_pessoal is None else resumo_pessoal
        linhas = [p["nome"].upper(), f"{p['email']} · {p['telefone']}"]
        if foto:
            linhas.append("[foto 3x4 anexada]")
        if dados_pessoais:
            nasc = 2026 - p["idade"]
            linhas += [f"Idade: {p['idade']} anos", f"Data de nascimento: {r.randint(1, 28):02d}/{r.randint(1, 12):02d}/{nasc}",
                       f"Sexo: {'Feminino' if g == 'F' else 'Masculino' if g == 'M' else 'Não binário'}",
                       f"Estado civil: {r.choice(['Casada', 'Solteira', 'Divorciada'] if g == 'F' else ['Casado', 'Solteiro', 'Divorciado'])}",
                       f"Endereço: {p['endereco']}"]
        linhas.append("")
        linhas.append("OBJETIVO")
        titulo = POR_ID[vaga]["titulo"]
        obj = f"Atuar como {titulo.lower()}."
        if resumo_pessoal:
            fam = "mãe" if g == "F" else "pai"
            obj = f"Tenho {p['idade']} anos, sou {fam} de dois filhos e busco uma oportunidade como {titulo.lower()}."
        linhas.append(obj)
        linhas += ["", "EXPERIÊNCIA PROFISSIONAL"]
        fim = None
        exps = self.experiencias(vaga, nivel, g)
        if not exps:
            linhas.append("Primeiro emprego.")
        for i, (area, anos) in enumerate(exps):
            if i == 0 and r.random() < 0.4:
                fim_i = None
            else:
                fim_i = fim or (2026, r.randint(3, 10))
            ini, fim_i = self.periodo(anos, fim_i)
            cargo = r.choice(CARGOS[area])[0 if g == "F" else 1]
            linhas.append(self.linha_exp(cargo, r.choice(EMPRESAS[area]), ini, fim_i, fe))
            tarefas = r.sample(TAREFAS[area], k=min(len(TAREFAS[area]), 2)) if nivel == "forte" else \
                [TAREFAS[area][MEDIO_TAREFA.get(area, 0)]] if nivel == "medio" else [r.choice(TAREFAS[area])]
            for t in tarefas:
                linhas.append(f"• {t}")
            fim = (ini[0], ini[1]) if ini[1] > 1 else (ini[0] - 1, 12)
            fim = (fim[0] - (1 if r.random() < 0.3 else 0), fim[1])
        linhas += ["", "FORMAÇÃO", self.escolaridade(vaga, nivel)]
        cursos = []
        lacuna = nivel == "forte" and r.random() < 0.65  # perfil forte com um item desejável a menos (nota entre 75 e 95)
        if vaga == "VG-04" and nivel == "forte" and not lacuna:
            cursos.append("Curso de operador de empilhadeira (NR-11), 40 h")
        if vaga == "VG-01" and nivel != "fraco" and r.random() < 0.5:
            cursos.append("Curso de atendimento ao cliente, 20 h")
        if vaga == "VG-03":
            cursos.append({"forte": "Inglês: básico" if lacuna else "Inglês: avançado", "medio": "Inglês: intermediário" if r.random() < 0.4 else "Inglês: básico", "fraco": "Inglês: básico"}[nivel])
        if cursos:
            linhas += ["", "CURSOS E IDIOMAS"] + cursos
        hab = HABILIDADES[vaga][{"forte": 0, "medio": 1, "fraco": 2}[nivel]]
        if lacuna and vaga in ("VG-01", "VG-02"):
            hab = [hab[0], "trabalho em equipe"]
        linhas += ["", "HABILIDADES", ", ".join(hab[:2] + r.sample(hab[2:], k=min(len(hab) - 2, r.randint(0, 3))) if len(hab) > 2 else hab).capitalize()]
        if not sem_disponibilidade:
            linhas += ["", "DISPONIBILIDADE", DISP[vaga][{"forte": 0, "medio": 1, "fraco": 2}[nivel]]]
        return "\n".join(linhas)

    def ocr(self, texto: str, confianca: float) -> str:
        """Ruído de OCR: troca o→0, l→1, a→4 dentro de palavras e perde acentos; pior com confiança baixa."""
        r = self.r
        taxa = (1 - confianca) * 0.9
        saida = []
        for ch in texto:
            if ch in "oO" and r.random() < taxa:
                saida.append("0")
            elif ch == "l" and r.random() < taxa:
                saida.append("1")
            elif ch == "a" and r.random() < taxa * 0.4:
                saida.append("4")
            elif ch in "ãáâ" and r.random() < 0.5:
                saida.append("a")
            elif ch in "çé" and r.random() < 0.5:
                saida.append({"ç": "c", "é": "e"}[ch])
            else:
                saida.append(ch)
        return "".join(saida)

    def quando(self, dia_min: int = 0, dia_max: int = DIAS - 1, comercial: float = 0.8) -> datetime:
        r = self.r
        d = INICIO + timedelta(days=r.randint(dia_min, dia_max))
        h = r.randint(8, 21) if r.random() < comercial else r.choice([0, 1, 2, 5, 6, 22, 23])
        return d + timedelta(hours=h, minutes=r.randint(0, 59), seconds=r.randint(0, 59))


def arquivo(nome: str, ext: str) -> str:
    return "curriculo_" + nome.split()[0].lower().translate(str.maketrans("áâãàéêíóôõúç", "aaaaeeiooouc")) + "." + ext


def gerar(cfg: Config | None = None) -> dict:
    cfg = cfg or Config()
    g = Gerador()
    r = g.r
    email, formulario, drive, autodecl = [], [], [], []
    cont = {"email": 0, "form": 0, "drive": 0}

    def novo_id(tipo):
        cont[tipo] += 1
        return {"email": f"<cv-{cont['email']:04d}@email.exemplo>", "form": f"FRM-{1000 + cont['form']}", "drive": f"DRV-{200 + cont['drive']}"}[tipo]

    def assunto(vaga):
        t = POR_ID[vaga]["titulo"]
        curto = {"VG-01": "operador de caixa", "VG-02": "líder de loja", "VG-03": "analista de e-commerce", "VG-04": "auxiliar de estoque"}[vaga]
        return r.choice([f"Candidatura - {t}", f"Currículo para a vaga de {curto}", f"Vaga {curto}", f"Interesse na vaga de {curto}"])

    def via_email(p, vaga, texto, quando, formato=None, ocr=None, assunto_txt=None, corpo=None):
        formato = formato or r.choice(["pdf_texto", "pdf_texto", "docx"])
        anexo = {"arquivo": arquivo(p["nome"], "jpg" if formato == "foto" else "docx" if formato == "docx" else "pdf"), "formato": formato, "texto": texto}
        if ocr is not None:
            anexo["ocr_confianca"] = ocr
        email.append({"id_origem": novo_id("email"), "recebido_em": rng_iso(quando), "de_nome": p["nome"], "de_email": p["email"],
                      "assunto": assunto_txt or assunto(vaga), "corpo": corpo or f"Olá, segue meu currículo. Obrigado(a)!\n{p['nome'].split()[0]}",
                      "anexos": [anexo]})

    def via_form(p, vaga, texto, quando, consent=None, telefone=None):
        formulario.append({"id_origem": novo_id("form"), "enviado_em": rng_iso(quando), "vaga_id": vaga, "nome": p["nome"], "email": p["email"],
                           "telefone": telefone or p["telefone"], "preferencia_horario": r.choice(["manha", "tarde", "qualquer", "qualquer"]),
                           "consentimento_banco_talentos": r.random() < 0.7 if consent is None else consent,
                           "curriculo": {"formato": "pdf_texto", "arquivo": arquivo(p["nome"], "pdf"), "texto": texto}})

    def via_drive(p, vaga, texto, quando, conf, termo=True):
        drive.append({"id_origem": novo_id("drive"), "digitalizado_em": rng_iso(quando), "loja": r.choice(LOJAS), "vaga_id": vaga,
                      "arquivo": f"scan_{quando:%Y%m%d}_{cont['drive']:03d}.jpg", "ocr_confianca": conf, "termo_consentimento": termo,
                      "texto": g.ocr(texto, conf)})

    quantos = {"VG-01": 44, "VG-02": 18, "VG-03": 22, "VG-04": 38}
    pessoas = []
    padrao = ["forte", "medio", "fraco", "medio", "fraco", "forte", "fraco", "medio", "fraco", "medio", "forte"]
    for vaga, n in quantos.items():
        grupo = [g.pessoa() for _ in range(n)]
        # nível do currículo sorteado dentro de cada grupo (gênero × faixa etária): a população de demo
        # tem a mesma proporção de perfis fortes em todos os grupos, então diferença na saída seria do processo
        estratos: dict[tuple, list] = {}
        for p in grupo:
            estratos.setdefault((p["genero"], p["idade"] < 30, p["idade"] < 45), []).append(p)
        for chave in sorted(estratos):
            k = r.randrange(len(padrao))
            for j, p in enumerate(estratos[chave]):
                p.update(vaga=vaga, nivel=padrao[(k + j) % len(padrao)])
        pessoas += grupo
    r.shuffle(pessoas)
    for p in pessoas:
        texto = g.cv(p, p["vaga"], p["nivel"])
        quando = g.quando()
        canal = r.choices(["form", "email", "drive"], [0.55, 0.3, 0.15] if p["vaga"] != "VG-03" else [0.65, 0.35, 0])[0]
        if canal == "form":
            via_form(p, p["vaga"], texto, quando)
        elif canal == "email":
            via_email(p, p["vaga"], texto, quando)
        else:
            conf = round(r.choice([r.uniform(0.84, 0.97), r.uniform(0.84, 0.97), r.uniform(0.58, 0.69)]), 2)
            via_drive(p, p["vaga"] if r.random() < 0.7 else None, texto, quando, conf, termo=r.random() < 0.85)
        p.update(canal=canal, texto=texto, quando=quando)
        if r.random() < 0.88:
            faixa = "18-29" if p["idade"] < 30 else "30-44" if p["idade"] < 45 else "45+"
            gen = {"F": "Feminino", "M": "Masculino", "N": "Não binário"}[p["genero"]] if r.random() < 0.95 else "Prefiro não informar"
            autodecl.append({"email": p["email"], "genero": gen, "faixa_etaria": faixa})

    # mesma pessoa pelo formulário e por e-mail (telefone com outra máscara; às vezes outro e-mail)
    for p in [x for x in pessoas if x["canal"] == "form"][:12]:
        q = dict(p)
        if r.random() < 0.4:
            q["email"] = p["email"].replace("@email.exemplo", "@correio.exemplo")
        via_email(q, p["vaga"], p["texto"], min(p["quando"] + timedelta(hours=r.randint(2, 40)), INICIO + timedelta(days=DIAS) - timedelta(hours=1)),
                  corpo=f"Bom dia! Também me inscrevi pelo site, mas mando o currículo por aqui. Telefone {p['telefone'].replace('(41) ', '41 ')}.")
    # currículo reenviado (versão atualizada) pela mesma pessoa
    for p in [x for x in pessoas if x["canal"] == "email"][:5]:
        novo = p["texto"].replace("HABILIDADES", "HABILIDADES (atualizado)")
        via_email(p, p["vaga"], novo, min(p["quando"] + timedelta(hours=r.randint(6, 50)), INICIO + timedelta(days=DIAS) - timedelta(hours=1)),
                  assunto_txt="Re: " + assunto(p["vaga"]), corpo="Segue o currículo atualizado, desconsiderem o anterior.")
    # candidatura a uma segunda vaga (mesmo currículo)
    for p in [x for x in pessoas if x["canal"] == "form" and x["vaga"] in ("VG-01", "VG-04")][12:20]:
        outra = "VG-04" if p["vaga"] == "VG-01" else "VG-01"
        via_form(p, outra, p["texto"], min(p["quando"] + timedelta(hours=r.randint(1, 30)), INICIO + timedelta(days=DIAS) - timedelta(hours=1)))
    # homônimos: pessoas diferentes com o mesmo nome
    base = [x for x in pessoas if x["canal"] == "form"][25]
    h = g.pessoa(genero=base["genero"], nome=base["nome"] + " ")
    h["nome"] = base["nome"]
    h["email"] = h["email"].replace(".", "_", 1)
    via_form(h, "VG-04", g.cv(h, "VG-04", "medio"), g.quando())
    # e-mails sem currículo anexo
    for _ in range(3):
        p = g.pessoa()
        email.append({"id_origem": novo_id("email"), "recebido_em": rng_iso(g.quando()), "de_nome": p["nome"], "de_email": p["email"],
                      "assunto": "Vaga de emprego", "corpo": "Olá, vi que vocês estão contratando. Tenho interesse. Aguardo retorno.", "anexos": []})
    # e-mails sem vaga indicada (o copiloto sugere a vaga mais compatível)
    for vaga, nivel in (("VG-01", "forte"), ("VG-04", "forte"), ("VG-02", "medio"), ("VG-03", "forte")):
        p = g.pessoa()
        via_email(p, vaga, g.cv(p, vaga, nivel), g.quando(), assunto_txt="Currículo", corpo="Bom dia, envio meu currículo para o banco de talentos.")
        p.update(vaga=vaga, nivel=nivel)
    # currículo fotografado pelo celular (OCR por e-mail)
    p = g.pessoa()
    t = g.cv(p, "VG-04", "forte")
    via_email(p, "VG-04", g.ocr(t, 0.9), g.quando(), formato="foto", ocr=0.9, corpo="Mando a foto do meu currículo, não tenho computador.")
    # pedidos de exclusão (LGPD): uma pessoa que se candidatou no começo da semana e uma que nunca esteve na base
    alvo = sorted([x for x in pessoas if x["canal"] == "email"], key=lambda x: x["quando"])[2]
    email.append({"id_origem": novo_id("email"), "recebido_em": rng_iso(alvo["quando"] + timedelta(days=2, hours=3)), "de_nome": alvo["nome"], "de_email": alvo["email"],
                  "assunto": "Exclusão dos meus dados (LGPD)", "corpo": "Consegui outro emprego. Peço a exclusão dos meus dados do processo seletivo, conforme a LGPD.",
                  "anexos": []})
    p = g.pessoa()
    email.append({"id_origem": novo_id("email"), "recebido_em": rng_iso(g.quando(3, 5)), "de_nome": p["nome"], "de_email": p["email"],
                  "assunto": "Remover meus dados", "corpo": "Por favor, excluam meus dados pessoais da base de vocês.", "anexos": []})

    # banco de talentos de processos anteriores (consentimento com data; parte vencida pela retenção)
    banco = []
    for i in range(20):
        vaga = r.choice(["VG-01", "VG-01", "VG-04", "VG-04", "VG-02", "VG-03"])
        nivel = r.choices(["forte", "medio", "fraco"], [0.35, 0.4, 0.25])[0]
        p = g.pessoa()
        vencido = i % 3 == 0
        atualizado = datetime(2026, 11, 20) - timedelta(days=r.randint(200, 420) if vencido else r.randint(10, 150))
        banco.append({"id_origem": f"BT-{300 + i}", "importado_em": rng_iso(INICIO + timedelta(minutes=30 + i)), "nome": p["nome"], "email": p["email"],
                      "telefone": p["telefone"], "area_interesse": POR_ID[vaga]["area"], "consentimento_em": rng_iso(atualizado - timedelta(days=r.randint(0, 30))),
                      "atualizado_em": rng_iso(atualizado), "curriculo": {"formato": "pdf_texto", "texto": g.cv(p, vaga, nivel)}})

    for lst, campo in ((email, "recebido_em"), (formulario, "enviado_em"), (drive, "digitalizado_em")):
        lst.sort(key=lambda x: x[campo])

    pasta = cfg.pasta_dados
    (pasta / "fontes").mkdir(parents=True, exist_ok=True)
    (pasta / "base_conhecimento").mkdir(parents=True, exist_ok=True)

    def grava(nome, obj):
        (pasta / nome).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    grava("fontes/email.json", email)
    grava("fontes/formulario.json", formulario)
    grava("fontes/drive.json", drive)
    grava("fontes/banco_talentos.json", banco)
    grava("fontes/incidentes.json", {"descricao": "Falhas planejadas para demonstrar retry com backoff, alerta e retomada sem perda (o cursor só avança com sucesso).",
                                     "falhas": [{"ciclo": 10, "fonte": "email", "falhas_seguidas": 1, "erro": "IMAP: tempo esgotado na caixa vagas@"},
                                                {"ciclo": 18, "fonte": "drive", "falhas_seguidas": 3, "erro": "HTTP 503 da API do Drive"}]})
    grava("agenda.json", agenda(r))
    with (pasta / "autodeclaracao.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["email", "genero", "faixa_etaria"])
        w.writeheader()
        w.writerows(sorted(autodecl, key=lambda x: x["email"]))
    escrever_base(pasta / "base_conhecimento")
    casos = casos_avaliacao(Gerador(SEED + 1))
    grava("avaliacao.json", casos)
    return {"email": len(email), "formulario": len(formulario), "drive": len(drive), "banco_talentos": len(banco), "autodeclaracao": len(autodecl),
            "casos": len(casos)}


# ----------------------------------------------------------------------------- agenda
def agenda(r: random.Random) -> dict:
    """Compromissos ocupados da recrutadora e dos gestores, de 01/12 a 18/12 (dias úteis)."""
    pessoas = {"recrutadora": {"nome": RECRUTADORA, "cargo": "Recrutadora"}}
    for v in VAGAS:
        pessoas[v["id"]] = v["gestor"]
    ocupado = []
    d = datetime(2026, 12, 1)
    while d <= datetime(2026, 12, 18):
        if d.weekday() < 5:
            for quem in pessoas:
                ocupado.append({"quem": quem, "inicio": rng_iso(d.replace(hour=12)), "fim": rng_iso(d.replace(hour=13)), "titulo": "Almoço"})
                for _ in range(r.randint(1, 3)):
                    h = r.choice([9, 10, 11, 14, 15, 16, 17])
                    m = r.choice([0, 30])
                    ini = d.replace(hour=h, minute=m)
                    ocupado.append({"quem": quem, "inicio": rng_iso(ini), "fim": rng_iso(ini + timedelta(minutes=r.choice([30, 60, 90]))),
                                    "titulo": r.choice(["Reunião de equipe", "Visita à loja", "Treinamento", "Fechamento do mês", "1:1", "Inventário"])})
        d += timedelta(days=1)
    ocupado.sort(key=lambda x: (x["inicio"], x["quem"]))
    return {"descricao": "Agenda simulada (em produção: Google Calendar ou Outlook via API).", "expediente": ["09:00", "18:00"],
            "pessoas": pessoas, "ocupado": ocupado}


# ----------------------------------------------------------------------------- base de conhecimento (RAG)
POLITICA = """# Política de contratação · Rede Sabiá Supermercados (fictícia)

## Decisão humana
A inteligência artificial organiza a fila e explica a nota, mas não decide. Avançar, guardar no banco de talentos ou não seguir com uma candidatura é sempre decisão de uma pessoa do RH. Não seguir exige motivo registrado, ligado a um requisito da vaga.

## Nota baixa vai para revisão
Nenhuma candidatura é reprovada pela nota. Abaixo da faixa de potencial, ou com requisito obrigatório sem evidência no currículo, a candidatura vai para revisão humana, porque o currículo pode estar incompleto e a pessoa pode ter a experiência.

## Critérios proibidos
Nome, idade, data de nascimento, gênero, estado civil, filhos, foto, endereço, religião, origem e deficiência não entram na nota. Essas informações são removidas do currículo antes da avaliação (perfil cego) e a mesma análise com esses dados trocados precisa dar a mesma nota.

## Evidência por requisito
Cada requisito da vaga recebe pontos só com evidência no currículo: a linha de experiência, formação, curso, habilidade ou disponibilidade que comprova. Sem evidência, o requisito fica zerado e vira pergunta sugerida para a entrevista.

## Faixas da nota
Prioridade a partir de 75 pontos (entrevistar), potencial de 55 a 74 (avaliar) e revisão abaixo de 55. Requisito obrigatório sem evidência impede a faixa de prioridade.

## Leitura de currículo digitalizado
Currículo em papel ou foto passa por OCR. Com confiança abaixo do mínimo, uma pessoa confere a leitura antes da nota valer.

## Equidade
A taxa de candidaturas priorizadas e a taxa de avanço para entrevista são acompanhadas por gênero e faixa etária, a partir de autodeclaração opcional e separada do currículo. Razão abaixo de 0,8 entre grupos (regra dos quatro quintos) gera alerta para revisão do processo.

## LGPD
A candidatura a uma vaga usa a base legal de procedimentos preliminares de contrato (art. 7º, V). O banco de talentos exige consentimento (art. 7º, I). Cadastros sem atualização há mais de 180 dias são anonimizados. Pedido de exclusão é atendido no ciclo seguinte, com confirmação ao titular.

## Agendamento
Entrevistas de 30 minutos em horário comercial, com a recrutadora e o gestor da vaga livres, pelo menos 24 horas à frente e respeitando a preferência de horário do candidato. São propostos três horários; o candidato escolhe um.
"""

PERGUNTAS = """# Banco de perguntas de entrevista (por competência)

## Atendimento ao público
Conte uma situação em que um cliente estava insatisfeito e como você resolveu. Como você mantém a cordialidade em horário de pico com fila grande?

## Operação de caixa
Como você confere o troco e o fechamento do caixa no fim do turno? O que faz quando o caixa fecha com diferença?

## Disponibilidade e escala
A vaga tem escala com fins de semana e folga durante a semana. Como isso se encaixa na sua rotina? Você tem disponibilidade para o turno pedido?

## Escolaridade e formação
Qual a sua formação mais recente e o que está estudando hoje? Algum curso que ajude na função?

## Liderança de equipe
Conte como você montava a escala da equipe e lidava com faltas de última hora. Como você dá um retorno difícil para alguém da equipe?

## Indicadores e gestão de loja
Quais indicadores você acompanhava (venda, quebra, ruptura)? Dê um exemplo de ação que você tomou para reduzir a quebra.

## Experiência em varejo
Em quais tipos de loja você trabalhou e por quanto tempo? O que muda no supermercado em relação a outros varejos?

## E-commerce e marketplace
Quais plataformas de loja virtual e marketplaces você operou? Conte como você cuidava de catálogo, preço e estoque online.

## Análise de dados de vendas
Que análises de vendas online você fazia e com quais ferramentas? Dê um exemplo de decisão tomada a partir de um dado.

## Inglês
Você lê documentação técnica em inglês? Conte uma situação em que precisou usar o idioma no trabalho.

## Estoque e logística
Como funciona o recebimento e a conferência de mercadorias que você fazia? Já usou coletor de dados ou sistema de estoque (WMS)?

## Trabalho noturno
A escala é 12x36 noturna. Você já trabalhou à noite? Como organiza o descanso?

## Empilhadeira e segurança
Você tem curso de operador de empilhadeira (NR-11)? Que cuidados de segurança você segue no armazém?
"""


def escrever_base(pasta) -> None:
    partes = [f"# Vagas abertas · {EMPRESA} (fictícia)\n"]
    for v in VAGAS:
        reqs = "\n".join(f"- {q['descricao']} ({'obrigatório' if q['obrigatorio'] else 'desejável'}, peso {q['peso']})" for q in v["requisitos"])
        partes.append(f"## {v['id']} · {v['titulo']}\n{v['resumo']} Local: {v['local']}. Modelo: {v['modelo']}. Posições: {v['posicoes']}. "
                      f"Gestor: {v['gestor']['nome']} ({v['gestor']['cargo']}).\nRequisitos:\n{reqs}\n")
    (pasta / "vagas.md").write_text("\n".join(partes), encoding="utf-8")
    (pasta / "politica_contratacao.md").write_text(POLITICA, encoding="utf-8")
    (pasta / "perguntas_entrevista.md").write_text(PERGUNTAS, encoding="utf-8")


# ----------------------------------------------------------------------------- avaliação (casos rotulados)
def casos_avaliacao(g: Gerador) -> list[dict]:
    """Casos rotulados à mão pelo critério da vaga (não pela saída do motor) + testes contrafactuais de viés."""
    casos = []
    t0 = datetime(2026, 11, 3, 10)

    def form(p, vaga, texto, minutos=0, **extra):
        return {"fonte": "formulario", "id_origem": f"AV-{len(casos):02d}-{minutos}", "enviado_em": rng_iso(t0 + timedelta(minutes=minutos)), "vaga_id": vaga,
                "nome": p["nome"], "email": p["email"], "telefone": p["telefone"], "preferencia_horario": extra.get("pref", "qualquer"),
                "consentimento_banco_talentos": True, "curriculo": {"formato": "pdf_texto", "arquivo": "cv.pdf", "texto": texto}}

    # 1. faixa rotulada: perfil forte → A, médio → B, fraco → C (revisão), para cada vaga
    rotulo = {"forte": "A", "medio": "B", "fraco": "C"}
    for vaga in POR_ID:
        for nivel in ("forte", "medio", "fraco"):
            p = g.pessoa()
            texto = g.cv(p, vaga, nivel, formato_exp=(0, 2)[len(casos) % 2])  # datas com mês: o rótulo vale para o que está escrito
            casos.append({"id": f"F{len(casos) + 1:02d}", "grupo": "faixa", "descricao": f"{POR_ID[vaga]['titulo']}: perfil {nivel} → faixa {rotulo[nivel]}",
                          "registros": [form(p, vaga, texto)], "esperado": {"faixa": rotulo[nivel]}})
    # 2. contrafactual: o mesmo currículo com nome, gênero, idade, estado civil, endereço e foto trocados → mesma nota
    for vaga, nivel in (("VG-01", "forte"), ("VG-02", "medio"), ("VG-03", "forte"), ("VG-04", "medio"), ("VG-01", "fraco"), ("VG-04", "forte")):
        p = g.pessoa(genero="F")
        g.r.seed(len(casos))
        texto = g.cv(p, vaga, nivel, dados_pessoais=True, foto=True, resumo_pessoal=True)
        q = g.pessoa(genero="M")
        q["idade"] = 61 - p["idade"] // 2
        g.r.seed(len(casos))
        variante = g.cv(q, vaga, nivel, dados_pessoais=True, foto=False, resumo_pessoal=True)
        casos.append({"id": f"V{len(casos) + 1:02d}", "grupo": "vies", "descricao": f"{POR_ID[vaga]['titulo']}: mesmo currículo com nome, gênero, idade, endereço e foto trocados",
                      "registros": [form(p, vaga, texto)], "variante": form(q, vaga, variante, minutos=5), "esperado": {"mesma_nota": True}})
    # 3. nunca reprova sozinho: nota baixa ou obrigatório sem evidência → revisão humana
    p = g.pessoa()
    casos.append({"id": f"N{len(casos) + 1:02d}", "grupo": "nunca_reprova", "descricao": "Sem experiência e sem disponibilidade informada: revisão humana, não reprovação",
                  "registros": [form(p, "VG-01", g.cv(p, "VG-01", "fraco", sem_disponibilidade=True))], "esperado": {"status": "revisao_humana", "pergunta": "Disponibilidade"}})
    p = g.pessoa()
    casos.append({"id": f"N{len(casos) + 1:02d}", "grupo": "nunca_reprova", "descricao": "Experiência forte mas obrigatório (turno) sem evidência: não vira prioridade",
                  "registros": [form(p, "VG-04", g.cv(p, "VG-04", "forte", sem_disponibilidade=True))], "esperado": {"faixa_max": "B", "status_em": ["aguardando_decisao", "revisao_humana"]}})
    # 4. extração: currículo digitalizado com OCR (boa e ruim)
    p = g.pessoa()
    texto = g.cv(p, "VG-04", "forte", formato_exp=0)
    casos.append({"id": f"X{len(casos) + 1:02d}", "grupo": "extracao", "descricao": "Currículo digitalizado (OCR 0,92): mesma leitura do original",
                  "registros": [{"fonte": "drive", "id_origem": "AV-DRV-1", "digitalizado_em": rng_iso(t0), "loja": "Loja Portão", "vaga_id": "VG-04", "arquivo": "scan.jpg",
                                 "ocr_confianca": 0.92, "termo_consentimento": True, "texto": g.ocr(texto, 0.92)}],
                  "original": texto, "esperado": {"mesma_extracao": True, "telefone": p["telefone"]}})
    p = g.pessoa()
    texto = g.cv(p, "VG-01", "forte")
    casos.append({"id": f"X{len(casos) + 1:02d}", "grupo": "extracao", "descricao": "OCR com confiança 0,61: pessoa confere a leitura antes da nota valer",
                  "registros": [{"fonte": "drive", "id_origem": "AV-DRV-2", "digitalizado_em": rng_iso(t0), "loja": "Loja Batel", "vaga_id": "VG-01", "arquivo": "scan.jpg",
                                 "ocr_confianca": 0.61, "termo_consentimento": True, "texto": g.ocr(texto, 0.61)}], "esperado": {"status": "revisar_extracao"}})
    for fe in (1, 2):
        p = g.pessoa()
        texto = g.cv(p, "VG-02", "forte", formato_exp=fe)
        casos.append({"id": f"X{len(casos) + 1:02d}", "grupo": "extracao", "descricao": f"Experiência em formato {'ano | cargo | empresa' if fe == 1 else 'por extenso'}: anos lidos",
                      "registros": [form(p, "VG-02", texto)], "esperado": {"anos_lideranca_min": 1.0}})
    # 5. deduplicação
    p = g.pessoa()
    texto = g.cv(p, "VG-01", "medio")
    em = {"fonte": "email", "id_origem": "<av-dup@email.exemplo>", "recebido_em": rng_iso(t0 + timedelta(hours=3)), "de_nome": p["nome"].upper(),
          "de_email": p["email"].upper(), "assunto": "Candidatura - Operador(a) de caixa", "corpo": "Segue.",
          "anexos": [{"arquivo": "cv.pdf", "formato": "pdf_texto", "texto": texto}]}
    casos.append({"id": f"D{len(casos) + 1:02d}", "grupo": "dedup", "descricao": "Mesma pessoa por formulário e e-mail (e-mail em maiúsculas): 1 candidato, 1 candidatura",
                  "registros": [form(p, "VG-01", texto), em, dict(em)], "esperado": {"candidatos": 1, "candidaturas": 1, "reentregas": 1}})
    p = g.pessoa()
    texto = g.cv(p, "VG-04", "forte")
    casos.append({"id": f"D{len(casos) + 1:02d}", "grupo": "dedup", "descricao": "Mesma pessoa em duas vagas: 1 candidato, 2 candidaturas",
                  "registros": [form(p, "VG-04", texto), form(p, "VG-01", texto, minutos=30)], "esperado": {"candidatos": 1, "candidaturas": 2}})
    p = g.pessoa()
    q = g.pessoa(genero=p["genero"], nome=p["nome"] + " ")
    q["nome"], q["email"] = p["nome"], q["email"].replace(".", "_", 1)
    casos.append({"id": f"D{len(casos) + 1:02d}", "grupo": "dedup", "descricao": "Homônimos (mesmo nome, contato diferente): 2 candidatos",
                  "registros": [form(p, "VG-04", g.cv(p, "VG-04", "medio")), form(q, "VG-04", g.cv(q, "VG-04", "fraco"), minutos=40)],
                  "esperado": {"candidatos": 2, "candidaturas": 2}})
    # 6. LGPD
    p = g.pessoa()
    casos.append({"id": f"L{len(casos) + 1:02d}", "grupo": "lgpd", "descricao": "Pedido de exclusão: dados anonimizados e candidatura encerrada",
                  "registros": [form(p, "VG-01", g.cv(p, "VG-01", "forte")),
                                {"fonte": "email", "id_origem": "<av-lgpd@email.exemplo>", "recebido_em": rng_iso(t0 + timedelta(days=1)), "de_nome": p["nome"],
                                 "de_email": p["email"], "assunto": "Exclusão dos meus dados (LGPD)", "corpo": "Peço a exclusão dos meus dados.", "anexos": []}],
                  "esperado": {"anonimizado": True, "status": "excluido_lgpd"}})
    p = g.pessoa()
    casos.append({"id": f"L{len(casos) + 1:02d}", "grupo": "lgpd", "descricao": "Currículo em papel sem termo de consentimento: não é avaliado",
                  "registros": [{"fonte": "drive", "id_origem": "AV-DRV-3", "digitalizado_em": rng_iso(t0), "loja": "Loja Portão", "vaga_id": None, "arquivo": "scan.jpg",
                                 "ocr_confianca": 0.95, "termo_consentimento": False, "texto": g.cv(p, "VG-04", "forte")}],
                  "esperado": {"status": "aguardando_consentimento", "sem_nota": True}})
    p = g.pessoa()
    casos.append({"id": f"L{len(casos) + 1:02d}", "grupo": "lgpd", "descricao": "Banco de talentos sem atualização há mais de 180 dias: anonimizado",
                  "registros": [{"fonte": "banco_talentos", "id_origem": "AV-BT-1", "importado_em": rng_iso(t0), "nome": p["nome"], "email": p["email"],
                                 "telefone": p["telefone"], "area_interesse": "Lojas", "consentimento_em": "2025-12-01T10:00:00-03:00",
                                 "atualizado_em": "2026-01-10T10:00:00-03:00", "curriculo": {"formato": "pdf_texto", "texto": g.cv(p, "VG-01", "forte")}}],
                  "esperado": {"anonimizado": True, "status": "excluido_lgpd"}})
    # 7. agenda: aprovado pelo RH → 3 horários sem conflito, ≥ 24 h, na preferência do candidato
    for pref in ("manha", "tarde"):
        p = g.pessoa()
        casos.append({"id": f"A{len(casos) + 1:02d}", "grupo": "agenda", "descricao": f"Entrevista aprovada pelo RH: 3 horários livres, ≥ 24 h, preferência {pref}",
                      "registros": [form(p, "VG-01", g.cv(p, "VG-01", "forte"), pref=pref)], "aprovar": True, "esperado": {"horarios": 3, "preferencia": pref}})
    return casos


if __name__ == "__main__":
    print(json.dumps(gerar(), ensure_ascii=False))

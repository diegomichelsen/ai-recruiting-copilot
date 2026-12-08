"""
Vagas abertas da Rede Sabiá Supermercados (empresa fictícia) e os requisitos que a nota usa.

Cada requisito tem tipo, peso (soma 100 por vaga) e se é obrigatório. Tipos:
    experiencia     anos em cargos das áreas listadas (a fonte é a linha de experiência do currículo)
    escolaridade    nível mínimo (cursando o nível exigido vale meio requisito)
    disponibilidade turnos exigidos pela escala (fração coberta)
    habilidade      termos procurados no currículo (min_termos para valer o requisito inteiro)
    idioma          nível mínimo
O texto de cada vaga também vai para data/base_conhecimento/vagas.md (RAG com citação).
"""

from __future__ import annotations

EMPRESA = "Rede Sabiá Supermercados"
RECRUTADORA = "Bruna Alves"

VAGAS = [
    {"id": "VG-01", "titulo": "Operador(a) de caixa", "area": "Lojas", "local": "Loja Água Verde · Curitiba/PR", "posicoes": 4,
     "modelo": "Presencial, escala 6x1 com folga semanal", "gestor": {"nome": "Rafael Nogueira", "cargo": "Gerente da loja Água Verde"},
     "resumo": "Atender clientes no caixa, registrar compras, receber em dinheiro, cartão e PIX e fechar o caixa do turno.",
     "requisitos": [
         {"id": "atendimento", "tipo": "experiencia", "descricao": "Experiência com atendimento ao público (mínimo 6 meses)", "areas": ["atendimento", "caixa", "vendas"],
          "anos_min": 0.5, "obrigatorio": True, "peso": 25},
         {"id": "caixa", "tipo": "experiencia", "descricao": "Experiência como operador(a) de caixa ou PDV (1 ano)", "areas": ["caixa"], "anos_min": 1,
          "obrigatorio": False, "peso": 25},
         {"id": "escolaridade", "tipo": "escolaridade", "descricao": "Ensino médio completo", "nivel_min": "medio", "obrigatorio": True, "peso": 15},
         {"id": "escala", "tipo": "disponibilidade", "descricao": "Disponibilidade para escala 6x1 com fins de semana", "turnos": ["fim_de_semana"],
          "obrigatorio": True, "peso": 20},
         {"id": "operacao_caixa", "tipo": "habilidade", "descricao": "Conhecimento de troco, conferência, PIX/cartões e fechamento de caixa",
          "termos": ["troco", "fechamento de caixa", "conferencia", "pix", "cartao", "cartoes", "sangria"], "min_termos": 2, "obrigatorio": False, "peso": 15},
     ]},
    {"id": "VG-02", "titulo": "Líder de loja (supervisor de turno)", "area": "Lojas", "local": "Loja Batel · Curitiba/PR", "posicoes": 1,
     "modelo": "Presencial, turno da tarde e noite, fins de semana alternados", "gestor": {"nome": "Helena Prado", "cargo": "Gerente regional de lojas"},
     "resumo": "Coordenar a equipe do turno (caixas, reposição e atendimento), escalas, indicadores de venda e quebra, abertura e fechamento da loja.",
     "requisitos": [
         {"id": "varejo", "tipo": "experiencia", "descricao": "Experiência em varejo ou supermercado (3 anos)", "areas": ["caixa", "atendimento", "vendas", "estoque", "lideranca"],
          "anos_min": 3, "obrigatorio": True, "peso": 20},
         {"id": "lideranca", "tipo": "experiencia", "descricao": "Liderança de equipe (líder, encarregado, supervisor) por 1 ano", "areas": ["lideranca"],
          "anos_min": 1, "obrigatorio": True, "peso": 30},
         {"id": "escolaridade", "tipo": "escolaridade", "descricao": "Ensino médio completo", "nivel_min": "medio", "obrigatorio": True, "peso": 10},
         {"id": "turno", "tipo": "disponibilidade", "descricao": "Disponibilidade para tarde, noite e fins de semana", "turnos": ["tarde", "noite", "fim_de_semana"],
          "obrigatorio": True, "peso": 20},
         {"id": "gestao", "tipo": "habilidade", "descricao": "Gestão de escala, indicadores, quebra e inventário",
          "termos": ["escala", "indicadores", "quebra", "inventario", "metas", "abertura e fechamento"], "min_termos": 2, "obrigatorio": False, "peso": 20},
     ]},
    {"id": "VG-03", "titulo": "Analista de e-commerce pleno", "area": "Escritório central", "local": "Escritório central · Curitiba/PR (híbrido)", "posicoes": 1,
     "modelo": "Híbrido, 3 dias no escritório", "gestor": {"nome": "Otávio Lins", "cargo": "Coordenador de canais digitais"},
     "resumo": "Operar o site e os marketplaces do supermercado: catálogo, preços, campanhas e análise de vendas online.",
     "requisitos": [
         {"id": "ecommerce", "tipo": "experiencia", "descricao": "Experiência com e-commerce ou marketplace (2 anos)", "areas": ["ecommerce"], "anos_min": 2,
          "obrigatorio": True, "peso": 30},
         {"id": "escolaridade", "tipo": "escolaridade", "descricao": "Ensino superior completo ou cursando", "nivel_min": "superior_cursando", "obrigatorio": True,
          "peso": 15},
         {"id": "dados", "tipo": "habilidade", "descricao": "Análise de dados de vendas (Excel, Power BI, SQL ou Google Analytics)",
          "termos": ["excel", "power bi", "sql", "google analytics", "looker"], "min_termos": 2, "obrigatorio": False, "peso": 20},
         {"id": "plataformas", "tipo": "habilidade", "descricao": "Plataformas de loja virtual e marketplaces (VTEX, Shopify, Mercado Livre)",
          "termos": ["vtex", "shopify", "mercado livre", "magalu", "marketplace", "woocommerce"], "min_termos": 2, "obrigatorio": False, "peso": 20},
         {"id": "ingles", "tipo": "idioma", "descricao": "Inglês intermediário (leitura de documentação)", "idioma": "ingles", "nivel_min": "intermediario",
          "obrigatorio": False, "peso": 15},
     ]},
    {"id": "VG-04", "titulo": "Auxiliar de estoque (CD)", "area": "Logística", "local": "Centro de distribuição · São José dos Pinhais/PR", "posicoes": 3,
     "modelo": "Presencial, escala 12x36 noturna", "gestor": {"nome": "Marcos Teixeira", "cargo": "Supervisor do centro de distribuição"},
     "resumo": "Receber, conferir, armazenar e separar mercadorias para as lojas, com coletor de dados e inventários periódicos.",
     "requisitos": [
         {"id": "estoque", "tipo": "experiencia", "descricao": "Experiência em estoque, reposição, conferência ou logística (6 meses)", "areas": ["estoque"],
          "anos_min": 0.5, "obrigatorio": False, "peso": 35},
         {"id": "escolaridade", "tipo": "escolaridade", "descricao": "Ensino fundamental completo", "nivel_min": "fundamental", "obrigatorio": True, "peso": 10},
         {"id": "noturno", "tipo": "disponibilidade", "descricao": "Disponibilidade para escala 12x36 noturna", "turnos": ["noite"], "obrigatorio": True, "peso": 20},
         {"id": "rotina_cd", "tipo": "habilidade", "descricao": "Conferência, separação, inventário e uso de coletor de dados",
          "termos": ["conferencia", "separacao", "inventario", "coletor", "wms", "recebimento"], "min_termos": 2, "obrigatorio": False, "peso": 25},
         {"id": "nr11", "tipo": "habilidade", "descricao": "Curso de operador de empilhadeira (NR-11)", "termos": ["nr-11", "nr 11", "nr11", "empilhadeira"],
          "min_termos": 1, "obrigatorio": False, "peso": 10},
     ]},
]

POR_ID = {v["id"]: v for v in VAGAS}

# palavras do assunto/corpo do e-mail que indicam a vaga (o mais específico primeiro)
PISTAS_VAGA = [("VG-02", ["lider de loja", "supervisor", "lider"]), ("VG-03", ["e-commerce", "ecommerce", "analista"]),
               ("VG-04", ["estoque", "cd", "deposito", "logistica"]), ("VG-01", ["caixa", "operador", "operadora"])]

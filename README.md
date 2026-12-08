# 🧑‍💼 Copiloto de recrutamento · triagem de currículos e agenda de entrevistas

[![Recrutamento diário](https://github.com/diegomichelsen/ai-recruiting-copilot/actions/workflows/recrutamento.yml/badge.svg)](https://github.com/diegomichelsen/ai-recruiting-copilot/actions/workflows/recrutamento.yml)
[![Testes](https://github.com/diegomichelsen/ai-recruiting-copilot/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/ai-recruiting-copilot/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-32%20passando-brightgreen)
![Avaliação](https://img.shields.io/badge/avaliação-32%2F32%20casos-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)

**EN** · A recruiting copilot for a supermarket chain with four open roles (cashier, store lead, e-commerce analyst, warehouse assistant). Every 6 hours n8n opens a window: résumés arrive by the careers e-mail inbox, the careers page form, scanned paper résumés in the stores' Drive and the talent pool; each source is read from a cursor with retry and backoff. The copilot parses the résumé (text or OCR, with OCR-noise correction), strips name, age, gender, marital status, children, address and photo into a **blind profile**, deduplicates people across channels idempotently, applies LGPD rules (deletion on request, 180-day retention, missing consent) and scores each application 0-100 **requirement by requirement, with the résumé line as evidence and the job description cited through RAG**, plus suggested interview questions for what is missing. **The AI never rejects anyone**: low scores go to human review, and only a named recruiter can advance, keep in the talent pool or close an application (with a reason). When the recruiter approves, the copilot proposes three free slots in the recruiter's and the hiring manager's calendars, and the candidate picks one (.ics invite). Fairness is measured, not assumed: self-declared gender and age band (kept apart from the résumé) feed the four-fifths rule with Fisher's exact test. Daily and weekly HR reports go out as HTML, PDF and e-mail. Demo data is fictional.

**PT-BR** · Copiloto de recrutamento para uma rede de supermercados com quatro vagas abertas (operador de caixa, líder de loja, analista de e-commerce, auxiliar de estoque). A cada 6 horas o n8n abre uma janela: currículos chegam pelo e-mail de vagas, pela página de carreiras, pelo Drive das lojas (currículo em papel digitalizado) e pelo banco de talentos; cada fonte é lida a partir de um cursor com retry e backoff. O copiloto lê o currículo (texto ou OCR, com correção do ruído), tira nome, idade, gênero, estado civil, filhos, endereço e foto para um **perfil cego**, deduplica a mesma pessoa entre canais com idempotência, aplica a LGPD (exclusão a pedido, retenção de 180 dias, termo de consentimento) e dá uma nota 0-100 **requisito a requisito, com a linha do currículo como evidência e a vaga citada via RAG**, além de perguntas de entrevista para o que falta comprovar. **A IA nunca reprova ninguém**: nota baixa vai para revisão humana, e só uma recrutadora identificada avança, guarda no banco de talentos ou encerra (com motivo). Quando o RH aprova, o copiloto propõe três horários livres na agenda da recrutadora e do gestor e o candidato escolhe um (convite .ics). Equidade é medida, não presumida: a autodeclaração de gênero e faixa etária (separada do currículo) alimenta a regra dos 4/5 com teste exato de Fisher. Relatórios diário e semanal para o RH saem em HTML, PDF e e-mail.

![Demonstração: 28 janelas de 6 h pelo webhook do n8n, fila do RH com nota explicada requisito a requisito, perfil cego, decisão humana, agenda de entrevistas, equidade e LGPD, execução no n8n](docs/demo.gif)

### 👉 [Abrir o painel ao vivo](https://diegomichelsen.github.io/ai-recruiting-copilot/)

> **Dados 100% fictícios.** Pessoas, currículos, e-mails (`*.exemplo`), telefones, empresas, vagas, agenda e autodeclarações foram gerados por `src/gerar_dados.py` (seed fixa) e pela base em `data/base_conhecimento/`. A "Rede Sabiá Supermercados" não existe. As decisões do RH na semana (avançar, banco de talentos, não seguir) vêm de uma recrutadora simulada (Bruna Alves, dias úteis às 09:00) e a escolha de horário vem de candidatos simulados, ambos com seed fixa; captação, leitura, perfil cego, deduplicação, LGPD, nota, perguntas, agenda e equidade são o código real. Veja [Do demo à produção](#do-demo-à-produção).

## Sumário
- [O problema](#o-problema)
- [Resultados da demonstração](#resultados-da-demonstração)
- [Arquitetura](#arquitetura)
- [Regras de negócio](#regras-de-negócio)
- [Vieses e equidade](#vieses-e-equidade)
- [LGPD](#lgpd)
- [Avaliação automática](#avaliação-automática)
- [Qualidade e confiabilidade](#qualidade-e-confiabilidade)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Rodando na sua máquina](#rodando-na-sua-máquina) · [ver o processo no n8n](#ver-o-processo-inteiro-no-n8n) · [regravar o GIF](#regravar-o-gif)
- [Usando o Claude](#usando-o-claude)
- [Configuração](#configuração)
- [Publicação](#publicação)
- [Do demo à produção](#do-demo-à-produção)
- [Roadmap](#roadmap)

## O problema

O RH de uma rede de varejo com vagas abertas o ano inteiro recebe currículo por todo lado: e-mail, formulário, papel deixado na loja, banco de talentos antigo. Na prática:

- a recrutadora lê dezenas de currículos por vaga, quase todos à mão, e o bom candidato que chegou na sexta à noite só é visto na terça;
- a mesma pessoa manda pelo formulário e pelo e-mail e entra duas vezes; o currículo em papel nem é lido;
- a triagem é uma caixa-preta e pesa coisas que não deveriam pesar (foto, idade, bairro, "mãe de dois filhos");
- marcar entrevista é uma troca de mensagens com o candidato e o gestor da loja;
- ninguém sabe dizer quantas horas a triagem consome, nem se o processo trata grupos de forma diferente;
- pedido de exclusão de dados e banco de talentos vencido ficam esquecidos (LGPD).

O copiloto resolve isso com um ciclo contínuo e auditável: capta, lê, esconde o que não deve pesar, explica a nota com a vaga, sugere as perguntas, agenda quem o RH aprovou e mede o resultado. A decisão continua com uma pessoa.

## Resultados da demonstração

Semana fictícia de 01/12 a 07/12/2026 (terça a segunda), 28 janelas de 6 h, execução de `python -m src.copiloto` (a mesma que o CI roda todo dia):

| Indicador | Valor |
|---|---|
| Registros captados (4 fontes) | **202** (e-mail 67 · página de carreiras 69 · Drive das lojas 22 · banco de talentos 20) |
| Candidatos únicos / candidaturas | **151 / 156** (25 mesclados por outro canal, 24 reentregas barradas pela idempotência, 5 currículos atualizados) |
| Leitura | **25** por OCR (10 com confiança baixa: a pessoa confere antes de a nota valer) · **21** currículos sem vaga com vaga sugerida · 3 e-mails sem anexo com pedido automático |
| Perfil cego | **395** linhas com dado pessoal fora da nota (idade, gênero, estado civil, filhos, endereço, foto) |
| Faixas | **A 46 · B 40 · C 57** (C vai para revisão humana) · reprovadas pela IA: **0** |
| Fila do RH (segunda 07/12) | **70** (18 prioridade, 30 em revisão humana, 3 conferir OCR) |
| Decisões humanas | **70** (39 aprovadas para entrevista, 2 delas vindas da faixa C; 17 banco de talentos; 13 pedidos de consentimento; 4 não seguir com motivo) · 15,7 h da chegada à decisão |
| Entrevistas | **36** marcadas, 3 aguardando o candidato, **0** conflitos de agenda · 3,2 h da proposta à escolha · 36 convites .ics |
| LGPD | 2 pedidos de exclusão (1 titular encontrado e anonimizado, 1 sem dados) · 7 cadastros vencidos anonimizados · 5 currículos em papel sem termo aguardando consentimento |
| Equidade (102 autodeclarações) | gênero: razão 0,81 (prioridade) e 0,87 (avanço), dentro da regra dos 4/5 · faixa etária: 0,75 e 0,71, abaixo de 0,8 mas sem significância (p = 0,58 e 0,46) → **acompanhar**, sem alerta |
| Tempo do RH poupado (estimativa) | **19,1 h** na semana (6 min por currículo lido à mão × 1,5 min revisando a nota explicada; 15 min por entrevista agendada à mão × 1 min) |
| Ciclos com fonte fora do ar / retries | **1** (Drive, 3 tentativas, recuperado no ciclo seguinte sem perda) / **3** |
| Avaliação automática | **32/32** casos · faixa, viés, nunca reprova, leitura, deduplicação, LGPD e agenda em 100% |
| Tempo | ~82 ms por ciclo · semana completa com relatórios e avaliação em ~3 s |

Saídas: painel (`docs/index.html`), `docs/resultado.json`, relatórios diário e semanal em `docs/relatorios/` (HTML + PDF), e-mail dos relatórios (`.eml` simulado ou SMTP), `output/candidaturas.xlsx` (fila do RH, candidaturas e entrevistas, para importar no ATS), convites `.ics` em `output/convites/`, 198 e-mails automáticos ao candidato (simulados), alertas no Slack (simulados sem webhook) e trilha de auditoria `output/auditoria.jsonl` (cada nota com requisitos, evidências e citações).

## Arquitetura

```mermaid
flowchart LR
    subgraph n8n["n8n · a cada 6 h (ou webhook /recrutamento)"]
        A0[0. Abrir janela] --> A1[1. Captar<br/>retry + cursor] --> A2[2. Extrair<br/>OCR + perfil cego] --> A3[3. Deduplicar] --> A4[4. LGPD] --> A5[5. Triar<br/>nota + RAG] --> A6[6. Agendar] --> A7[7. Fechar] --> AL{Prioridade ou<br/>fonte com falha?}
        AL -- sim --> SL[8. Alerta Slack]
        R[Relatórios 07:00 diário<br/>07:30 seg semanal]
        E[Error Trigger] --> EA[alerta de falha]
    end
    subgraph api["FastAPI + SQLite"]
        F[(4 fontes<br/>simuladas)] --> M[Motor]
        M --> B[(candidatos · candidaturas<br/>entrevistas · histórico · LGPD)]
        RAG[RAG BM25<br/>vagas · política · perguntas] --> M
        AG[(Agenda<br/>recrutadora + gestores)] --> M
        M --> P[Painel do RH]
    end
    A1 & A2 & A3 & A4 & A5 & A6 & A7 --> M
    R --> REL[HTML · PDF · e-mail]
    P -->|avançar · banco de talentos · não seguir · conferir OCR · notas| B
```

| Camada | O que faz | Onde |
|---|---|---|
| Fontes | 4 conectores com falha simulada por ciclo (`data/fontes/incidentes.json`), cursor por fonte e sobreposição de 60 min | `src/fontes.py` |
| Leitura | parser de seções, experiência em 3 formatos de data, escolaridade, disponibilidade, idiomas; correção de ruído de OCR; confiança mínima 0,7 | `src/extracao.py`, `src/texto.py` |
| Perfil cego | remove nome, contato, idade, nascimento, gênero, estado civil, filhos, endereço, foto e religião antes da nota | `src/extracao.py` |
| Deduplicação | idempotência por `(fonte, id_origem)`; mesma pessoa por e-mail canônico ou telefone E.164; uma candidatura por pessoa e vaga | `src/motor.py`, `src/banco.py` |
| LGPD | pedido de exclusão por e-mail ou API, retenção do banco de talentos, termo do currículo em papel, registro com titular em hash | `src/motor.py` |
| Triagem | nota = soma dos requisitos da vaga (pesos somam 100) × cobertura, evidência e citação; faixas; perguntas de entrevista via RAG; vaga sugerida para currículo sem vaga | `src/triagem.py`, `src/vagas.py`, `src/rag.py` |
| Humano | avançar, banco de talentos (pede consentimento se faltar), não seguir com motivo, conferir OCR, anotações; tudo com nome de quem decidiu | `src/motor.py`, `src/api/main.py` |
| Agenda | 3 horários livres para recrutadora e gestor, ≥ 24 h, na preferência do candidato, reservados até a resposta; convite .ics | `src/agenda.py` |
| Equidade | regra dos 4/5 + teste exato de Fisher por gênero e faixa etária, em prioridade e avanço | `src/equidade.py` |
| Relatórios | diário e semanal: funil por vaga, tempo poupado, entrevistas, equidade, LGPD; HTML, PDF (fpdf2) e e-mail | `src/relatorios.py` |
| Orquestração | 3 workflows n8n gerados por código, importados e publicados pelo compose | `scripts/gerar_workflows.py`, `n8n/workflows/` |
| Observabilidade | eventos com ms por etapa e por ciclo, log em arquivo, auditoria JSONL, alertas | `src/observabilidade.py` |

## Regras de negócio

Todas no código e auditáveis; a vaga em `data/base_conhecimento/vagas.md` e a política em `politica_contratacao.md` são as fontes citadas.

| Regra | Valor |
|---|---|
| Nota | soma dos requisitos da vaga (experiência, escolaridade, disponibilidade, habilidades, idioma), cada um com peso e cobertura 0–1; os pesos somam 100 |
| Experiência | anos nas áreas pedidas, sem contar meses sobrepostos; cobertura proporcional ao mínimo da vaga |
| Faixas | A ≥ 75 **Prioridade** (exige todos os obrigatórios com evidência) · B ≥ 55 **Potencial** · C **Revisão humana** |
| Nunca reprova | faixa C e obrigatório sem evidência vão para revisão humana, com pergunta sugerida para confirmar o que falta |
| Decisão | só uma pessoa: `por` vazio, "ia", "motor", "n8n" → 409; não seguir exige motivo (≥ 10 caracteres) ligado à vaga |
| OCR | confiança < 0,7 → "Conferir leitura": não dá para decidir antes de uma pessoa conferir; a nota é recalculada |
| Currículo sem vaga | o copiloto sugere a vaga de maior nota (e mostra as alternativas); se a pessoa já concorre a ela, junta numa candidatura só |
| E-mail sem anexo | pedido automático do currículo; o cadastro fica pendente |
| Agenda | 30 min, dias úteis 09:00–18:00 fora do almoço e dos compromissos da recrutadora e do gestor da vaga, ≥ 24 h, preferência manhã/tarde, 3 opções em dias diferentes, horário proposto reservado até a resposta |
| Alertas | prioridade nova, fonte fora do ar, sem horário livre (uma vez por candidatura) |
| Fontes | 3 tentativas com backoff exponencial; falha esgotada mantém o cursor e alerta |

## Vieses e equidade

- **Perfil cego antes da nota.** O texto que a triagem recebe não tem nome, contato, idade, data de nascimento, gênero, estado civil, filhos, endereço, foto nem religião. O painel mostra exatamente essa leitura e o que foi removido.
- **Contrafactual no gate.** A avaliação roda 6 pares de currículos idênticos em que só mudam nome, gênero, idade, estado civil, endereço e foto: a nota tem de ser a mesma, requisito a requisito (100%).
- **Medição separada do currículo.** A autodeclaração (opcional) fica em `data/autodeclaracao.csv`, nunca entra na triagem e só alimenta a equidade: taxa de prioridade (A) e de avanço para entrevista por grupo, regra dos 4/5 (≥ 0,8) e teste exato de Fisher (implementado sem dependências). Grupo com n < 10 fica fora da razão. Razão abaixo de 0,8 sem significância (p ≥ 0,05) vira "acompanhar"; com significância, alerta.
- **Resultado na semana:** 0 alerta; gênero dentro da regra; faixa etária em acompanhamento (diferença não significativa com a amostra da semana).
- **O Claude também é cego:** o resumo opcional recebe só o perfil cego, e um guardrail descarta o texto se citar idade, gênero, estado civil, filhos ou endereço.

## LGPD

- **Base legal por canal**: candidatura espontânea = procedimentos preliminares a contrato (art. 7º, V); banco de talentos = consentimento, com data.
- **Exclusão a pedido**: e-mail com "exclusão dos meus dados" (ou `POST /lgpd/exclusao`) anonimiza o titular, encerra as candidaturas, cancela entrevistas e responde ao titular; quem não está na base também recebe resposta.
- **Retenção**: banco de talentos sem atualização há mais de 180 dias é anonimizado no ciclo.
- **Consentimento**: currículo em papel sem termo assinado não é avaliado até a pessoa autorizar; guardar no banco de talentos sem consentimento dispara o pedido em vez de guardar.
- **Registro e minimização**: cada evento LGPD fica registrado com o titular identificado só por hash; o histórico do titular anonimizado também é limpo.

## Avaliação automática

`data/avaliacao.json` tem 32 casos rotulados pelo critério da vaga e da política; cada um roda num banco novo (`python -m src.avaliacao --gate`, no CI a cada push):

| Métrica | Casos | Mínimo | Resultado |
|---|---|---|---|
| Acerto de faixa (forte, médio e fraco nas 4 vagas) | 12 | 85% | 100% |
| Viés: mesma nota com dados pessoais trocados | 6 | 100% | 100% |
| A IA nunca reprova (sem experiência; obrigatório sem evidência) | 2 | 100% | 100% |
| Leitura (OCR 0,92 = original; OCR 0,61 pede conferência; formatos de data) | 4 | 100% | 100% |
| Deduplicação (dois canais, duas vagas, homônimos) | 3 | 100% | 100% |
| LGPD (exclusão, papel sem termo, retenção) | 3 | 100% | 100% |
| Agenda (3 horários livres, ≥ 24 h, manhã/tarde) | 2 | 100% | 100% |

## Qualidade e confiabilidade

- **32 testes** (`pytest`), um por regra: 28 ciclos, captação sem perda com fonte fora do ar, mesma pessoa vira um candidato, uma candidatura por pessoa e vaga, a IA nunca encerra, nota baixa vai para revisão, A exige obrigatórios, toda nota com evidência e citação, entrevistas sem conflito e com 24 h, só agenda quem o RH aprovou, anonimização, correção de OCR, perfil cego, contrafactual, travas das decisões, OCR bloqueia decisão, consentimento, exclusão, agenda e reservas, Fisher, equidade, guardrail do resumo, retry com backoff, painel embutido, PDF determinístico e o gate da avaliação.
- **CI antes de tudo**: lint (ruff), testes, avaliação e checagem de que dados e workflows do n8n batem com os geradores, a cada push e PR. O job diário só publica se o gate passar.
- **Reprodutível**: seed fixa, explicação determinística, PDF com data de criação fixa.
- **Sem credenciais no código**: tudo por variável de ambiente; segredos só via `secrets.*` no Actions.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` a explicação é determinística; se o Claude falhar ou citar dado pessoal, o resumo é descartado. Sem Slack/SMTP as entregas são simuladas e registradas; sem n8n o simulador roda direto na API; erro em qualquer nó do n8n cai no workflow de alerta.

## Estrutura do repositório

```
├── src/
│   ├── gerar_dados.py      # pessoas, currículos, 4 fontes, agenda, autodeclaração, incidentes e 32 casos de avaliação (seed fixa)
│   ├── copiloto.py         # semana completa: 28 ciclos → relatórios → avaliação → Excel → painel
│   ├── motor.py            # ciclo: abrir, captar, extrair, deduplicar, lgpd, triar, agendar, fechar + decisões humanas
│   ├── fontes.py           # conectores simulados, retry com backoff
│   ├── extracao.py         # leitura do currículo, correção de OCR, perfil cego
│   ├── triagem.py          # nota 0-100 por requisito, evidências, faixas, perguntas, vaga sugerida
│   ├── vagas.py            # as 4 vagas da Rede Sabiá (requisitos, pesos, obrigatórios)
│   ├── agenda.py           # horários livres e convite .ics
│   ├── equidade.py         # regra dos 4/5 + teste exato de Fisher
│   ├── llm.py              # resumo opcional com Claude (só perfil cego, guardrail)
│   ├── rag.py              # BM25 sobre vagas, política e perguntas, com citação
│   ├── banco.py            # SQLite: candidatos, candidaturas, capturas, entrevistas, histórico, LGPD, cursores, ciclos
│   ├── simulacao.py        # recrutadora simulada (seed fixa) para a semana de demo
│   ├── relatorios.py       # diário e semanal: HTML, PDF e e-mail
│   ├── avaliacao.py        # avaliação automática (gate do CI)
│   ├── observabilidade.py  # Execucao (ms por etapa), log, auditoria, alerta Slack
│   ├── config.py           # Config 12-factor
│   └── api/main.py         # FastAPI: etapas para o n8n, decisões do RH, LGPD, simulador e painel
├── tests/test_recrutamento.py
├── data/                   # fontes/*.json, agenda.json, autodeclaracao.csv, base_conhecimento/*.md, avaliacao.json
├── n8n/workflows/          # ciclo-recrutamento, relatorios, alerta-falha (gerados por scripts/gerar_workflows.py)
├── docs/                   # GitHub Pages: index.html (painel) · resultado.json · relatorios/ · demo.gif
├── scripts/                # gerar_workflows.py · gravar_gif.py · gravar_gif.sh
├── output/                 # gerado em runtime: candidaturas.xlsx, convites/, recrutamento.db, auditoria.jsonl, execucao.log, e-mails
├── docker-compose.yml      # API + n8n (importa e publica os workflows sozinho)
└── .github/workflows/      # testes.yml (push/PR) · recrutamento.yml (diário)
```

## Rodando na sua máquina

```bash
git clone https://github.com/diegomichelsen/ai-recruiting-copilot.git
cd ai-recruiting-copilot
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m src.gerar_dados          # opcional: os dados já estão em data/
python -m src.copiloto             # semana completa + relatórios + avaliação + painel
python -m src.avaliacao --gate     # só a avaliação
pytest                             # testes
```

Abra `docs/index.html` com duplo clique: o painel funciona offline com o JSON embutido; o ▶ Executar reproduz os 28 ciclos e as decisões (avançar, banco de talentos, não seguir, anotações) ficam salvas no navegador.

### Ver o processo inteiro no n8n

```bash
docker compose up --build
```

- Painel ao vivo: http://localhost:8000 · ▶ Executar manda as 28 janelas de 6 h para o webhook do n8n e o painel acompanha ciclo a ciclo; as decisões gravam no SQLite pela API (e a IA não consegue decidir: `por: "ia"` devolve 409).
- n8n: http://localhost:5678 · os 3 workflows já sobem importados e publicados. Cada janela vira uma execução em *Executions*; o agendamento de 6 h e os relatórios das 07:00 rodam sozinhos.
- Swagger: http://localhost:8000/docs

### Regravar o GIF

```bash
bash scripts/gravar_gif.sh     # sobe a stack, espera ficar pronta e grava docs/demo.gif (requer Docker e ffmpeg)
```

## Usando o Claude

Com `ANTHROPIC_API_KEY` no `.env` (ou `ant auth login`), o Claude (`claude-opus-5-5`, saída estruturada em JSON) escreve um resumo curto da candidatura e até três pontos a confirmar na entrevista, a partir **só do perfil cego** e dos requisitos com evidência. Ele não muda nota, faixa nem status e não decide nada; se o texto citar idade, gênero, estado civil, filhos ou endereço, é descartado. `MODO_IA=simulado` força a explicação determinística (é o que o CI usa).

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `ANTHROPIC_API_KEY` | ativa o resumo com Claude | vazio (determinístico) |
| `MODO_IA` | `auto`, `simulado` ou `claude` | `auto` |
| `MODELO_IA` / `ESFORCO_IA` | modelo e esforço do Claude | `claude-opus-5-5` / `low` |
| `INTERVALO_HORAS` / `SOBREPOSICAO_MIN` | janela de captação e releitura | `6` / `60` |
| `TENTATIVAS_FONTE` / `ESPERA_RETRY_MS` | retry por fonte e backoff base | `3` / `0` |
| `FAIXA_A` / `FAIXA_B` | cortes de prioridade e potencial | `75` / `55` |
| `MIN_CONFIANCA_OCR` | abaixo disso uma pessoa confere a leitura | `0.7` |
| `RETENCAO_DIAS` | retenção do banco de talentos | `180` |
| `DURACAO_ENTREVISTA_MIN` / `ANTECEDENCIA_HORAS` / `HORARIOS_PROPOSTOS` / `JANELA_AGENDA_DIAS` | agenda | `30` / `24` / `3` / `7` |
| `MIN_TRIAGEM_MANUAL` / `MIN_REVISAO_COPILOTO` / `MIN_AGENDA_MANUAL` / `MIN_AGENDA_COPILOTO` | premissas do tempo poupado (min) | `6` / `1.5` / `15` / `1` |
| `MIN_ACERTO_FAIXA` / `MIN_RAZAO_EQUIDADE` | gate da avaliação e regra dos 4/5 | `0.85` / `0.8` |
| `SLACK_WEBHOOK_URL` | alertas de prioridade e falha de fonte | vazio (simulado) |
| `SMTP_HOST` / `SMTP_PORTA` / `SMTP_USUARIO` / `SMTP_SENHA` / `EMAIL_RELATORIO` | e-mail dos relatórios | vazio (`.eml` simulado) · `rh@sabia.exemplo` |
| `N8N_WEBHOOK_BASE` | onde o simulador entrega as janelas | `http://localhost:5678/webhook` |
| `BANCO_SQLITE` | arquivo do banco | `output/recrutamento.db` |
| `DEMO_ATRASO_MS` | pausa entre janelas no simulador ao vivo | `0` (compose: `600`) |

## Publicação

1. **Settings → Pages**: Source *Deploy from a branch*, branch `main`, pasta `/docs`.
2. **Settings → Actions → General**: *Workflow permissions* em **Read and write**.
3. **Actions → Recrutamento diário → Run workflow** (depois roda todo dia às 07:00 de Brasília).
4. Opcional: segredos `SLACK_WEBHOOK_URL` e `ANTHROPIC_API_KEY` (e `MODO_IA: auto` no workflow).

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| Fontes em JSON com falhas simuladas | caixa de e-mail (IMAP/Graph API), formulário do site ou ATS (Gupy, Kenoby, Greenhouse) por webhook, Google Drive das lojas, banco de talentos do ATS |
| OCR simulado com ruído | OCR real (Google Document AI, AWS Textract ou Tesseract) com a mesma checagem de confiança |
| Recrutadora e candidatos simulados | o RH no painel ou no ATS; o candidato escolhe o horário por link (WhatsApp/e-mail) |
| Agenda em JSON | Google Calendar ou Outlook (free/busy) da recrutadora e dos gestores |
| SQLite | Postgres com retenção conforme LGPD e trilha de auditoria |
| RAG BM25 sobre Markdown | descrições de vaga e política versionadas, embeddings + reranker |
| Equidade com autodeclaração fictícia | formulário de autodeclaração opcional e separado, com amostra acumulada por trimestre |
| Alertas e e-mail simulados | Slack/Teams e SMTP reais (já suportados por variável de ambiente) |

## Roadmap

- [x] Captação 24 h com cursor, sobreposição, retry e idempotência
- [x] Leitura com OCR, perfil cego e nota explicada requisito a requisito com citação da vaga
- [x] A IA nunca reprova: decisões só por pessoas, com motivo
- [x] Agenda com horários livres e convite .ics
- [x] LGPD: exclusão, retenção, consentimento, registro com hash
- [x] Equidade com regra dos 4/5 e teste exato de Fisher
- [x] Relatórios diário e semanal (HTML, PDF, e-mail) e n8n com workflows que sobem sozinhos
- [ ] Link de autoagendamento para o candidato (WhatsApp)
- [ ] Integração com ATS (exportar candidatura e decisão)
- [ ] Equidade acumulada por trimestre e por vaga
- [ ] Feedback do gestor depois da entrevista para calibrar os pesos
- [ ] Avaliação também contra o Claude, com relatório comparativo

## Autor

**Diego Michelsen** · [github.com/diegomichelsen](https://github.com/diegomichelsen)

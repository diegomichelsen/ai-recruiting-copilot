"""
Motor do ciclo de triagem (o mesmo código roda direto em Python ou chamado etapa a etapa pelo n8n).

Um ciclo cobre uma janela de INTERVALO_HORAS (6 h → 4 ciclos por dia, 28 na semana da demo):

    abrir → captar → extrair → deduplicar → lgpd → triar → agendar → fechar

- captar: cada conector lê a janela desde o cursor da fonte (com sobreposição), com retry e backoff;
  falha esgotada gera alerta e o cursor fica parado, então o próximo ciclo recupera sem perda.
- extrair: OCR (imagem), seções do currículo e perfil cego (dados pessoais fora da nota).
- deduplicar: idempotência por (fonte, id de origem) + mesma pessoa por e-mail ou telefone; uma pessoa
  em duas vagas vira um candidato com duas candidaturas; currículo reenviado substitui o anterior.
- lgpd: pedido de exclusão (anonimiza e encerra), retenção do banco de talentos e termo de consentimento.
- triar: nota 0-100 com evidência por requisito (RAG da vaga e da política), faixa e perguntas sugeridas.
  Faixa C vai para revisão humana: a IA nunca reprova.
- agendar: para quem o RH aprovou, propõe horários livres (recrutadora + gestor); a resposta do
  candidato vira entrevista marcada com convite .ics.
- fechar: resumo do ciclo, alerta de prioridades novas e de fonte com falha (Slack ou simulado).

Ações humanas (avançar, banco de talentos, não seguir, conferir leitura, anotar) passam por aqui com
travas: "não seguir" exige motivo e uma pessoa; nada muda de etapa sem decisão do RH.
"""

from __future__ import annotations

import hashlib
import random
import re
from datetime import datetime, timedelta, timezone

from src import agenda as ag
from src.banco import Banco
from src.extracao import extrair
from src.fontes import FONTES, Conector, Dados, buscar_com_retry
from src.observabilidade import Execucao, LogEstruturado, enviar_alerta
from src.texto import chave_nome, corrigir_ocr, email_canonico, normalizar, primeiro_nome, telefone_e164
from src.triagem import avaliar as avaliar_vaga
from src.triagem import melhor_vaga
from src.vagas import EMPRESA, PISTAS_VAGA, POR_ID, RECRUTADORA

BRT = timezone(timedelta(hours=-3))
INICIO = datetime(2026, 12, 1, tzinfo=BRT)
DIAS = 7
ETAPAS = ["captar", "extrair", "deduplicar", "lgpd", "triar", "agendar", "fechar"]
FILA = ("aguardando_decisao", "revisao_humana", "revisar_extracao")
HUMANO = {"entrevista_aprovada", "horarios_propostos", "entrevista_agendada", "banco_talentos", "consentimento_solicitado", "nao_seguir"}
ROTULO_STATUS = {"recebida": "Recebida", "aguardando_consentimento": "Aguardando consentimento", "revisar_extracao": "Conferir leitura (OCR)",
                 "aguardando_decisao": "Aguardando decisão do RH", "revisao_humana": "Revisão humana", "entrevista_aprovada": "Entrevista aprovada",
                 "horarios_propostos": "Horários propostos", "entrevista_agendada": "Entrevista agendada", "banco_talentos": "Banco de talentos",
                 "consentimento_solicitado": "Consentimento solicitado", "nao_seguir": "Não seguir (decisão humana)", "excluido_lgpd": "Excluído (LGPD)"}
RE_PEDIDO = re.compile(r"exclu|remov\w* (os )?meus dados|apag\w* (os )?meus dados|lgpd")
NAO_PESSOA = {"", "motor", "ia", "copiloto", "sistema", "n8n"}


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def rotulo_janela(ini: datetime, fim: datetime) -> str:
    return f"{ini:%d/%m} · {ini:%H}h–{fim.hour or 24:02d}h"


def hash_titular(*contatos: str) -> str:
    base = "|".join(sorted(c for c in contatos if c))
    return "tit-" + hashlib.sha256(base.encode()).hexdigest()[:12]


def vaga_do_texto(texto: str) -> str | None:
    n = " " + " ".join(re.findall(r"[a-z0-9-]+", normalizar(texto))) + " "
    for vaga, pistas in PISTAS_VAGA:
        if any(f" {p} " in n for p in pistas):
            return vaga
    return None


def resposta_simulada(e: dict) -> tuple[int | None, float]:
    """Candidato simulado: 85% escolhem um horário entre 1 h e 6 h depois do convite (sorteio fixo pelo id)."""
    r = random.Random(int(hashlib.sha1(e["id"].encode()).hexdigest()[:8], 16))
    escolhe = r.random() < 0.85
    return (r.randrange(len(e["opcoes"])) if escolhe else None), r.uniform(1, 6)


class ErroFluxo(Exception):
    """Ação fora do fluxo permitido (ex.: não seguir sem motivo, avançar sem conferir a leitura)."""


class Motor:
    def __init__(self, cfg, dados: Dados, banco: Banco, base, ex: Execucao | None = None, auditoria: LogEstruturado | None = None,
                 inicio: datetime = INICIO, dias: int = DIAS, respostas=resposta_simulada, gravar_convites: bool = False, resumidor=None):
        self.cfg, self.dados, self.banco, self.base = cfg, dados, banco, base
        self.ex = ex or Execucao()
        self.auditoria = auditoria or LogEstruturado(None)
        self.respostas = respostas
        self.gravar_convites = gravar_convites
        self.resumidor = resumidor
        self.inicio = inicio
        passo = timedelta(hours=cfg.intervalo_horas)
        n = int(timedelta(days=dias) / passo)
        self.janelas = {i + 1: (inicio + passo * i, inicio + passo * (i + 1)) for i in range(n)}
        self.lotes: dict[int, dict] = {}
        self.alertas: list[dict] = []
        self.mensagens: list[dict] = []  # e-mails automáticos ao candidato (simulados)
        self.reiniciar_conectores()

    def reiniciar_conectores(self) -> None:
        self.conectores = {n: Conector(n, self.dados.registros.get(n, []), self.dados.incidentes) for n in FONTES}

    def reiniciar(self) -> None:
        self.banco.reiniciar()
        self.lotes, self.alertas, self.mensagens = {}, [], []
        self.reiniciar_conectores()

    # ------------------------------------------------------------------ utilidades
    def _ev(self, msg: str, nivel: str = "INFO", **extra) -> None:
        self.ex.evento(msg, nivel, **extra)

    def proximo_pendente(self) -> int | None:
        feitos = {c["n"] for c in self.banco.ciclos()}
        return next((n for n in self.janelas if n not in feitos), None)

    def lote(self, n: int) -> dict:
        if n not in self.lotes:
            raise ErroFluxo(f"Ciclo {n} não foi aberto")
        return self.lotes[n]

    def _mensagem(self, tipo: str, para: str | None, quando: str, ciclo: int | None, assunto: str) -> None:
        self.mensagens.append({"tipo": tipo, "para": para, "quando": quando, "ciclo": ciclo, "assunto": assunto, "modo": "smtp" if self.cfg.smtp_host else "simulado"})

    # ------------------------------------------------------------------ 0. abrir
    def abrir(self, n: int | None = None) -> dict:
        n = n or self.proximo_pendente()
        if n is None or n not in self.janelas:
            return {"ciclo": None, "mensagem": "Nenhuma janela pendente"}
        ini, fim = self.janelas[n]
        self.ex.ciclo = n
        self.lotes[n] = {"brutos": [], "extraidos": {}, "pedidos": [], "tocados": [], "candidatos_tocados": [], "fontes": {}, "falhas": [], "prioridades": [],
                         "resumo": {"captados": 0, "reentregas": 0, "novos": 0, "mesclados": 0, "candidaturas_novas": 0, "curriculos_atualizados": 0,
                                    "sem_curriculo": 0, "ocr": 0, "ocr_baixo": 0, "dados_removidos": 0, "exclusoes": 0, "retencao": 0, "sem_consentimento": 0,
                                    "triadas": 0, "vaga_sugerida": 0, "propostas": 0, "agendadas": 0, "confirmacoes": 0}}
        self._ev(f"Ciclo {n}/{len(self.janelas)} aberto · janela {rotulo_janela(ini, fim)}")
        return {"ciclo": n, "inicio": iso(ini), "fim": iso(fim), "rotulo": rotulo_janela(ini, fim), "total": len(self.janelas)}

    # ------------------------------------------------------------------ 1. captar
    def captar(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        with self.ex.etapa("captar"):
            for nome, conector in self.conectores.items():
                cursor = self.banco.cursor(nome)
                desde = datetime.fromisoformat(cursor) - timedelta(minutes=self.cfg.sobreposicao_min) if cursor else self.inicio - timedelta(seconds=1)
                regs, tentativas, erro = buscar_com_retry(conector, desde, fim, n, self.cfg.tentativas_fonte, self.cfg.espera_retry_ms, self._ev)
                if regs is None:
                    lote["fontes"][nome] = {"ok": False, "tentativas": tentativas, "erro": erro, "registros": 0}
                    lote["falhas"].append({"fonte": nome, "nome": FONTES[nome]["nome"], "erro": erro, "tentativas": tentativas})
                    parado = f"{datetime.fromisoformat(cursor):%d/%m %Hh}" if cursor else "o início"
                    self._ev(f"{FONTES[nome]['nome']}: {tentativas} tentativas sem sucesso · cursor mantido em {parado} para recuperar no próximo ciclo", "ERROR")
                    continue
                self.banco.avancar_cursor(nome, iso(fim))
                lote["fontes"][nome] = {"ok": True, "tentativas": tentativas, "registros": len(regs)}
                if tentativas > 1:
                    self._ev(f"{FONTES[nome]['nome']}: recuperada na tentativa {tentativas} (retry com backoff)", "WARNING")
                lote["brutos"].extend(regs)
            lote["resumo"]["captados"] = len(lote["brutos"])
            partes = [f"{FONTES[k]['nome']} {v['registros']}" for k, v in lote["fontes"].items() if v["ok"] and v["registros"]]
            self._ev(f"Captação: {len(lote['brutos'])} registros" + (f" ({', '.join(partes)})" if partes else ""))
        return {"ciclo": n, "captados": len(lote["brutos"]), "fontes": lote["fontes"], "falhas": lote["falhas"]}

    # ------------------------------------------------------------------ 2. extrair
    @staticmethod
    def curriculo_do(r: dict) -> dict | None:
        if r["fonte"] == "email":
            a = (r.get("anexos") or [None])[0]
            return {"texto": a["texto"], "formato": a["formato"], "arquivo": a["arquivo"], "ocr": a.get("ocr_confianca")} if a else None
        if r["fonte"] == "drive":
            return {"texto": r["texto"], "formato": "papel digitalizado", "arquivo": r["arquivo"], "ocr": r["ocr_confianca"]}
        cv = r.get("curriculo")
        return {"texto": cv["texto"], "formato": cv["formato"], "arquivo": cv.get("arquivo", "curriculo.pdf"), "ocr": None} if cv else None

    def extrair(self, n: int) -> dict:
        lote = self.lote(n)
        res = lote["resumo"]
        with self.ex.etapa("extrair"):
            for r in lote["brutos"]:
                cv = self.curriculo_do(r)
                if not cv:
                    continue
                nome = r.get("nome") or r.get("de_nome") or ""
                p = extrair(cv["texto"], cv["formato"], cv["ocr"], nome)
                lote["extraidos"][(r["fonte"], r["id_origem"])] = {**cv, "perfil": p}
                res["ocr"] += p["ocr"]
                res["ocr_baixo"] += p["ocr"] and (p["confianca_ocr"] or 0) < self.cfg.min_ocr
                res["dados_removidos"] += sum(v for k, v in p["removidos"].items() if k not in ("nome", "contato"))
            if lote["extraidos"]:
                self._ev(f"Extração: {len(lote['extraidos'])} currículos lidos ({res['ocr']} por OCR" + (f", {res['ocr_baixo']} com leitura a conferir" if res["ocr_baixo"] else "")
                         + f") · perfil cego: {res['dados_removidos']} dado(s) pessoal(is) fora da nota (idade, gênero, estado civil, endereço, foto)")
        return {"ciclo": n, "curriculos": len(lote["extraidos"]), "ocr": res["ocr"], "ocr_baixo": res["ocr_baixo"], "dados_removidos": res["dados_removidos"]}

    # ------------------------------------------------------------------ 3. deduplicar
    def _cdt_id(self, cand_id: str, vaga: str | None) -> str:
        return "CA-" + hashlib.sha1(f"{cand_id}|{vaga or 'sugerir'}".encode()).hexdigest()[:8].upper()

    def deduplicar(self, n: int) -> dict:
        lote = self.lote(n)
        res = lote["resumo"]
        tocados, cand_tocados = dict.fromkeys(lote["tocados"]), dict.fromkeys(lote["candidatos_tocados"])
        with self.ex.etapa("deduplicar"):
            for r in sorted(lote["brutos"], key=lambda r: r[FONTES[r["fonte"]]["campo_data"]]):
                if not self.banco.registrar_captura(r["fonte"], r["id_origem"], n):
                    res["reentregas"] += 1  # mesma (fonte, id de origem): já processado
                    continue
                fonte, em = r["fonte"], r[FONTES[r["fonte"]]["campo_data"]]
                if fonte == "email" and RE_PEDIDO.search(normalizar(r.get("assunto", "") + " " + r.get("corpo", ""))) and not r.get("anexos"):
                    lote["pedidos"].append({"email": email_canonico(r["de_email"]), "nome": r.get("de_nome"), "em": em, "id_origem": r["id_origem"]})
                    continue
                ext = lote["extraidos"].get((fonte, r["id_origem"]))
                contato = (ext or {}).get("perfil", {}).get("contato", {})
                email = email_canonico(r.get("email") or r.get("de_email") or contato.get("email"))
                fone = telefone_e164(r.get("telefone") or contato.get("telefone"))
                cid = self.banco.achar_candidato(email, fone)
                nome = (r.get("nome") or r.get("de_nome") or "").strip()
                nome = nome.title() if nome.isupper() else nome
                if cid:
                    cand = self.banco.candidato(cid)
                    res["mesclados"] += 1
                    self.banco.historico_add(cid, em, n, None, "mesclado", "motor", f"mesma pessoa veio por {FONTES[fonte]['nome']}")
                else:
                    if not nome and ext:
                        nome = corrigir_ocr((ext["texto"].splitlines() or [""])[0].strip()).title()
                    cid = "CD-" + hashlib.sha1((email or fone or nome).encode()).hexdigest()[:8].upper()
                    cand = {"id": cid, "nome": nome, "primeiro_nome": primeiro_nome(nome), "chave_nome": chave_nome(nome), "email": email or None, "emails": [],
                            "telefone": fone or None, "fontes": [], "fontes_nomes": [], "criado_em": em, "criado_ciclo": n, "dia": em[:10], "curriculo": None,
                            "perfil": None, "consentimento_banco": None, "preferencia_horario": None, "pendente": None, "anonimizado": False}
                    res["novos"] += 1
                    self.banco.historico_add(cid, em, n, None, "novo", "motor", f"recebido por {FONTES[fonte]['nome']}")
                if len(nome.split()) > len(cand["nome"].split()):
                    cand["nome"] = nome
                if email and email not in cand["emails"]:
                    cand["emails"].append(email)
                cand["email"] = cand["email"] or email or None
                cand["telefone"] = cand["telefone"] or fone or None
                cand["fontes"].append({"fonte": fonte, "id_origem": r["id_origem"], "em": em})
                cand["fontes_nomes"] = sorted({f["fonte"] for f in cand["fontes"]})
                if r.get("preferencia_horario"):
                    cand["preferencia_horario"] = r["preferencia_horario"]
                if r.get("consentimento_banco_talentos"):
                    cand["consentimento_banco"] = {"em": em, "fonte": fonte}
                if fonte == "banco_talentos":
                    cand["consentimento_banco"] = {"em": r["consentimento_em"], "fonte": fonte, "atualizado_em": r["atualizado_em"]}
                if fonte == "drive":
                    cand["termo_drive"] = bool(r.get("termo_consentimento"))
                novo_cv = False
                if ext:
                    if not cand["curriculo"] or em >= cand["curriculo"]["recebido_em"]:
                        if cand["curriculo"] and cand["curriculo"]["texto"] != ext["texto"]:
                            res["curriculos_atualizados"] += 1
                            self.banco.historico_add(cid, em, n, None, "curriculo_atualizado", "motor", "currículo reenviado: a versão nova substitui a anterior")
                        novo_cv = not cand["curriculo"] or cand["curriculo"]["texto"] != ext["texto"]
                        cand["curriculo"] = {"texto": ext["texto"], "formato": ext["formato"], "arquivo": ext["arquivo"], "recebido_em": em, "fonte": fonte}
                        cand["perfil"] = ext["perfil"]
                    cand["pendente"] = None
                elif not cand["curriculo"]:
                    cand["pendente"] = "curriculo"
                    res["sem_curriculo"] += 1
                    self._mensagem("pedido_curriculo", cand["email"], em, n, "Recebemos seu contato: envie o currículo para concluir a candidatura")
                self.banco.salvar_candidato(cand)
                self.banco.vincular_captura(fonte, r["id_origem"], cid)
                cand_tocados[cid] = None
                # candidatura: vaga do formulário, do papel ou do assunto do e-mail; sem vaga = o copiloto sugere
                vaga = r.get("vaga_id") if fonte in ("formulario", "drive") else vaga_do_texto(r.get("assunto", "")) if fonte == "email" else None
                existentes = self.banco.candidaturas_de(cid)
                if not cand["curriculo"]:
                    continue
                alvo = next((c for c in existentes if c["vaga_id"] == vaga), None) if vaga else None
                if vaga is None and existentes:
                    for c in existentes:
                        if novo_cv:
                            tocados[c["id"]] = None
                    continue
                if alvo:
                    if novo_cv:
                        tocados[alvo["id"]] = None
                    continue
                cdt = {"id": self._cdt_id(cid, vaga), "candidato_id": cid, "vaga_id": vaga, "origem": fonte, "status": "recebida", "nota": None, "faixa": None,
                       "criado_em": em, "criado_ciclo": n, "dia": em[:10], "vaga_sugerida": vaga is None, "extracao_conferida": False, "historico_nota": [],
                       "anotacoes": [], "base_legal": FONTES[fonte]["base_legal"]}
                self.banco.salvar(cdt)
                self.banco.historico_add(cdt["id"], em, n, None, "recebida", "motor", f"candidatura {'a ' + POR_ID[vaga]['titulo'] if vaga else 'sem vaga indicada'} "
                                         f"({FONTES[fonte]['nome']})")
                res["candidaturas_novas"] += 1
                tocados[cdt["id"]] = None
                if fonte != "banco_talentos":
                    self._mensagem("confirmacao", cand["email"], em, n, "Recebemos sua candidatura")
            lote["tocados"], lote["candidatos_tocados"] = list(tocados), list(cand_tocados)
            self._ev(f"Deduplicação: {res['novos']} candidatos novos, {res['mesclados']} mesclados (mesma pessoa por outro canal), {res['reentregas']} reentregas ignoradas"
                     + (f", {res['curriculos_atualizados']} currículo(s) atualizado(s)" if res["curriculos_atualizados"] else "")
                     + (f" · {res['sem_curriculo']} e-mail(s) sem currículo: pedido enviado" if res["sem_curriculo"] else ""))
        return {"ciclo": n, **{k: res[k] for k in ("novos", "mesclados", "reentregas", "candidaturas_novas", "curriculos_atualizados", "sem_curriculo")},
                "pedidos_lgpd": len(lote["pedidos"])}

    # ------------------------------------------------------------------ 4. lgpd
    def anonimizar(self, cid: str, tipo: str, quando: str, ciclo: int | None, detalhe: str) -> dict:
        cand = self.banco.candidato(cid)
        titular = hash_titular(*(cand.get("emails") or []), cand.get("telefone") or "")
        encerradas = 0
        for c in self.banco.candidaturas_de(cid):
            antes = c["status"]
            e = self.banco.entrevista_de(c["id"])
            if e and e["status"] in ("proposta", "agendada"):
                e.update(status="cancelada", cancelada_em=quando, opcoes=[], candidato="Titular anonimizado")
                self.banco.salvar_entrevista(e)
            c.update(status="excluido_lgpd", componentes=[], perguntas=[], motivo="Dados excluídos a pedido do titular (LGPD)." if tipo == "exclusao"
                     else "Cadastro anonimizado pela política de retenção (LGPD).", anotacoes=[], resumo_ia=None)
            self.banco.salvar(c)
            self.banco.historico_add(c["id"], quando, ciclo, antes, "excluido_lgpd", "motor", detalhe)
            self.banco.anonimizar_historico(c["id"])
            encerradas += 1
        cand.update(nome="Titular anonimizado", primeiro_nome="", chave_nome=None, email=None, emails=[], telefone=None, curriculo=None, perfil=None,
                    consentimento_banco=None, preferencia_horario=None, anonimizado=True, titular=titular, anonimizado_em=quando, anonimizado_por=tipo,
                    fontes=[{"fonte": f["fonte"], "em": f["em"]} for f in cand["fontes"]])
        self.banco.salvar_candidato(cand)
        self.banco.lgpd_add(quando, ciclo, tipo, titular, f"{detalhe} · {encerradas} candidatura(s) encerrada(s)")
        return {"titular": titular, "candidaturas": encerradas}

    def lgpd(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        res = lote["resumo"]
        with self.ex.etapa("lgpd"):
            for p in lote["pedidos"]:
                cid = self.banco.achar_candidato(p["email"])
                quando = iso(min(fim, datetime.fromisoformat(p["em"]) + timedelta(minutes=5)))
                if cid and not (self.banco.candidato(cid) or {}).get("anonimizado"):
                    r = self.anonimizar(cid, "exclusao", quando, n, "pedido do titular por e-mail")
                    self._ev(f"LGPD: pedido de exclusão atendido · {r['candidaturas']} candidatura(s) encerrada(s), entrevistas canceladas, dados anonimizados "
                             f"({r['titular']})", "WARNING")
                else:
                    self.banco.lgpd_add(quando, n, "exclusao_sem_dados", hash_titular(p["email"]), "pedido do titular por e-mail · nenhum dado encontrado")
                    self._ev("LGPD: pedido de exclusão de quem não está na base · resposta enviada ao titular", "WARNING")
                self._mensagem("lgpd", p["email"], quando, n, "Confirmação do pedido de exclusão de dados")
                res["exclusoes"] += 1
            limite = fim - timedelta(days=self.cfg.retencao_dias)
            for cid in lote["candidatos_tocados"]:
                cand = self.banco.candidato(cid)
                if cand.get("anonimizado"):
                    continue
                cb = cand.get("consentimento_banco") or {}
                so_banco = cand["fontes_nomes"] == ["banco_talentos"]
                if so_banco and cb.get("atualizado_em") and datetime.fromisoformat(cb["atualizado_em"]) < limite:
                    self.anonimizar(cid, "retencao", iso(fim - timedelta(minutes=1)), n,
                                    f"banco de talentos sem atualização desde {cb['atualizado_em'][:10]} (retenção de {self.cfg.retencao_dias} dias)")
                    res["retencao"] += 1
                    continue
                if cand.get("termo_drive") is False and cand["fontes_nomes"] == ["drive"]:
                    for c in self.banco.candidaturas_de(cid):
                        if c["status"] == "recebida":
                            c["status"] = "aguardando_consentimento"
                            self.banco.salvar(c)
                            self.banco.historico_add(c["id"], c["criado_em"], n, "recebida", "aguardando_consentimento", "motor",
                                                     "currículo em papel sem termo assinado: não avaliado até a pessoa autorizar")
                            self.banco.lgpd_add(c["criado_em"], n, "consentimento_solicitado", hash_titular(cand.get("telefone") or cand["id"]),
                                                "termo de consentimento ausente · pedido enviado por SMS/e-mail")
                            res["sem_consentimento"] += 1
            if res["exclusoes"] or res["retencao"] or res["sem_consentimento"]:
                self._ev(f"LGPD: {res['exclusoes']} pedido(s) de exclusão, {res['retencao']} cadastro(s) vencido(s) anonimizado(s), "
                         f"{res['sem_consentimento']} currículo(s) aguardando consentimento", "WARNING" if res["exclusoes"] else "INFO")
        return {"ciclo": n, "exclusoes": res["exclusoes"], "retencao": res["retencao"], "sem_consentimento": res["sem_consentimento"]}

    # ------------------------------------------------------------------ 5. triar
    def _triar(self, c: dict, cand: dict, n: int | None, quando: str) -> None:
        perfil = cand["perfil"]
        if c["vaga_id"] is None:
            a, alternativas = melhor_vaga(perfil, self.base, self.cfg)
            existente = next((x for x in self.banco.candidaturas_de(cand["id"]) if x["vaga_id"] == a["vaga_id"]), None)
            if existente:  # já concorre à vaga sugerida: fica uma candidatura só
                self.banco.remover_candidatura(c["id"])
                self.banco.historico_add(existente["id"], quando, n, existente["status"], existente["status"], "motor", "currículo sem vaga juntado a esta candidatura")
                return
            c["vaga_id"], c["alternativas"] = a["vaga_id"], alternativas
            if n in self.lotes:
                self.lotes[n]["resumo"]["vaga_sugerida"] += 1
        else:
            a = avaliar_vaga(perfil, c["vaga_id"], self.base, self.cfg)
        antes, nota_antes = c["status"], c.get("nota")
        c.update(vaga_titulo=POR_ID[c["vaga_id"]]["titulo"], nota=a["nota"], faixa=a["faixa"], rotulo_faixa=a["rotulo_faixa"], componentes=a["componentes"],
                 motivo=a["motivo"], perguntas=a["perguntas"], politica=a["politica"], obrigatorios_sem_evidencia=a["obrigatorios_sem_evidencia"],
                 removidos=perfil["removidos"], confianca=perfil["confianca"], ocr=perfil["ocr"])
        if nota_antes != a["nota"]:
            c["historico_nota"].append({"ciclo": n, "em": quando, "nota": a["nota"], "faixa": a["faixa"]})
        if self.resumidor and a["faixa"] in ("A", "B"):
            try:
                c["resumo_ia"] = self.resumidor.resumir(perfil, c)
            except Exception as erro:  # noqa: BLE001
                c["resumo_ia"] = None
                self._ev(f"Resumo com Claude indisponível ({erro}): segue a explicação determinística", "WARNING")
        if antes in HUMANO:
            novo = antes  # o RH já decidiu: só atualiza a nota (currículo reenviado)
        elif perfil["ocr"] and (perfil["confianca_ocr"] or 0) < self.cfg.min_ocr and not c["extracao_conferida"]:
            novo = "revisar_extracao"
        elif not perfil["estrutura_ok"] and not c["extracao_conferida"]:
            novo = "revisar_extracao"
        elif c["origem"] == "banco_talentos" and a["faixa"] == "C":
            novo = "banco_talentos"  # continua no banco; não entra na fila
        else:
            novo = "aguardando_decisao" if a["faixa"] in ("A", "B") else "revisao_humana"
        if novo != antes:
            motivo = {"revisar_extracao": f"leitura a conferir (OCR {perfil['confianca_ocr']})" if perfil["ocr"] else "currículo fora do padrão: leitura a conferir"}
            self.banco.historico_add(c["id"], quando, n, antes, novo, "motor", motivo.get(novo, f"nota {a['nota']} · {a['rotulo_faixa']}" +
                                                                                  (" · vaga sugerida pelo copiloto" if c.get("vaga_sugerida") else "")))
        c["status"] = novo
        self.banco.salvar(c)
        self.auditoria({"ciclo": n, "candidatura": c["id"], "vaga": c["vaga_id"], "nota": a["nota"], "faixa": a["faixa"], "status": novo,
                        "componentes": [(x["requisito"], x["pontos"]) for x in a["componentes"]], "campos_fora_da_nota": sorted(perfil["removidos"])})

    def triar(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        res = lote["resumo"]
        por_faixa = {"A": 0, "B": 0, "C": 0}
        with self.ex.etapa("triar"):
            for cdt_id in lote["tocados"]:
                c = self.banco.candidatura(cdt_id)
                if not c or c["status"] in ("aguardando_consentimento", "excluido_lgpd"):
                    continue
                cand = self.banco.candidato(c["candidato_id"])
                if not cand or cand.get("anonimizado") or not cand.get("perfil"):
                    continue
                faixa_antes = c.get("faixa")
                quando = iso(min(fim - timedelta(minutes=1), max(datetime.fromisoformat(c["criado_em"]), fim - timedelta(hours=self.cfg.intervalo_horas))))
                self._triar(c, cand, n, quando)
                c = self.banco.candidatura(cdt_id)
                if not c:
                    continue
                res["triadas"] += 1
                por_faixa[c["faixa"]] += 1
                if c["faixa"] == "A" and faixa_antes != "A" and c["status"] == "aguardando_decisao":
                    lote["prioridades"].append(c["id"])
            if res["triadas"]:
                self._ev(f"Triagem: A {por_faixa['A']} · B {por_faixa['B']} · C {por_faixa['C']} (nota 0-100 com evidência por requisito e citação da vaga)"
                         + (f" · {res['vaga_sugerida']} vaga(s) sugerida(s) para currículo sem vaga" if res["vaga_sugerida"] else "")
                         + (" · C vai para revisão humana, ninguém é reprovado pela IA" if por_faixa["C"] else ""))
        return {"ciclo": n, "triadas": res["triadas"], "por_faixa": por_faixa, "prioridades": len(lote["prioridades"])}

    # ------------------------------------------------------------------ 6. agendar
    def _reservados(self, exceto: str | None = None) -> list[dict]:
        out = []
        for e in self.banco.entrevistas():
            if e["id"] == exceto:
                continue
            if e["status"] == "agendada":
                out.append({"inicio": e["inicio"], "fim": e["fim"], "vaga_id": e["vaga_id"]})
            elif e["status"] == "proposta":
                out += [{**o, "vaga_id": e["vaga_id"]} for o in e["opcoes"]]
        return out

    def confirmar_horario(self, eid: str, opcao: int, quando: str, ciclo: int | None = None, por: str = "candidato") -> dict:
        e = next((x for x in self.banco.entrevistas() if x["id"] == eid), None)
        if not e:
            raise KeyError(eid)
        if e["status"] != "proposta":
            raise ErroFluxo("Esta entrevista não está aguardando resposta")
        if not 0 <= opcao < len(e["opcoes"]):
            raise ErroFluxo("Opção de horário inválida")
        escolhido = e["opcoes"][opcao]
        e.update(status="agendada", inicio=escolhido["inicio"], fim=escolhido["fim"], agendada_em=quando, escolha=opcao)
        self.banco.salvar_entrevista(e)
        c = self.banco.candidatura(e["candidatura_id"])
        antes = c["status"]
        c["status"] = "entrevista_agendada"
        self.banco.salvar(c)
        ini = datetime.fromisoformat(escolhido["inicio"])
        self.banco.historico_add(c["id"], quando, ciclo, antes, "entrevista_agendada", por, f"escolheu {ini:%d/%m %H:%M} · convite .ics enviado")
        if self.gravar_convites:
            pasta = self.cfg.pasta_saida / "convites"
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / f"{e['id']}.ics").write_text(ag.ics(e, EMPRESA, POR_ID[e["vaga_id"]]["local"]), encoding="utf-8")
        return e

    def agendar(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        res = lote["resumo"]
        with self.ex.etapa("agendar"):
            # 1. respostas dos candidatos aos horários propostos em ciclos anteriores
            for e in self.banco.entrevistas("proposta"):
                if e["proposta_ciclo"] >= n or not self.respostas:
                    continue
                opcao, horas = self.respostas(e)
                if opcao is None:
                    continue
                quando = datetime.fromisoformat(e["proposta_em"]) + timedelta(hours=horas)
                if quando > fim:
                    continue
                e = self.confirmar_horario(e["id"], opcao, iso(quando), n)
                res["confirmacoes"] += 1
                self._ev(f"Agenda: {e['candidato']} escolheu {datetime.fromisoformat(e['inicio']):%d/%m %H:%M} ({e['vaga_titulo']}) · convite enviado")
            # 2. horários para quem o RH aprovou
            agora = fim
            for c in self.banco.candidaturas(status="entrevista_aprovada"):
                cand = self.banco.candidato(c["candidato_id"])
                opcoes = ag.propor(agora, c["vaga_id"], cand.get("preferencia_horario"), self.dados.agenda, self._reservados(), self.cfg)
                if not opcoes:
                    if any(a["tipo"] == "sem_horario" and a.get("candidatura_id") == c["id"] for a in self.alertas):
                        continue  # já avisado: tenta de novo a cada ciclo sem repetir o alerta
                    self.alertas.append({"ciclo": n, "tipo": "sem_horario", "candidatura_id": c["id"], "modo": "pendente",
                                         "mensagem": f"Sem horário livre para {cand['nome']} ({c['vaga_titulo']}) nos próximos dias"})
                    continue
                gestor = POR_ID[c["vaga_id"]]["gestor"]
                e = {"id": "EN-" + hashlib.sha1(c["id"].encode()).hexdigest()[:6].upper(), "candidatura_id": c["id"], "vaga_id": c["vaga_id"],
                     "vaga_titulo": c["vaga_titulo"], "candidato": cand["nome"], "status": "proposta", "opcoes": opcoes, "proposta_em": iso(agora),
                     "proposta_ciclo": n, "preferencia": cand.get("preferencia_horario") or "qualquer", "inicio": None, "fim": None,
                     "entrevistadores": f"{RECRUTADORA} (RH) e {gestor['nome']} ({gestor['cargo']})", "local": POR_ID[c["vaga_id"]]["local"]}
                self.banco.salvar_entrevista(e)
                c["status"] = "horarios_propostos"
                self.banco.salvar(c)
                self.banco.historico_add(c["id"], iso(agora), n, "entrevista_aprovada", "horarios_propostos", "motor",
                                         f"{len(opcoes)} horários livres propostos ao candidato ({', '.join(datetime.fromisoformat(o['inicio']).strftime('%d/%m %H:%M') for o in opcoes)})")
                self._mensagem("horarios", cand.get("email"), iso(agora), n, f"Entrevista para {c['vaga_titulo']}: escolha um horário")
                res["propostas"] += 1
            res["agendadas"] = res["confirmacoes"]
            if res["propostas"] or res["confirmacoes"]:
                self._ev(f"Agenda: {res['propostas']} convite(s) com {self.cfg.horarios_propostos} horários livres (recrutadora + gestor, ≥ {self.cfg.antecedencia_horas} h, "
                         f"preferência do candidato) · {res['confirmacoes']} entrevista(s) marcada(s)")
        return {"ciclo": n, "propostas": res["propostas"], "confirmacoes": res["confirmacoes"]}

    # ------------------------------------------------------------------ 7. fechar
    def fechar(self, n: int, enviar_alertas: bool = True) -> dict:
        """Fecha o ciclo. Pelo n8n (enviar_alertas=False) o envio dos alertas é um nó separado do workflow."""
        lote, (ini, fim) = self.lote(n), self.janelas[n]
        with self.ex.etapa("fechar"):
            alertas = [a for a in self.alertas if a["ciclo"] == n and a["modo"] == "pendente"]
            novos = []
            prio = [self.banco.candidatura(i) for i in dict.fromkeys(lote["prioridades"])]
            prio = [p for p in prio if p and p["status"] == "aguardando_decisao"]
            if prio:
                nomes = {p["candidato_id"]: self.banco.candidato(p["candidato_id"])["nome"] for p in prio}
                texto = f"{len(prio)} candidatura(s) prioridade para o RH decidir: " + ", ".join(
                    f"{nomes[p['candidato_id']]} · {p['vaga_titulo']} ({p['nota']})" for p in prio[:4])
                novos.append({"ciclo": n, "tipo": "prioridade", "mensagem": texto, "modo": "pendente"})
            for f in lote["falhas"]:
                novos.append({"ciclo": n, "tipo": "falha_fonte", "mensagem": f"Fonte {f['nome']} falhou {f['tentativas']}x ({f['erro']}); cursor mantido, recupera no próximo ciclo",
                              "modo": "pendente"})
            self.alertas.extend(novos)
            alertas += novos
            if enviar_alertas:
                for a in alertas:
                    self.enviar_alerta(a)
            resumo = {**lote["resumo"], "rotulo": rotulo_janela(ini, fim), "fontes": lote["fontes"], "falhas": lote["falhas"],
                      "prioridades": [p["id"] for p in prio], "alertas": alertas, "ms": round(sum(e["ms"] for e in self.ex.etapas if e["ciclo"] == n), 1)}
            self.banco.salvar_ciclo(n, iso(ini), iso(fim), resumo)
            self._ev(f"Ciclo {n} fechado · {resumo['candidaturas_novas']} candidaturas novas, {len(resumo['prioridades'])} prioridade(s), {resumo['ms']} ms")
        self.lotes.pop(n, None)
        return {"ciclo": n, "novas": resumo["candidaturas_novas"], "prioridades": len(resumo["prioridades"]), "alertas": alertas, "falhas": len(lote["falhas"]),
                "tem_alerta": bool(alertas)}

    def enviar_alerta(self, a: dict, via: str = "") -> dict:
        a["modo"] = enviar_alerta(a["mensagem"], self.cfg.slack_webhook_url)
        self._ev(f"Alerta{via} ({a['modo']}): {a['mensagem']}", "WARNING" if a["tipo"] in ("falha_fonte", "sem_horario") else "INFO")
        return a

    def rodar_ciclo(self, n: int | None = None) -> dict:
        aberto = self.abrir(n)
        if aberto["ciclo"] is None:
            return aberto
        n = aberto["ciclo"]
        for etapa in ETAPAS:
            getattr(self, etapa)(n)
        return self.banco.ciclos()[-1]

    # ------------------------------------------------------------------ ações humanas (com travas)
    def _cdt(self, cid: str) -> dict:
        c = self.banco.candidatura(cid)
        if not c:
            raise KeyError(cid)
        return c

    def _pessoa(self, por: str) -> str:
        if (por or "").strip().lower() in NAO_PESSOA:
            raise ErroFluxo("Decisão de candidatura é de uma pessoa do RH: informe quem decidiu")
        return por.strip()

    def _mudar(self, c: dict, status: str, por: str, quando: str, detalhe: str, decisao: str | None = None) -> dict:
        self.banco.historico_add(c["id"], quando, None, c["status"], status, por, detalhe)
        c["status"] = status
        if decisao:
            c["decisao"] = {"acao": decisao, "por": por, "em": quando, "detalhe": detalhe}
        self.banco.salvar(c)
        return c

    def avancar(self, cid: str, por: str, quando: str) -> dict:
        c = self._cdt(cid)
        por = self._pessoa(por)
        if c["status"] == "revisar_extracao":
            raise ErroFluxo("Confira a leitura do currículo (OCR) antes de decidir")
        if c["status"] not in ("aguardando_decisao", "revisao_humana", "banco_talentos"):
            raise ErroFluxo(f"Só dá para avançar candidatura na fila do RH (status atual: {ROTULO_STATUS.get(c['status'], c['status'])})")
        return self._mudar(c, "entrevista_aprovada", por, quando, "aprovada para entrevista pelo RH", "avancar")

    def guardar_banco(self, cid: str, por: str, quando: str) -> dict:
        c = self._cdt(cid)
        por = self._pessoa(por)
        if c["status"] not in FILA:
            raise ErroFluxo("Só candidaturas na fila do RH vão para o banco de talentos")
        cand = self.banco.candidato(c["candidato_id"])
        if cand.get("consentimento_banco"):
            return self._mudar(c, "banco_talentos", por, quando, "guardada no banco de talentos (consentimento registrado)", "banco_talentos")
        self.banco.lgpd_add(quando, None, "consentimento_solicitado", hash_titular(*(cand.get("emails") or []), cand.get("telefone") or ""),
                            "banco de talentos exige consentimento · pedido enviado ao candidato")
        self._mensagem("consentimento", cand.get("email"), quando, None, "Podemos guardar seu currículo para outras vagas?")
        return self._mudar(c, "consentimento_solicitado", por, quando, "banco de talentos sem consentimento: pedido enviado ao candidato", "banco_talentos")

    def nao_seguir(self, cid: str, por: str, quando: str, motivo: str) -> dict:
        c = self._cdt(cid)
        por = self._pessoa(por)
        if len((motivo or "").strip()) < 10:
            raise ErroFluxo("Não seguir exige motivo registrado (ligado a um requisito da vaga)")
        if c["status"] not in FILA or c["status"] == "revisar_extracao":
            raise ErroFluxo("Só candidaturas na fila do RH, com leitura conferida, podem ser encerradas")
        c = self._mudar(c, "nao_seguir", por, quando, motivo.strip()[:300], "nao_seguir")
        cand = self.banco.candidato(c["candidato_id"])
        self._mensagem("retorno", cand.get("email"), quando, None, "Retorno sobre a sua candidatura")
        return c

    def conferir_extracao(self, cid: str, por: str, quando: str) -> dict:
        c = self._cdt(cid)
        por = self._pessoa(por)
        if c["status"] != "revisar_extracao":
            raise ErroFluxo("Esta candidatura não está aguardando conferência de leitura")
        c["extracao_conferida"] = True
        self.banco.historico_add(c["id"], quando, None, "revisar_extracao", "revisar_extracao", por, "leitura do currículo conferida pelo RH")
        self.banco.salvar(c)
        self._triar(c, self.banco.candidato(c["candidato_id"]), None, quando)
        return self.banco.candidatura(cid)

    def anotar(self, cid: str, texto: str, por: str, quando: str) -> dict:
        c = self._cdt(cid)
        c["anotacoes"].append({"texto": texto.strip()[:1000], "por": por, "em": quando})
        self.banco.salvar(c)
        return c

    def excluir_titular(self, email: str, quando: str) -> dict:
        """Pedido de exclusão recebido por outro canal (API): mesma rotina do e-mail."""
        cid = self.banco.achar_candidato(email_canonico(email))
        if not cid:
            self.banco.lgpd_add(quando, None, "exclusao_sem_dados", hash_titular(email_canonico(email)), "pedido pela API · nenhum dado encontrado")
            return {"encontrado": False}
        return {"encontrado": True, **self.anonimizar(cid, "exclusao", quando, None, "pedido do titular pela API")}

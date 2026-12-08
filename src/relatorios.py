"""
Relatórios automáticos para o RH: diário (dia de referência) e semanal (7 dias), em HTML, PDF e e-mail.

- HTML autocontido (abre no navegador e no Pages: docs/relatorios/diario.html e semanal.html).
- PDF gerado em Python (fpdf2, fonte padrão, data de criação fixa: o arquivo não muda entre execuções iguais).
- E-mail HTML para EMAIL_RELATORIO: com SMTP_HOST configurado é enviado; sem ele o e-mail é
  gravado em output/email_<tipo>.eml e a entrega fica registrada como "simulado".
- Funil calculado a partir do histórico (cada etapa que a candidatura já atingiu), não do status atual.
- Tempo economizado é estimativa com premissas explícitas (Config: MIN_TRIAGEM_MANUAL etc.).
"""

from __future__ import annotations

import html
import logging
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

log = logging.getLogger("recrutamento")

ETAPAS_FUNIL = [("candidaturas", "Candidaturas"), ("triadas", "Triadas com nota"), ("ab", "Prioridade ou potencial"), ("decididas", "Decididas pelo RH"),
                ("avancadas", "Aprovadas p/ entrevista"), ("agendadas", "Entrevistas marcadas")]
DECIDIDO = {"entrevista_aprovada", "banco_talentos", "consentimento_solicitado", "nao_seguir"}
DIA_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def funil(cdts: list[dict], historico: list[dict]) -> list[dict]:
    atingiu: dict[str, set] = {}
    for h in historico:
        atingiu.setdefault(h["alvo"], set()).add(h["para"])
    ids = [c["id"] for c in cdts]
    v = {"candidaturas": len(cdts), "triadas": sum(1 for c in cdts if c.get("historico_nota")),
         "ab": sum(1 for c in cdts if c.get("faixa") in ("A", "B")), "decididas": sum(1 for i in ids if atingiu.get(i, set()) & DECIDIDO),
         "avancadas": sum(1 for i in ids if "entrevista_aprovada" in atingiu.get(i, set())), "agendadas": sum(1 for i in ids if "entrevista_agendada" in atingiu.get(i, set()))}
    return [{"etapa": k, "rotulo": r, "n": v[k]} for k, r in ETAPAS_FUNIL]


def _periodo(q: str | None, ini: date, fim: date) -> bool:
    return bool(q) and ini.isoformat() <= q[:10] <= fim.isoformat()


def montar(tipo: str, p: dict) -> dict:
    hoje = date.fromisoformat(p["meta"]["hoje"])
    ini = hoje if tipo == "diario" else hoje - timedelta(days=6)
    cdts = [c for c in p["candidaturas"] if _periodo(c["criado_em"], ini, hoje)]
    hist = [{**h, "alvo": c["id"]} for c in p["candidaturas"] for h in c["historico"] if _periodo(h["quando"], ini, hoje)]
    acoes = [h for h in hist if h["por"] not in ("motor", "candidato")]
    k = p["kpis"]
    por_vaga = []
    for v in p["vagas"]:
        cv = [c for c in cdts if c.get("vaga_id") == v["id"]]
        f = {x["etapa"]: x["n"] for x in funil(cv, [{**h, "alvo": c["id"]} for c in cv for h in c["historico"]])}
        por_vaga.append({"vaga": v["titulo"], "posicoes": v["posicoes"], **f, "fila": sum(1 for c in p["candidaturas"] if c.get("vaga_id") == v["id"] and c["id"] in p["fila_hoje"])})
    por_dia = []
    for i in range((hoje - ini).days + 1):
        d = ini + timedelta(days=i)
        ds = [c for c in cdts if c["criado_em"][:10] == d.isoformat()]
        por_dia.append({"rotulo": f"{DIA_SEMANA[d.weekday()]} {d:%d/%m}", "novas": len(ds), "a": sum(c.get("faixa") == "A" for c in ds),
                        "decisoes": sum(1 for h in acoes if h["quando"][:10] == d.isoformat() and h["para"] in DECIDIDO),
                        "agendadas": sum(1 for h in hist if h["quando"][:10] == d.isoformat() and h["para"] == "entrevista_agendada")})
    agenda = sorted([e for e in p["entrevistas"] if e["status"] == "agendada" and e["inicio"][:10] >= hoje.isoformat()], key=lambda e: e["inicio"])
    top = sorted([c for c in cdts if c.get("faixa") in ("A", "B") and c["status"] != "excluido_lgpd"], key=lambda c: (-c["nota"], c["id"]))[:10]
    triadas = sum(1 for c in cdts if c.get("historico_nota") and c["status"] != "excluido_lgpd")
    agendadas = sum(1 for h in hist if h["para"] == "entrevista_agendada")
    prem = k["premissas"]
    economia = round((triadas * (prem["min_triagem_manual"] - prem["min_revisao_copiloto"]) + agendadas * (prem["min_agenda_manual"] - prem["min_agenda_copiloto"])) / 60, 1)
    lg = [x for x in p["lgpd"] if _periodo(x["quando"], ini, hoje)]
    eq = p["equidade"]
    return {
        "tipo": tipo, "titulo": "Relatório diário de recrutamento" if tipo == "diario" else "Relatório semanal de recrutamento",
        "periodo": f"{ini:%d/%m/%Y}" if tipo == "diario" else f"{ini:%d/%m/%Y} a {hoje:%d/%m/%Y}",
        "kpis": {"candidaturas": len(cdts), "triadas": triadas, "a": sum(c.get("faixa") == "A" for c in cdts), "fila": len(p["fila_hoje"]),
                 "decisoes": sum(1 for h in acoes if h["para"] in DECIDIDO), "agendadas": agendadas, "horas_economizadas": economia,
                 "horas_ate_decisao": k["horas_ate_decisao"], "lgpd": len([x for x in lg if x["tipo"] != "consentimento_solicitado"]),
                 "reprovadas_pela_ia": k["reprovadas_pela_ia"]},
        "por_vaga": por_vaga, "por_dia": por_dia,
        "agenda": [{"quando": e["inicio"], "candidato": e["candidato"], "vaga": e["vaga_titulo"], "entrevistadores": e["entrevistadores"]} for e in agenda[:15]],
        "top": [{"id": c["id"], "nome": c["nome"], "vaga": c["vaga_titulo"], "nota": c["nota"], "faixa": c["faixa"], "motivo": c["motivo"], "status": c["status"]} for c in top],
        "equidade": [{"dimensao": d["rotulo"], "indicador": "prioridade" if x == "prioridade" else "avanço", "razao": d[x]["razao"], "p": d[x]["p_valor"],
                      "status": d[x]["status"]} for d in eq["dimensoes"].values() for x in ("prioridade", "avanco")],
        "lgpd": [{"quando": x["quando"], "tipo": x["tipo"], "detalhe": x["detalhe"]} for x in lg],
        "premissas": prem,
    }


# ----------------------------------------------------------------------------- HTML
CSS = """body{margin:0;background:#F5F4FA;font-family:'Segoe UI',system-ui,-apple-system,sans-serif;color:#1C1530;font-size:14px}
.w{max-width:900px;margin:0 auto;padding:28px 20px}.hd{background:#2A1F4E;color:#fff;border-radius:16px;padding:22px 24px}
.hd small{color:#C9B8FF;letter-spacing:.12em;text-transform:uppercase;font-weight:700;font-size:11px}.hd h1{margin:4px 0 2px;font-size:24px}
.hd p{margin:0;color:#CFC6E8}.g{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:14px 0}
.k{background:#fff;border:1px solid #E2DEEE;border-radius:12px;padding:12px}.k b{display:block;font-size:24px;color:#5B3FD1}.k span{font-size:11px;color:#6B6485;text-transform:uppercase;letter-spacing:.06em;font-weight:700}
.c{background:#fff;border:1px solid #E2DEEE;border-radius:14px;padding:16px;margin-top:12px}.c h2{margin:0 0 10px;font-size:13px;letter-spacing:.1em;text-transform:uppercase;color:#6B6485}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:#6B6485;font-size:11px;text-transform:uppercase;padding:6px;border-bottom:1px solid #E2DEEE}
td{padding:7px 6px;border-bottom:1px solid #F0EEF6;vertical-align:top}.p{display:inline-block;padding:1px 8px;border-radius:99px;font-weight:700;font-size:11px;color:#fff}
.A{background:#0F8A6A}.B{background:#2F6FE4}.C{background:#B7791F}.ok{color:#0F8A6A;font-weight:700}.acompanhar{color:#B26B00;font-weight:700}.alerta{color:#C2323B;font-weight:700}
.n{color:#6B6485;font-size:12px;margin-top:16px}"""


def _e(v) -> str:
    return html.escape(str(v if v is not None else "—"))


def _n(v) -> str:
    return str(v).replace(".", ",") if v is not None else "—"


def html_relatorio(r: dict, empresa: str) -> str:
    k = r["kpis"]
    kpis = [("Candidaturas", k["candidaturas"]), ("Triadas com nota", k["triadas"]), ("Prioridade (A)", k["a"]), ("Fila do RH agora", k["fila"]),
            ("Decisões do RH", k["decisoes"]), ("Entrevistas marcadas", k["agendadas"]), ("Horas economizadas*", _n(k["horas_economizadas"])),
            ("Reprovadas pela IA", k["reprovadas_pela_ia"])]
    partes = [f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
              f"<title>{_e(r['titulo'])} · {_e(r['periodo'])}</title><style>{CSS}</style></head><body><div class='w'>",
              f"<div class='hd'><small>{_e(empresa)} · copiloto de recrutamento · dados fictícios</small><h1>{_e(r['titulo'])}</h1><p>{_e(r['periodo'])} · "
              f"mediana de {_n(k['horas_ate_decisao'])} h da candidatura até a decisão do RH · {k['lgpd']} ação(ões) LGPD</p></div>",
              "<div class='g'>" + "".join(f"<div class='k'><span>{_e(a)}</span><b>{_e(b)}</b></div>" for a, b in kpis) + "</div>",
              "<div class='c'><h2>Funil por vaga</h2><table><tr><th>Vaga</th><th>Posições</th><th>Candidaturas</th><th>A/B</th><th>Decididas</th><th>Entrevista</th>"
              "<th>Marcadas</th><th>Na fila</th></tr>" + "".join(
                  f"<tr><td><b>{_e(v['vaga'])}</b></td><td>{v['posicoes']}</td><td>{v['candidaturas']}</td><td>{v['ab']}</td><td>{v['decididas']}</td><td>{v['avancadas']}</td>"
                  f"<td>{v['agendadas']}</td><td>{v['fila']}</td></tr>" for v in r["por_vaga"]) + "</table></div>"]
    if r["tipo"] == "semanal":
        partes.append("<div class='c'><h2>Por dia</h2><table><tr><th>Dia</th><th>Novas</th><th>Prioridade</th><th>Decisões do RH</th><th>Entrevistas marcadas</th></tr>" +
                      "".join(f"<tr><td>{_e(d['rotulo'])}</td><td>{d['novas']}</td><td>{d['a']}</td><td>{d['decisoes']}</td><td>{d['agendadas']}</td></tr>" for d in r["por_dia"]) +
                      "</table></div>")
    partes.append("<div class='c'><h2>Entrevistas a partir de hoje</h2><table><tr><th>Quando</th><th>Candidato</th><th>Vaga</th><th>Com</th></tr>" +
                  ("".join(f"<tr><td>{datetime.fromisoformat(a['quando']):%d/%m %H:%M}</td><td>{_e(a['candidato'])}</td><td>{_e(a['vaga'])}</td><td>{_e(a['entrevistadores'])}</td></tr>"
                           for a in r["agenda"]) or "<tr><td colspan='4'>Nenhuma entrevista marcada.</td></tr>") + "</table></div>")
    partes.append("<div class='c'><h2>Melhores candidaturas do período</h2><table><tr><th>Nota</th><th>Candidato</th><th>Por quê</th></tr>" +
                  "".join(f"<tr><td><span class='p {t['faixa']}'>{t['nota']} · {t['faixa']}</span></td><td><b>{_e(t['nome'])}</b><br>{_e(t['vaga'])}</td><td>{_e(t['motivo'])}</td></tr>"
                          for t in r["top"]) + "</table></div>")
    partes.append("<div class='c'><h2>Equidade (autodeclaração opcional)</h2><table><tr><th>Dimensão</th><th>Indicador</th><th>Razão menor/maior</th><th>p (Fisher)</th><th>Status</th></tr>" +
                  "".join(f"<tr><td>{_e(x['dimensao'])}</td><td>{_e(x['indicador'])}</td><td>{_n(x['razao'])}</td><td>{_n(x['p'])}</td><td class='{x['status']}'>{_e(x['status'])}</td></tr>"
                          for x in r["equidade"]) + "</table></div>")
    if r["lgpd"]:
        partes.append("<div class='c'><h2>LGPD</h2><table>" + "".join(f"<tr><td>{x['quando'][8:10]}/{x['quando'][5:7]}</td><td>{_e(x['tipo'].replace('_', ' '))}</td><td>{_e(x['detalhe'])}</td></tr>"
                                                                    for x in r["lgpd"]) + "</table></div>")
    pr = r["premissas"]
    partes.append(f"<p class='n'>* Estimativa: triagem manual de {_n(pr['min_triagem_manual'])} min por currículo contra {_n(pr['min_revisao_copiloto'])} min revisando a nota explicada; "
                  f"agendamento manual de {_n(pr['min_agenda_manual'])} min contra {_n(pr['min_agenda_copiloto'])} min. Premissas configuráveis. "
                  "Gerado automaticamente pelo ai-recruiting-copilot. Dados 100% fictícios. A IA não reprova: toda decisão é de uma pessoa do RH.</p></div></body></html>")
    return "\n".join(partes)


# ----------------------------------------------------------------------------- PDF
def _latin(s) -> str:
    s = str(s if s is not None else "-").replace("·", "-").replace("–", "-").replace("—", "-").replace("›", ">").replace("→", "->").replace("≥", ">=")
    return s.encode("latin-1", "replace").decode("latin-1")


def pdf_relatorio(r: dict, destino: Path, empresa: str) -> Path:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_creation_date(datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc))  # fixo: PDF idêntico entre execuções
    pdf.set_auto_page_break(True, 14)
    pdf.add_page()
    pdf.set_fill_color(42, 31, 78)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 17)
    pdf.set_xy(12, 9)
    pdf.cell(0, 8, _latin(r["titulo"]))
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(12, 19)
    pdf.cell(0, 6, _latin(f"{r['periodo']} - {empresa} (ficticia) - dados ficticios"))
    k = r["kpis"]
    itens = [("Candidaturas", k["candidaturas"]), ("Triadas", k["triadas"]), ("Prioridade (A)", k["a"]), ("Fila do RH", k["fila"]),
             ("Decisoes do RH", k["decisoes"]), ("Entrevistas", k["agendadas"]), ("Horas econom.*", _n(k["horas_economizadas"])), ("Reprov. pela IA", k["reprovadas_pela_ia"])]
    for i, (a, b) in enumerate(itens):
        x, y = 12 + (i % 4) * 47, 42 + (i // 4) * 20
        pdf.set_draw_color(226, 222, 238)
        pdf.rect(x, y, 44, 17)
        pdf.set_xy(x + 3, y + 2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(107, 100, 133)
        pdf.cell(38, 4, _latin(a.upper()))
        pdf.set_xy(x + 3, y + 7)
        pdf.set_font("Helvetica", "B", 14)
        pdf.set_text_color(91, 63, 209)
        pdf.cell(38, 8, _latin(b))
    pdf.set_text_color(28, 21, 48)
    pdf.set_y(86)

    def titulo(t):
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 7, _latin(t.upper()), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)

    titulo("Funil por vaga")
    for v in r["por_vaga"]:
        pdf.cell(0, 5.5, _latin(f"{v['vaga']}: {v['candidaturas']} candidaturas - {v['ab']} A/B - {v['decididas']} decididas - {v['avancadas']} p/ entrevista - "
                                f"{v['agendadas']} marcadas - {v['fila']} na fila"), new_x="LMARGIN", new_y="NEXT")
    if r["tipo"] == "semanal":
        titulo("Por dia")
        for d in r["por_dia"]:
            pdf.cell(0, 5.5, _latin(f"{d['rotulo']}: {d['novas']} novas - {d['a']} prioridade - {d['decisoes']} decisoes - {d['agendadas']} entrevistas marcadas"),
                     new_x="LMARGIN", new_y="NEXT")
    titulo("Entrevistas a partir de hoje")
    for a in r["agenda"][:10] or [{"quando": None}]:
        if not a["quando"]:
            pdf.cell(0, 5.5, "Nenhuma entrevista marcada.", new_x="LMARGIN", new_y="NEXT")
            break
        pdf.cell(0, 5.5, _latin(f"{datetime.fromisoformat(a['quando']):%d/%m %H:%M}  {a['candidato']} - {a['vaga']}"), new_x="LMARGIN", new_y="NEXT")
    titulo("Melhores candidaturas do periodo")
    for t in r["top"][:8]:
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 5.5, _latin(f"{t['nota']} ({t['faixa']})  {t['nome']} - {t['vaga']}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4.2, _latin(t["motivo"]), new_x="LMARGIN", new_y="NEXT")
    titulo("Equidade (autodeclaracao opcional)")
    for x in r["equidade"]:
        pdf.cell(0, 5.5, _latin(f"{x['dimensao']} - {x['indicador']}: razao {_n(x['razao'])} - p {_n(x['p'])} - {x['status']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pr = r["premissas"]
    pdf.multi_cell(0, 4, _latin(f"* Estimativa: {_n(pr['min_triagem_manual'])} min por curriculo na triagem manual contra {_n(pr['min_revisao_copiloto'])} min revisando a nota; "
                                f"{_n(pr['min_agenda_manual'])} min por agendamento manual contra {_n(pr['min_agenda_copiloto'])} min. Gerado pelo ai-recruiting-copilot. "
                                "A IA nao reprova: toda decisao e de uma pessoa do RH."))
    destino.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(destino))
    return destino


# ----------------------------------------------------------------------------- e-mail
def enviar_email(r: dict, corpo_html: str, anexo: Path | None, cfg) -> dict:
    msg = EmailMessage()
    msg["Subject"] = f"{r['titulo']} · {r['periodo']}"
    msg["From"] = "copiloto@sabia.exemplo"
    msg["To"] = cfg.email_relatorio
    msg.set_content(f"{r['titulo']} ({r['periodo']}): {r['kpis']['candidaturas']} candidaturas, {r['kpis']['a']} prioridade, {r['kpis']['fila']} na fila do RH, "
                    f"{r['kpis']['agendadas']} entrevistas marcadas.")
    msg.add_alternative(corpo_html, subtype="html")
    if anexo and anexo.exists():
        msg.add_attachment(anexo.read_bytes(), maintype="application", subtype="pdf", filename=anexo.name)
    modo = "simulado"
    if cfg.smtp_host:
        try:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_porta, timeout=20) as s:
                s.starttls()
                if cfg.smtp_usuario:
                    s.login(cfg.smtp_usuario, cfg.smtp_senha)
                s.send_message(msg)
            modo = "smtp"
        except Exception as erro:  # noqa: BLE001
            log.warning("Falha no SMTP (%s): e-mail gravado como simulado", erro)
    eml = cfg.pasta_saida / f"email_{r['tipo']}.eml"
    eml.parent.mkdir(parents=True, exist_ok=True)
    eml.write_bytes(bytes(msg))
    return {"nome": f"E-mail do relatório {'diário' if r['tipo'] == 'diario' else 'semanal'}", "destino": cfg.email_relatorio, "itens": 1, "modo": modo,
            "arquivo": eml.name}


def gerar_relatorios(payload: dict, cfg, enviar: bool = True, tipos=("diario", "semanal")) -> tuple[dict, list[dict]]:
    pasta = cfg.pasta_docs / "relatorios"
    pasta.mkdir(parents=True, exist_ok=True)
    empresa = payload["meta"]["empresa"]
    saida, entregas = {}, []
    for tipo in tipos:
        r = montar(tipo, payload)
        corpo = html_relatorio(r, empresa)
        (pasta / f"{tipo}.html").write_text(corpo, encoding="utf-8")
        pdf = pdf_relatorio(r, pasta / f"{tipo}.pdf", empresa)
        saida[tipo] = {**r, "html": f"relatorios/{tipo}.html", "pdf": f"relatorios/{tipo}.pdf"}
        if enviar:
            entregas.append(enviar_email(r, corpo, pdf, cfg))
    return saida, entregas

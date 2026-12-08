"""
Agenda de entrevistas: propõe horários livres para a recrutadora e o gestor da vaga e gera o convite (.ics).

Regras (politica_contratacao.md › Agendamento):
- dias úteis, expediente de 09:00 às 18:00, fora do almoço e dos compromissos de cada pessoa;
- pelo menos ANTECEDENCIA_HORAS à frente, dentro de JANELA_AGENDA_DIAS dias úteis;
- respeita a preferência do candidato (manhã, tarde ou qualquer);
- horários já propostos a outro candidato ficam reservados até a resposta (sem conflito por corrida);
- HORARIOS_PROPOSTOS opções, de preferência em dias diferentes.
Em produção a agenda vem do Google Calendar ou Outlook (free/busy); aqui vem de data/agenda.json.
"""

from __future__ import annotations

from datetime import datetime, timedelta

PASSO_MIN = 30


def _intervalos(agenda: dict, quem: set[str]) -> list[tuple[datetime, datetime]]:
    return [(datetime.fromisoformat(o["inicio"]), datetime.fromisoformat(o["fim"])) for o in agenda.get("ocupado", []) if o["quem"] in quem]


def _livre(ini: datetime, fim: datetime, ocupado: list[tuple[datetime, datetime]]) -> bool:
    return all(fim <= a or ini >= b for a, b in ocupado)


def propor(agora: datetime, vaga_id: str, preferencia: str | None, agenda: dict, reservados: list[dict], cfg) -> list[dict]:
    """Horários livres para entrevista. `reservados`: [{inicio, fim, vaga_id}] de outras entrevistas propostas ou marcadas."""
    dur = timedelta(minutes=cfg.duracao_entrevista_min)
    ocupado_rec = _intervalos(agenda, {"recrutadora"})
    ocupado_ges = _intervalos(agenda, {vaga_id})
    for r in reservados:  # a recrutadora está em todas as entrevistas; o gestor, só nas da vaga dele
        par = (datetime.fromisoformat(r["inicio"]), datetime.fromisoformat(r["fim"]))
        ocupado_rec.append(par)
        if r["vaga_id"] == vaga_id:
            ocupado_ges.append(par)
    minimo = agora + timedelta(hours=cfg.antecedencia_horas)
    dia = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    dias_uteis, por_dia = 0, []
    while dias_uteis < cfg.janela_agenda_dias + 1:
        if dia.weekday() < 5:
            if dia.date() > agora.date():
                dias_uteis += 1
            livres = []
            t = dia.replace(hour=9)
            while t + dur <= dia.replace(hour=18):
                ok_pref = preferencia in (None, "", "qualquer") or (preferencia == "manha" and t.hour < 12) or (preferencia == "tarde" and t.hour >= 13)
                if t >= minimo and ok_pref and _livre(t, t + dur, ocupado_rec) and _livre(t, t + dur, ocupado_ges):
                    livres.append(t)
                t += timedelta(minutes=PASSO_MIN)
            if livres:
                por_dia.append(livres)
        dia += timedelta(days=1)
    escolhidos = [d[0] for d in por_dia][: cfg.horarios_propostos]
    for d in por_dia:  # poucos dias livres: completa com outros horários dos mesmos dias, sem sobrepor
        for t in d[1:]:
            if len(escolhidos) >= cfg.horarios_propostos:
                break
            if all(abs((t - e).total_seconds()) >= dur.total_seconds() for e in escolhidos):
                escolhidos.append(t)
    escolhidos.sort()
    return [{"inicio": t.isoformat(timespec="seconds"), "fim": (t + dur).isoformat(timespec="seconds")} for t in escolhidos]


def conflitos(entrevistas: list[dict], agenda: dict) -> list[str]:
    """Checagem de integridade: entrevistas marcadas que se sobrepõem entre si ou à agenda de alguém."""
    marcadas = [e for e in entrevistas if e["status"] == "agendada"]
    erros = []
    for i, a in enumerate(marcadas):
        ia, fa = datetime.fromisoformat(a["inicio"]), datetime.fromisoformat(a["fim"])
        for b in marcadas[i + 1:]:
            ib, fb = datetime.fromisoformat(b["inicio"]), datetime.fromisoformat(b["fim"])
            if ia < fb and ib < fa:
                erros.append(f"{a['id']} × {b['id']}: recrutadora em duas entrevistas")
        if not _livre(ia, fa, _intervalos(agenda, {"recrutadora", a["vaga_id"]})):
            erros.append(f"{a['id']}: sobrepõe um compromisso da agenda")
    return erros


def ics(e: dict, empresa: str, local: str) -> str:
    def z(s):
        return datetime.fromisoformat(s).strftime("%Y%m%dT%H%M%S")

    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ai-recruiting-copilot//PT-BR", "METHOD:REQUEST", "BEGIN:VEVENT",
        f"UID:{e['id']}@recrutamento.exemplo", f"DTSTAMP:{z(e['agendada_em'])}", f"DTSTART;TZID=America/Sao_Paulo:{z(e['inicio'])}",
        f"DTEND;TZID=America/Sao_Paulo:{z(e['fim'])}", f"SUMMARY:Entrevista · {e['vaga_titulo']} · {empresa}",
        f"LOCATION:{local}", f"DESCRIPTION:Entrevista com {e['entrevistadores']}. Dados de demonstração (fictícios).", "END:VEVENT", "END:VCALENDAR", ""])

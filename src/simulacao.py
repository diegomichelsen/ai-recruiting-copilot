"""
Recrutadora simulada da demonstração: em dia útil, às 09:00, trabalha a fila do RH acumulada até ali.

As ações passam pelas mesmas travas do motor (conferir leitura → avançar, banco de talentos ou não
seguir com motivo), então o funil da demo é preenchido pelo fluxo real. As probabilidades são fixas e
o sorteio usa o id da candidatura como semente: a mesma execução sempre gera o mesmo funil. O sorteio
não olha nome, gênero nem idade (a recrutadora simulada vê o mesmo perfil cego que a nota).
Fim de semana ninguém trabalha a fila, e na segunda-feira 07/12 (o "hoje" da demo) a fila de hoje
está esperando: é o que aparece no painel.
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta

RECRUTADORA = "Bruna Alves (recrutadora simulada)"
P_AVANCAR = {"A": 0.85, "B": 0.45, "C": 0.15}
P_BANCO = {"A": 0.1, "B": 0.3, "C": 0.35}
P_NAO_SEGUIR_C = 0.3
NOTAS_AVANCO_C = ["Confirmei por telefone a experiência que não estava no currículo.", "Disponibilidade confirmada por telefone; vale a entrevista.",
                  "Currículo incompleto, mas indicação da loja; vamos conversar."]


def _rng(cid: str, dia: str) -> random.Random:
    return random.Random(int(hashlib.sha1(f"{cid}{dia}".encode()).hexdigest()[:8], 16))


def motivo_nao_seguir(c: dict) -> str:
    falta = c.get("obrigatorios_sem_evidencia") or []
    if falta:
        return f"Requisito obrigatório não atendido: {falta[0].lower()} (confirmado com o candidato)."
    pior = min(c.get("componentes") or [{"descricao": "requisitos da vaga", "cobertura": 0}], key=lambda x: (x["cobertura"], -x.get("peso", 0)))
    return f"Abaixo do pedido em {pior['descricao'].split(' (')[0].lower()}; outras candidaturas atendem melhor."


def trabalhar_fila(motor, dia: str) -> dict:
    """Ações da recrutadora em `dia` (AAAA-MM-DD) às 09:00, sobre candidaturas que chegaram antes disso."""
    manha = datetime.fromisoformat(dia + "T09:00:00-03:00")
    feitos = {"conferidas": 0, "avancadas": 0, "banco": 0, "nao_seguir": 0}
    if manha.weekday() >= 5:
        return feitos
    fila = [c for c in motor.banco.candidaturas() if c["status"] in ("aguardando_decisao", "revisao_humana", "revisar_extracao") and c["criado_em"] < manha.isoformat()]
    fila.sort(key=lambda c: (-(c.get("nota") or 0), c["id"]))
    for i, c in enumerate(fila):
        t = manha + timedelta(minutes=4 * i)
        q = lambda m=0, t=t: (t + timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731
        r = _rng(c["id"], dia)
        if c["status"] == "revisar_extracao":
            c = motor.conferir_extracao(c["id"], RECRUTADORA, q())
            feitos["conferidas"] += 1
            if c["status"] not in ("aguardando_decisao", "revisao_humana"):
                continue
        x = r.random()
        f = c["faixa"]
        if x < P_AVANCAR[f]:
            motor.avancar(c["id"], RECRUTADORA, q(2))
            if f == "C":
                motor.anotar(c["id"], r.choice(NOTAS_AVANCO_C), RECRUTADORA, q(3))
            feitos["avancadas"] += 1
        elif x < P_AVANCAR[f] + P_BANCO[f]:
            motor.guardar_banco(c["id"], RECRUTADORA, q(2))
            feitos["banco"] += 1
        elif f == "C" and x < P_AVANCAR[f] + P_BANCO[f] + P_NAO_SEGUIR_C:
            motor.nao_seguir(c["id"], RECRUTADORA, q(2), motivo_nao_seguir(c))
            feitos["nao_seguir"] += 1
    if any(feitos.values()):
        motor.ex.evento(f"RH (simulado) trabalhou a fila de {dia[8:10]}/{dia[5:7]}: {feitos['avancadas']} para entrevista, {feitos['banco']} para o banco de talentos, "
                        f"{feitos['nao_seguir']} não seguir (com motivo)" + (f", {feitos['conferidas']} leitura(s) de OCR conferida(s)" if feitos["conferidas"] else ""))
    return feitos

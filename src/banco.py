"""
Persistência em SQLite (arquivo único, sem servidor): candidatos, candidaturas, capturas, entrevistas, histórico e LGPD.

- `capturas (fonte, id_origem)` é a chave de idempotência: reentrega do mesmo registro não cria nada.
- `candidatos` guarda colunas de busca (e-mail, telefone E.164, nome) e o registro completo em JSON.
- `candidaturas` liga candidato × vaga (uma pessoa pode concorrer a duas vagas com um cadastro só).
- `historico` é a trilha de auditoria (quem mudou o quê, quando e por quê); `lgpd` registra exclusões
  e anonimizações com o hash do titular, nunca o dado apagado.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS candidatos (id TEXT PRIMARY KEY, email TEXT, telefone TEXT, chave_nome TEXT, dados TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_cand_email ON candidatos(email);
CREATE INDEX IF NOT EXISTS ix_cand_fone ON candidatos(telefone);
CREATE TABLE IF NOT EXISTS candidaturas (id TEXT PRIMARY KEY, candidato_id TEXT, vaga_id TEXT, status TEXT, faixa TEXT, nota INTEGER, dia TEXT,
    dados TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_cdt_cand ON candidaturas(candidato_id);
CREATE TABLE IF NOT EXISTS capturas (fonte TEXT, id_origem TEXT, ciclo INTEGER, candidato_id TEXT, PRIMARY KEY (fonte, id_origem));
CREATE TABLE IF NOT EXISTS historico (id INTEGER PRIMARY KEY AUTOINCREMENT, alvo TEXT, quando TEXT, ciclo INTEGER, de TEXT, para TEXT, por TEXT, detalhe TEXT);
CREATE INDEX IF NOT EXISTS ix_hist_alvo ON historico(alvo);
CREATE TABLE IF NOT EXISTS entrevistas (id TEXT PRIMARY KEY, candidatura_id TEXT, status TEXT, inicio TEXT, dados TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lgpd (id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT, ciclo INTEGER, tipo TEXT, titular TEXT, detalhe TEXT);
CREATE TABLE IF NOT EXISTS cursores (fonte TEXT PRIMARY KEY, ate TEXT);
CREATE TABLE IF NOT EXISTS ciclos (n INTEGER PRIMARY KEY, inicio TEXT, fim TEXT, resumo TEXT);
"""
TABELAS = ("candidatos", "candidaturas", "capturas", "historico", "entrevistas", "lgpd", "cursores", "ciclos")


class Banco:
    def __init__(self, caminho: str = ":memory:"):
        if caminho != ":memory:":
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self.caminho = caminho
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.con.executescript(ESQUEMA)

    def reiniciar(self) -> None:
        with self.lock:
            for t in TABELAS:
                self.con.execute(f"DELETE FROM {t}")  # noqa: S608 (nomes fixos)
            self.con.commit()

    def _exec(self, sql: str, args=()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.con.execute(sql, args)
            self.con.commit()
            return cur

    def _json(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [json.loads(r[0]) for r in self.con.execute(sql, args)]

    # ------------------------------------------------------------------ idempotência
    def registrar_captura(self, fonte: str, id_origem: str, ciclo: int) -> bool:
        """True se o registro é novo; False se já foi processado (reentrega)."""
        return self._exec("INSERT OR IGNORE INTO capturas VALUES (?,?,?,?)", (fonte, id_origem, ciclo, None)).rowcount == 1

    def vincular_captura(self, fonte: str, id_origem: str, candidato_id: str) -> None:
        self._exec("UPDATE capturas SET candidato_id=? WHERE fonte=? AND id_origem=?", (candidato_id, fonte, id_origem))

    def total(self, tabela: str) -> int:
        with self.lock:
            return self.con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]  # noqa: S608

    # ------------------------------------------------------------------ candidatos
    def salvar_candidato(self, c: dict) -> None:
        self._exec("INSERT OR REPLACE INTO candidatos VALUES (?,?,?,?,?)",
                   (c["id"], c.get("email"), c.get("telefone"), c.get("chave_nome"), json.dumps(c, ensure_ascii=False, default=str)))

    def candidato(self, cid: str) -> dict | None:
        r = self._json("SELECT dados FROM candidatos WHERE id=?", (cid,))
        return r[0] if r else None

    def achar_candidato(self, email: str = "", telefone: str = "") -> str | None:
        """Mesma pessoa: e-mail (sem caixa) ou telefone normalizado (E.164). Nome sozinho não basta (homônimos)."""
        with self.lock:
            for campo, valor in (("email", email), ("telefone", telefone)):
                if valor:
                    r = self.con.execute(f"SELECT id FROM candidatos WHERE {campo}=?", (valor,)).fetchone()  # noqa: S608
                    if r:
                        return r[0]
        return None

    def candidatos(self) -> list[dict]:
        return self._json("SELECT dados FROM candidatos ORDER BY id")

    # ------------------------------------------------------------------ candidaturas
    def salvar(self, c: dict) -> None:
        self._exec("INSERT OR REPLACE INTO candidaturas VALUES (?,?,?,?,?,?,?,?)",
                   (c["id"], c["candidato_id"], c["vaga_id"], c.get("status"), c.get("faixa"), c.get("nota"), c.get("dia"),
                    json.dumps(c, ensure_ascii=False, default=str)))

    def candidatura(self, cid: str) -> dict | None:
        r = self._json("SELECT dados FROM candidaturas WHERE id=?", (cid,))
        return r[0] if r else None

    def candidaturas(self, **filtros) -> list[dict]:
        conds = [f"{k}=?" for k, v in filtros.items() if v not in (None, "")]
        args = [v for v in filtros.values() if v not in (None, "")]
        sql = "SELECT dados FROM candidaturas" + (" WHERE " + " AND ".join(conds) if conds else "")
        return self._json(sql + " ORDER BY COALESCE(nota, -1) DESC, id", args)

    def candidaturas_de(self, candidato_id: str) -> list[dict]:
        return self._json("SELECT dados FROM candidaturas WHERE candidato_id=? ORDER BY id", (candidato_id,))

    def remover_candidatura(self, cid: str) -> None:
        self._exec("DELETE FROM candidaturas WHERE id=?", (cid,))

    # ------------------------------------------------------------------ entrevistas
    def salvar_entrevista(self, e: dict) -> None:
        self._exec("INSERT OR REPLACE INTO entrevistas VALUES (?,?,?,?,?)",
                   (e["id"], e["candidatura_id"], e["status"], e.get("inicio"), json.dumps(e, ensure_ascii=False, default=str)))

    def entrevistas(self, status: str | None = None) -> list[dict]:
        if status:
            return self._json("SELECT dados FROM entrevistas WHERE status=? ORDER BY COALESCE(inicio, id)", (status,))
        return self._json("SELECT dados FROM entrevistas ORDER BY COALESCE(inicio, id)")

    def entrevista_de(self, candidatura_id: str) -> dict | None:
        r = self._json("SELECT dados FROM entrevistas WHERE candidatura_id=? AND status!='cancelada' ORDER BY id DESC", (candidatura_id,))
        return r[0] if r else None

    # ------------------------------------------------------------------ histórico, LGPD, cursores, ciclos
    def historico_add(self, alvo: str, quando: str, ciclo: int | None, de: str | None, para: str, por: str, detalhe: str = "") -> None:
        self._exec("INSERT INTO historico (alvo, quando, ciclo, de, para, por, detalhe) VALUES (?,?,?,?,?,?,?)", (alvo, quando, ciclo, de, para, por, detalhe))

    def historico(self, alvo: str | None = None) -> list[dict]:
        with self.lock:
            if alvo:
                return [dict(r) for r in self.con.execute("SELECT * FROM historico WHERE alvo=? ORDER BY id", (alvo,))]
            return [dict(r) for r in self.con.execute("SELECT * FROM historico ORDER BY id")]

    def anonimizar_historico(self, alvo: str) -> None:
        self._exec("UPDATE historico SET detalhe='(dado removido a pedido do titular)' WHERE alvo=? AND por!='motor'", (alvo,))

    def lgpd_add(self, quando: str, ciclo: int | None, tipo: str, titular: str, detalhe: str) -> None:
        self._exec("INSERT INTO lgpd (quando, ciclo, tipo, titular, detalhe) VALUES (?,?,?,?,?)", (quando, ciclo, tipo, titular, detalhe))

    def lgpd(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute("SELECT * FROM lgpd ORDER BY id")]

    def cursor(self, fonte: str) -> str | None:
        with self.lock:
            r = self.con.execute("SELECT ate FROM cursores WHERE fonte=?", (fonte,)).fetchone()
        return r[0] if r else None

    def avancar_cursor(self, fonte: str, ate: str) -> None:
        self._exec("INSERT OR REPLACE INTO cursores VALUES (?,?)", (fonte, ate))

    def salvar_ciclo(self, n: int, inicio: str, fim: str, resumo: dict) -> None:
        self._exec("INSERT OR REPLACE INTO ciclos VALUES (?,?,?,?)", (n, inicio, fim, json.dumps(resumo, ensure_ascii=False, default=str)))

    def ciclos(self) -> list[dict]:
        with self.lock:
            return [{"n": r["n"], "inicio": r["inicio"], "fim": r["fim"], **json.loads(r["resumo"])} for r in self.con.execute("SELECT * FROM ciclos ORDER BY n")]

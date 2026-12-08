"""
Grava docs/demo.gif a partir da stack real rodando (docker compose up).

    pip install playwright && playwright install chromium
    python scripts/gravar_gif.py                   # ou: bash scripts/gravar_gif.sh (sobe a stack e grava)

Roteiro:
    1. Painel (http://localhost:8000): ▶ Executar manda as 28 janelas de 6 h da semana pelo webhook do n8n
    2. Fila do RH: nota 0-100 requisito a requisito com evidência e citação, perfil cego, decisão humana
    3. Agenda de entrevistas
    4. n8n · Executions: um ciclo com prioridade → alerta no Slack
    5. Equidade e LGPD, funil, relatórios automáticos e avaliação

Login no n8n: N8N_EMAIL / N8N_SENHA. Se o n8n ainda não tem dono, o script cria um com esses dados
(padrão demo@recrutamento.exemplo / Recrutamento#2026, só para a sua máquina). Requer ffmpeg no PATH.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
API = os.getenv("API_URL", "http://localhost:8000")
N8N = os.getenv("N8N_URL", "http://localhost:5678")
EMAIL = os.getenv("N8N_EMAIL", "demo@recrutamento.exemplo")
SENHA = os.getenv("N8N_SENHA", "Recrutamento#2026")
CHROME = os.getenv("CHROME_PATH")  # opcional: outro Chromium
LARGURA, ALTURA, SAIDA_LARGURA = 1440, 1000, 960
FONTE = next((f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                          "C:/Windows/Fonts/arialbd.ttf") if Path(f).exists()), None)


def preparar_n8n() -> None:
    if httpx.get(f"{N8N}/rest/settings", timeout=10).json()["data"]["userManagement"].get("showSetupOnFirstLoad"):
        httpx.post(f"{N8N}/rest/owner/setup", json={"email": EMAIL, "firstName": "Demo", "lastName": "Recrutamento", "password": SENHA},
                   timeout=10).raise_for_status()
        print(f"n8n: dono criado ({EMAIL})")


async def fechar_avisos(page) -> None:
    """Fecha o painel "Production Checklist" e outros avisos do n8n, se aparecerem."""
    for _ in range(2):
        await page.keyboard.press("Escape")
    ignorar = page.get_by_text("Ignore for all workflows")
    if await ignorar.count() and await ignorar.first.is_visible():
        await ignorar.first.click()
        await page.wait_for_timeout(400)


class Gravador:
    def __init__(self, pasta: Path):
        self.pasta, self.n, self.legenda = pasta, 0, ""
        self.duracoes: list[float] = []
        self.fonte = ImageFont.truetype(FONTE, 22) if FONTE else ImageFont.load_default()

    async def quadro(self, page, segundos: float = 0.35) -> None:
        caminho = self.pasta / f"{self.n:04d}.png"
        await page.screenshot(path=str(caminho))
        img = Image.open(caminho).convert("RGB")
        if self.legenda:
            d = ImageDraw.Draw(img, "RGBA")
            w = d.textlength(self.legenda, font=self.fonte) + 40
            d.rounded_rectangle([(LARGURA - w) / 2, ALTURA - 70, (LARGURA + w) / 2, ALTURA - 26], 12, fill=(30, 20, 60, 232))
            d.text((LARGURA / 2, ALTURA - 48), self.legenda, font=self.fonte, fill="white", anchor="mm")
        img.resize((SAIDA_LARGURA, round(ALTURA * SAIDA_LARGURA / LARGURA)), Image.LANCZOS).save(caminho)
        self.duracoes.append(segundos)
        self.n += 1

    async def durante(self, page, segundos: float, intervalo: float = 0.45, ate=None) -> None:
        fim = time.time() + segundos
        while time.time() < fim:
            t0 = time.time()
            await self.quadro(page, intervalo)
            if ate and await ate():
                break
            await asyncio.sleep(max(0, intervalo - (time.time() - t0)))

    def montar(self, destino: Path) -> None:
        lista = self.pasta / "quadros.txt"
        linhas = [f"file '{self.pasta / f'{i:04d}.png'}'\nduration {d:.2f}" for i, d in enumerate(self.duracoes)]
        lista.write_text("\n".join(linhas) + f"\nfile '{self.pasta / f'{self.n - 1:04d}.png'}'\n")
        paleta = self.pasta / "paleta.png"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista)]
        subprocess.run(base + ["-vf", "palettegen=max_colors=96:stats_mode=diff", str(paleta)], check=True)
        subprocess.run(base + ["-i", str(paleta), "-lavfi", "paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                               "-loop", "0", str(destino)], check=True)


async def gravar(destino: Path) -> None:
    from playwright.async_api import async_playwright

    httpx.get(f"{API}/health", timeout=5).raise_for_status()
    preparar_n8n()
    pasta = Path(tempfile.mkdtemp(prefix="gif_"))
    g = Gravador(pasta)
    async with async_playwright() as p:
        nav = await p.chromium.launch(executable_path=CHROME) if CHROME else await p.chromium.launch()
        ctx = await nav.new_context(viewport={"width": LARGURA, "height": ALTURA}, timezone_id="America/Sao_Paulo",
                                    locale="pt-BR", color_scheme="light")
        (await ctx.request.post(f"{N8N}/rest/login", data={"emailOrLdapLoginId": EMAIL, "password": SENHA})).ok or sys.exit("Login no n8n falhou: defina N8N_EMAIL e N8N_SENHA")
        painel = await ctx.new_page()

        # 1. Semana pelo n8n, vista na grade de ciclos
        await painel.goto(f"{API}/painel/")
        await painel.wait_for_function("document.querySelector('#modoTx').textContent.startsWith('Ao vivo')")
        await painel.click('.rail button[data-v="ciclos"]')
        await painel.wait_for_timeout(600)
        g.legenda = "1 · ▶ Executar: 28 janelas de 6 h pelo webhook do n8n (captar → ler → perfil cego → nota)"
        await g.durante(painel, 1.6)
        await painel.click("#executar")
        await painel.wait_for_timeout(1500)
        await g.durante(painel, 150, intervalo=0.7, ate=lambda: painel.is_enabled("#executar"))
        await painel.click('.cy[data-n="18"]')
        await painel.wait_for_timeout(400)
        g.legenda = "Drive fora do ar: 3 tentativas com backoff, cursor mantido, o ciclo seguinte recupera"
        await g.durante(painel, 3.0)

        # 2. Fila do RH
        await painel.click('.rail button[data-v="fila"]:not(.lg)')
        await painel.wait_for_timeout(700)
        g.legenda = "2 · Fila do RH: nota 0-100 requisito a requisito, com a linha do currículo e a vaga citada"
        await g.durante(painel, 3.4)
        await painel.locator("#det").evaluate("e => e.scrollTo({top: 520, behavior: 'instant'})")
        await painel.wait_for_timeout(300)
        g.legenda = "Perguntas de entrevista via RAG e o currículo como a IA leu: sem nome, idade, gênero, foto, endereço"
        await g.durante(painel, 3.2)
        await painel.locator("#det").evaluate("e => e.scrollTo({top: 0, behavior: 'instant'})")
        await painel.click('[data-act="avancar"]')
        await painel.wait_for_timeout(700)
        g.legenda = "A IA nunca reprova: só a recrutadora decide, com nome registrado"
        await g.durante(painel, 2.6)

        # 3. Agenda
        await painel.click('.rail button[data-v="agenda"]')
        await painel.wait_for_timeout(600)
        g.legenda = "3 · Agenda: 3 horários livres para recrutadora e gestor, o candidato escolhe, convite .ics"
        await g.durante(painel, 3.0)

        # 4. n8n: execução de um ciclo com alerta
        n8n = await ctx.new_page()
        await n8n.goto(f"{N8N}/workflow/recrCiclo000001/executions")
        await n8n.wait_for_timeout(3500)
        await fechar_avisos(n8n)
        g.legenda = "4 · n8n: uma execução por janela de 6 h, com retry na captação"
        await g.durante(n8n, 2.4)
        itens = n8n.get_by_text("Succeeded in")
        for i in range(min(await itens.count(), 30)):
            await itens.nth(i).click()
            await n8n.wait_for_timeout(700)
            if await n8n.get_by_text("8. Alertar RH (Slack)").count():
                break
        await fechar_avisos(n8n)
        tela = await n8n.locator(".vue-flow").first.bounding_box()
        if tela:  # aproxima o canvas nas etapas e no desvio do alerta
            await n8n.mouse.move(tela["x"] + tela["width"] * 0.72, tela["y"] + tela["height"] * 0.55)
            for _ in range(2):
                await n8n.keyboard.down("Control")
                await n8n.mouse.wheel(0, -120)
                await n8n.keyboard.up("Control")
                await n8n.wait_for_timeout(250)
        g.legenda = "4 · n8n: prioridade nova ou fonte com falha → alerta no Slack do RH"
        await g.durante(n8n, 3.0)

        # 5. Equidade, funil, relatórios, avaliação
        await painel.bring_to_front()
        await painel.click('.rail button[data-v="equidade"]')
        await painel.wait_for_timeout(600)
        g.legenda = "5 · Equidade medida: regra dos 4/5 + teste de Fisher · LGPD: exclusão, retenção, consentimento"
        await g.durante(painel, 3.2)
        await painel.click('.rail button[data-v="vagas"]')
        await painel.wait_for_timeout(600)
        g.legenda = "Funil por vaga, distribuição das notas e candidatos com filtros"
        await g.durante(painel, 3.0)
        await painel.click('.rail button[data-v="relat"]')
        await painel.wait_for_timeout(1200)
        g.legenda = "Relatórios diário e semanal: HTML, PDF e e-mail para o RH, com horas poupadas"
        await g.durante(painel, 3.0)
        await painel.click('.rail button[data-v="aval"]')
        await painel.wait_for_timeout(600)
        g.legenda = "Avaliação no CI: faixa, viés, nunca reprova, leitura, deduplicação, LGPD e agenda"
        await g.durante(painel, 3.0)
        await painel.click('.rail button[data-v="fila"]:not(.lg)')
        await painel.wait_for_timeout(500)
        g.legenda = ""
        await g.durante(painel, 1.5)
        await nav.close()
    g.montar(destino)
    shutil.rmtree(pasta, ignore_errors=True)
    print(f"GIF gravado: {destino} ({destino.stat().st_size / 1e6:.1f} MB, {g.n} quadros)")


if __name__ == "__main__":
    asyncio.run(gravar(Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "docs" / "demo.gif"))

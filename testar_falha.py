#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ve o que a pagina mostra quando #chapter-image-list nao aparece."""
from playwright.sync_api import sync_playwright

TESTES = [
    ("dungeon-odyssey", "177"),
    ("reality-quest", "228"),
    ("the-martial-god-who-regressed-to-level-2", "135"),  # controlo que funciona
]

def testar(ctx, slug, cap):
    url = f"https://leituramanga.net/manga/{slug}/chapter/{cap}"
    page = ctx.new_page()
    print(f"\n{'='*70}\n{url}")
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        print(f"  HTTP status: {resp.status if resp else 'sem resposta'}")
        print(f"  URL final (depois de redirects): {page.url}")
        print(f"  Titulo: {page.title()}")
        page.wait_for_timeout(4000)
        info = page.evaluate("""() => ({
            h1: document.querySelector('h1') ? document.querySelector('h1').innerText.slice(0,200) : 'SEM H1',
            totalImg: document.querySelectorAll('img').length,
            lista: document.querySelectorAll('#chapter-image-list img').length,
            body: document.body.innerText.slice(0, 1500).replace(/\\n+/g, ' | '),
            temCloudflare: document.body.innerText.includes('Cloudflare') || document.body.innerText.includes('Checking your browser'),
            tem404: document.body.innerText.includes('404') || document.body.innerText.includes('Não encontrado') || document.body.innerText.includes('Nao encontrado'),
            temRemovido: document.body.innerText.includes('removido') || document.body.innerText.includes('indisponível') || document.body.innerText.includes('indisponivel'),
            temLogin: document.body.innerText.includes('Faça login') || document.body.innerText.includes('Faca login') || document.body.innerText.includes('Entrar'),
            temAdulto: document.body.innerText.includes('conteúdo adulto') || document.body.innerText.includes('conteudo adulto') || document.body.innerText.includes('18+'),
        })""")
        for k, v in info.items():
            print(f"  {k}: {v}")
        page.screenshot(path=f"falha_{slug}_{cap}.png", full_page=False)
        print(f"  Screenshot guardado: falha_{slug}_{cap}.png")
    except Exception as e:
        print(f"  ERRO goto: {e}")
    finally:
        page.close()

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            viewport={"width": 412, "height": 915}, locale="pt-BR")
        for slug, cap in TESTES:
            testar(ctx, slug, cap)
        browser.close()

if __name__ == "__main__":
    main()

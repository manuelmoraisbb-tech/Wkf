#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Testa se os capitulos de 120 paginas sao reais ou 2 capitulos misturados.
Uso:
  pip install playwright
  playwright install chromium
  python3 testar_120.py
"""
import re
from collections import Counter
from playwright.sync_api import sync_playwright

# 3 suspeitos (120) + 1 controlo normal (11 paginas, para comparar)
TESTES = [
    ("dungeon-odyssey", "177", "SUSPEITO 120"),
    ("the-martial-god-who-regressed-to-level-2", "135", "SUSPEITO 120"),
    ("reality-quest", "228", "SUSPEITO 120"),
    ("dungeon-odyssey", "181", "CONTROLO normal"),
]

def testar_um(page, slug, cap):
    url = f"https://leituramanga.net/manga/{slug}/chapter/{cap}"
    print(f"\n{'='*70}")
    print(f"{slug} cap {cap} -> {url}")
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_selector("#chapter-image-list img", timeout=30000)
    except Exception:
        print("  AVISO: lista nao apareceu")
    # Scroll devagar, a contar a cada passo
    contagens = []
    for i in range(30):
        page.evaluate("window.scrollBy(0, window.innerHeight)")
        page.wait_for_timeout(350)
        n = page.evaluate("document.querySelectorAll('#chapter-image-list img').length")
        contagens.append(n)
        if page.evaluate("window.innerHeight + window.scrollY >= document.body.scrollHeight - 500"):
            break
    page.wait_for_timeout(1200)
    # 1. Quantas imagens no fim?
    imgs = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('#chapter-image-list img').forEach(img => {
            const src = img.currentSrc || img.src || '';
            if (src.includes('cdn.leituramanga.net')) out.push(src);
        });
        return out;
    }""")
    # 2. Ha painel de fim / proximo capitulo na pagina?
    texto = page.evaluate("document.body.innerText.slice(0, 8000)")
    tem_fim = any(x in texto for x in ["Próximo Capítulo", "Proximo Capitulo", "Next Chapter", "Fim do Capítulo", "End of Chapter"])
    # 3. Agrupa por hash do lote: cdn/.../HASH-MANGA/HASH-LOTE/page-HASH-IMG-N.webp
    #    Se houver 2+ HASH-LOTE diferentes = misturou capitulos
    lotes = Counter()
    for u in imgs:
        partes = u.split("/")
        # partes[-2] = hash do lote (ex: 6b3076e0...) ou "capitulo-960" no padrao antigo
        lotes[partes[-2] if len(partes) >= 2 else "??"] += 1
    print(f"  Total de <img> no fim: {len(imgs)}")
    print(f"  Contagem a cada scroll: {contagens}")
    print(f"  Tem painel 'Proximo Capitulo / Fim'? {tem_fim}")
    print(f"  Hashes de lote encontrados: {len(lotes)}")
    for lote, qtd in lotes.most_common():
        print(f"    lote {lote[:20]}... : {qtd} paginas")
    # 4. Diagnostico
    if len(lotes) >= 2:
        print(f"  >>> DIAGNOSTICO: MISTURADO! Sao {len(lotes)} capitulos juntos. As 120 NAO sao reais.")
    elif len(imgs) >= 100:
        print(f"  >>> DIAGNOSTICO: 1 lote so. As {len(imgs)} paginas PARECEM reais (capitulo longo).")
    else:
        print(f"  >>> DIAGNOSTICO: Normal, {len(imgs)} paginas.")
    return len(imgs), len(lotes)

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36",
            viewport={"width": 412, "height": 915}, locale="pt-BR")
        page = ctx.new_page()
        resultados = []
        for slug, cap, rotulo in TESTES:
            print(f"\n--- {rotulo} ---")
            resultados.append((slug, cap, *testar_um(page, slug, cap)))
        browser.close()
    print(f"\n{'='*70}\nRESUMO:")
    for slug, cap, total, lotes in resultados:
        print(f"  {slug} cap {cap}: {total} paginas, {lotes} lote(s)")

if __name__ == "__main__":
    main()

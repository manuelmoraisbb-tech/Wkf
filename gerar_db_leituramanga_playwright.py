#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Leitura Manga - Playwright FINAL CORRIGIDO (404)
- Catalogo: requests
- Detalhe: requests
- Capitulos: Playwright, pagina nova por capitulo
- 404: NAO tenta de novo, marca erro="404"
- Retry 3x so se falhar a carregar (sem-lista / erro)
- Valida com o "N paginas" que o proprio site mostra no body
- --refazer-120: refaz mangas que tenham algum capitulo com 120

Uso:
  pip install playwright requests beautifulsoup4
  playwright install chromium
  python3 gerar_db_leituramanga_playwright.py --limite-mangas 1 --limite-capitulos 1 --saida teste.json
  python3 gerar_db_leituramanga_playwright.py --continuar --refazer-120 --saida mangas_db.json
"""
import argparse, json, re, sys, time, random
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs
import requests
from bs4 import BeautifulSoup

BASE = "https://leituramanga.net"
CACHE_DIR = Path(".cache_leituramanga")
CATALOGO_FILE = Path("catalogo.json")
UAS = [
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]
HEADERS = {"Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8", "Referer": BASE + "/"}

def limpar(s): return re.sub(r"\s+", " ", s or "").strip()
def absoluto(url, base=BASE): return urljoin(base, url) if url else None
def slug_manga(url):
    p = urlparse(url).path.strip("/")
    m = re.match(r"^manga/([^/]+)$", p)
    return m.group(1) if m else None
def num_capitulo(texto):
    texto = str(texto or "")
    m = re.search(r"(?:chapter|cap[ií]tulo|cap\.?)\s*[-:#.]?\s*(\d+(?:[.,]\d+)?)", texto, re.I)
    if not m: m = re.search(r"/chapter/(\d+(?:[.,]\d+)?)", texto, re.I)
    return m.group(1).replace(",", ".") if m else None
def imagem_url(img, base):
    for attr in ("src", "data-src", "data-lazy-src", "data-original"):
        v = img.get(attr)
        if v and not v.startswith("data:"): return absoluto(v, base)
    srcset = img.get("srcset") or img.get("data-srcset")
    if srcset: return absoluto(srcset.split(",")[-1].strip().split()[0], base)
    return None
def separar_capitulo(texto, url):
    texto = limpar(texto)
    numero = num_capitulo(texto) or num_capitulo(url)
    titulo = None
    m = re.search(r"(?:Cap[ií]tulo|Chapter)\s*\d+(?:[.,]\d+)?\s*[-:–—]?\s*(.+)$", texto, re.I)
    if m: titulo = limpar(m.group(1)) or None
    return numero, titulo

class Fonte:
    def __init__(self, delay=1.0, cache=True):
        self.delay, self.cache = delay, cache
        self.sess = requests.Session()
        self.sess.headers.update(HEADERS)
        if cache: CACHE_DIR.mkdir(exist_ok=True)
    def html(self, url):
        import hashlib
        url = absoluto(url)
        cachefile = CACHE_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
        if self.cache and cachefile.exists(): return cachefile.read_text(encoding="utf-8")
        for tentativa in range(5):
            try:
                self.sess.headers["User-Agent"] = random.choice(UAS)
                r = self.sess.get(url, timeout=35)
                if r.status_code in (429, 403, 503):
                    espera = int(r.headers.get("Retry-After", 0)) or (30 * (tentativa + 1))
                    print(f" ! {r.status_code} {url} -> dormir {espera}s", file=sys.stderr)
                    time.sleep(espera); continue
                if r.status_code == 404: return None
                r.raise_for_status()
                r.encoding = r.apparent_encoding or "utf-8"
                if self.cache: cachefile.write_text(r.text, encoding="utf-8")
                time.sleep(self.delay + random.uniform(0, 1.0))
                return r.text
            except requests.RequestException as e:
                print(f" ! {url}: {e} (tentativa {tentativa+1}/5)", file=sys.stderr)
                time.sleep(5 * (tentativa + 1))
        return None
    def soup(self, url):
        raw = self.html(url)
        return BeautifulSoup(raw, "html.parser") if raw else None

def extrair_cards(soup):
    resultado = {}
    if not soup: return resultado
    for a in soup.select('a[href*="/manga/"]'):
        url = absoluto(a.get("href")); slug = slug_manga(url or "")
        if not slug: continue
        card = a
        for parent in a.parents:
            if parent.name in ("body", "html"): break
            classes = " ".join(parent.get("class", []))
            if parent.name == "div" and "rounded-lg" in classes and parent.find("img"):
                card = parent; break
        titulo = limpar(a.get("title") or a.get_text(" ", strip=True))
        if not titulo:
            h = card.select_one("h2,h3,h4")
            titulo = limpar(h.get_text(" ", strip=True)) if h else ""
        img = card.find("img"); poster = imagem_url(img, BASE) if img else None
        if not titulo and img: titulo = limpar(img.get("alt"))
        if not titulo: titulo = slug.replace("-", " ").title()
        recentes = []
        for ca in card.select('a[href*="/chapter/"]'):
            cu = absoluto(ca.get("href"))
            recentes.append({"capitulo": num_capitulo(cu) or num_capitulo(ca.get_text()), "url": cu})
        generos = [limpar(x.get_text(" ", strip=True)) for x in card.select('a[href*="/genre/"]')]
        tipo = None
        for palavra in ("manga", "manhwa", "manhua", "novel"):
            if palavra in limpar(card.get_text(" ", strip=True)).lower(): tipo = palavra; break
        item = {"slug": slug, "titulo": titulo, "url": url, "tipo": tipo,
                "poster": poster, "recentes": recentes, "generos": [g for g in generos if g]}
        atual = resultado.get(slug)
        if not atual or (not atual.get("poster") and poster): resultado[slug] = item
    return resultado

def url_catalogo(p): return f"{BASE}/comics?page={p}"
def total_paginas(soup):
    nums = []
    if not soup: return 1
    for a in soup.select('a[href*="page="]'):
        try: nums.append(int(parse_qs(urlparse(a["href"]).query).get("page", ["1"])[0]))
        except: pass
    return max(nums) if nums else 1

def coletar_catalogo(fonte, max_paginas):
    if CATALOGO_FILE.exists():
        try:
            salvo = json.loads(CATALOGO_FILE.read_text())
            catalogo, inicio = salvo.get("catalogo", {}), salvo.get("proxima_pagina", 1)
            print(f"[catálogo] a retomar: {len(catalogo)} itens, da pagina {inicio}", file=sys.stderr)
        except: catalogo, inicio = {}, 1
    else: catalogo, inicio = {}, 1
    primeira = fonte.soup(url_catalogo(1))
    if not primeira: sys.exit("Nao abri /comics?page=1")
    total = min(total_paginas(primeira), max_paginas) if max_paginas else total_paginas(primeira)
    for n in range(inicio, total + 1):
        s = primeira if n == 1 else fonte.soup(url_catalogo(n))
        if s is None:
            CATALOGO_FILE.write_text(json.dumps({"catalogo": catalogo, "proxima_pagina": n}, ensure_ascii=False), encoding="utf-8")
            print(f"[catálogo] FALHOU na pagina {n}. Guardado.", file=sys.stderr); sys.exit(2)
        cards = extrair_cards(s)
        catalogo.update({k: v for k, v in cards.items() if k not in catalogo})
        print(f"[catálogo] pagina {n}/{total}: {len(cards)} itens; total {len(catalogo)}", file=sys.stderr)
        CATALOGO_FILE.write_text(json.dumps({"catalogo": catalogo, "proxima_pagina": n + 1}, ensure_ascii=False), encoding="utf-8")
    return catalogo

def parse_detalhe(soup, manga):
    info = {"titulo": manga["titulo"], "poster": manga.get("poster"), "descricao": None, "generos": [], "capitulos": []}
    if not soup: return info
    h1 = soup.find("h1")
    if h1: info["titulo"] = limpar(h1.get_text(" ", strip=True)) or info["titulo"]
    meta_img = soup.find("meta", property="og:image")
    if meta_img and meta_img.get("content"): info["poster"] = absoluto(meta_img["content"])
    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", property="og:description")
    if meta_desc: info["descricao"] = limpar(meta_desc.get("content"))
    for a in soup.select('a[href*="/genre/"]'):
        nome = limpar(a.get_text(" ", strip=True))
        if nome and nome not in info["generos"]: info["generos"].append(nome)
    vistos = set()
    for a in soup.select('a[href*="/chapter/"]'):
        url = absoluto(a.get("href"), manga["url"])
        if not url or url in vistos: continue
        vistos.add(url)
        numero, titulo = separar_capitulo(a.get_text(" ", strip=True), url)
        info["capitulos"].append({"capitulo": numero, "titulo": titulo, "url": url})
    try: info["capitulos"].sort(key=lambda c: float(c["capitulo"] or 0), reverse=True)
    except: pass
    return info

# ---------------- CORRIGIDO 404 ----------------
class LeitorPlaywright:
    def __init__(self, headless=True):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=headless)
        self.ctx = self.browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            viewport={"width": 412, "height": 915}, locale="pt-BR")
    def fechar(self):
        try: self.browser.close()
        except: pass
        try: self._pw.stop()
        except: pass
    def _ler_imagens(self, page):
        return page.evaluate("""() => {
            const out = [], v = new Set();
            const apanha = (lista) => lista.forEach(img => {
                const s = img.currentSrc || img.src || img.getAttribute('data-src') || '';
                if (s.includes('cdn.leituramanga.net') && !s.includes('cover-') && !s.includes('logo') && !v.has(s)) { v.add(s); out.push(s); }
            });
            apanha(document.querySelectorAll('#chapter-image-list img'));
            if (!out.length) apanha(document.querySelectorAll('img'));
            return out;
        }""")
    def _extrair_uma_vez(self, page, url):
        # Devolve (paginas, status, erro)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        status = resp.status if resp else 0
        if status in (404, 410):
            return [], status, "404"
        if "404 - Página não encontrada" in page.title():
            return [], 404, "404"
        try:
            page.wait_for_selector("#chapter-image-list img", timeout=30000)
        except Exception:
            return [], status, "sem-lista"
        for _ in range(30):
            page.evaluate("window.scrollBy(0, window.innerHeight)")
            page.wait_for_timeout(350)
            if page.evaluate("window.innerHeight + window.scrollY >= document.body.scrollHeight - 500"):
                break
        page.wait_for_timeout(1200)
        imgs1 = self._ler_imagens(page)
        page.wait_for_timeout(800)
        imgs2 = self._ler_imagens(page)
        if len(imgs1) != len(imgs2):
            print(f"    [playwright] contagem instavel {len(imgs1)} -> {len(imgs2)}, a usar a maior", file=sys.stderr)
        imgs = imgs1 if len(imgs1) >= len(imgs2) else imgs2
        try:
            esperado = page.evaluate("""() => {
                const m = document.body.innerText.match(/(\\d+)\\s*páginas/);
                return m ? parseInt(m[1]) : null;
            }""")
            if esperado is not None and len(imgs) != esperado:
                print(f"    [playwright] AVISO: contei {len(imgs)}, site diz {esperado}", file=sys.stderr)
        except Exception:
            pass
        return [{"page": i + 1, "url": u} for i, u in enumerate(imgs)], status, None
    def extrair_capitulo(self, url, tentativas=3):
        print(f"    [playwright] {url}", file=sys.stderr)
        for t in range(1, tentativas + 1):
            page = self.ctx.new_page()
            try:
                paginas, status, erro = self._extrair_uma_vez(page, url)
                if erro == "404":
                    print(f"    [playwright] 404 - capitulo nao existe, nao tentar de novo", file=sys.stderr)
                    return [], "404"
                if paginas:
                    return paginas, None
                print(f"    [playwright] 0 paginas (status {status}, erro {erro}), tentativa {t}/{tentativas}", file=sys.stderr)
            except Exception as e:
                print(f"    [playwright] ERRO {url}: {e} (tentativa {t}/{tentativas})", file=sys.stderr)
            finally:
                try: page.close()
                except: pass
            if t < tentativas:
                time.sleep(3 * t)
        return [], "falhou-3x"

def carregar_existente(path):
    p = Path(path)
    if not p.exists(): return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {m["slug"]: m for m in data.get("mangas", [])}
    except Exception: return {}
def gravar(path, db, compacto=False):
    p = Path(path); tmp = Path(str(p) + ".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":") if compacto else None, indent=None if compacto else 2), encoding="utf-8")
    tmp.replace(p)

def tem_120_suspeito(manga):
    return any(c.get("total_paginas") == 120 for c in manga.get("capitulos", []))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default="mangas_db.json")
    ap.add_argument("--paginas", type=int)
    ap.add_argument("--limite-mangas", type=int, default=0)
    ap.add_argument("--limite-capitulos", type=int, default=0)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--continuar", action="store_true")
    ap.add_argument("--salvar-a-cada", type=int, default=5)
    ap.add_argument("--compacto", action="store_true")
    ap.add_argument("--sem-cache", action="store_true")
    ap.add_argument("--so-catalogo", action="store_true")
    ap.add_argument("--sem-imagens", action="store_true")
    ap.add_argument("--mostrar", action="store_true")
    ap.add_argument("--refazer-120", action="store_true")
    args = ap.parse_args()
    fonte = Fonte(args.delay, not args.sem_cache)
    catalogo = coletar_catalogo(fonte, args.paginas)
    if args.so_catalogo:
        print(f"OK catalogo: {len(catalogo)} mangas em catalogo.json"); return
    lista = list(catalogo.values())
    if args.limite_mangas: lista = lista[:args.limite_mangas]
    existentes = carregar_existente(args.saida) if args.continuar else {}
    feitos = dict(existentes)
    leitor = None
    if not args.sem_imagens:
        leitor = LeitorPlaywright(headless=not args.mostrar)
    try:
        processados = 0
        for i, m in enumerate(lista, 1):
            antigo = existentes.get(m["slug"], {})
            if antigo and antigo.get("capitulos") and any(c.get("paginas") for c in antigo["capitulos"]):
                if not (args.refazer_120 and tem_120_suspeito(antigo)):
                    feitos[m["slug"]] = antigo
                    continue
                print(f"[{i}/{len(lista)}] {m['titulo']} - REFAZER (tinha 120 suspeito)", file=sys.stderr)
            else:
                print(f"[{i}/{len(lista)}] {m['titulo']}", file=sys.stderr)
            s = fonte.soup(m["url"])
            detalhe = parse_detalhe(s, m)
            if not detalhe["capitulos"]: detalhe["capitulos"] = m.get("recentes", [])
            caps = []
            caps_antigos = {c["url"]: c for c in antigo.get("capitulos", [])}
            alvo = detalhe["capitulos"][:args.limite_capitulos] if args.limite_capitulos else detalhe["capitulos"]
            for c in alvo:
                if c["url"] in caps_antigos and caps_antigos[c["url"]].get("paginas") and caps_antigos[c["url"]].get("total_paginas") != 120:
                    caps.append(caps_antigos[c["url"]]); continue
                paginas, erro = [], None
                if leitor:
                    paginas, erro = leitor.extrair_capitulo(c["url"])
                caps.append({"manga": detalhe["titulo"] or m["titulo"], "capitulo": c.get("capitulo"),
                             "titulo": c.get("titulo"), "url": c["url"],
                             "total_paginas": len(paginas), "paginas": paginas, "erro": erro})
                print(f"    capitulo {c.get('capitulo')}: {len(paginas)} paginas erro={erro}", file=sys.stderr)
            usados = {x["url"] for x in caps}
            for old in caps_antigos.values():
                if old.get("url") not in usados: caps.append(old)
            try: caps.sort(key=lambda x: float(x.get("capitulo") or 0))
            except: pass
            feitos[m["slug"]] = {"slug": m["slug"], "titulo": detalhe["titulo"] or m["titulo"],
                "url": m["url"], "tipo": m.get("tipo"), "poster": detalhe["poster"] or m.get("poster"),
                "generos": sorted(set(detalhe.get("generos", []))), "descricao": detalhe.get("descricao"),
                "total_capitulos": len(detalhe["capitulos"]), "capitulos": caps}
            processados += 1
            if processados % max(1, args.salvar_a_cada) == 0:
                gravar(args.saida, {"fonte": BASE, "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
                      "total_mangas": len(feitos), "mangas": list(feitos.values())}, args.compacto)
    except KeyboardInterrupt:
        print("\nInterrompido; a guardar o progresso.", file=sys.stderr)
    finally:
        if leitor: leitor.fechar()
    gravar(args.saida, {"fonte": BASE, "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
          "total_mangas": len(feitos), "mangas": list(feitos.values())}, args.compacto)
    ncap = sum(len(m.get("capitulos", [])) for m in feitos.values())
    npag = sum(c.get("total_paginas", 0) for m in feitos.values() for c in m.get("capitulos", []))
    print(f"\nOK: {args.saida} | {len(feitos)} mangas | {ncap} capitulos | {npag} paginas")

if __name__ == "__main__":
    main()

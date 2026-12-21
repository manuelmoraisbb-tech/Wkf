#!/usr/bin/env python3
"""
Gera uma base de dados JSON organizada (mangás > descrição > capítulos > páginas)
a partir de https://mangalivre.blog

Dependências:
    pip install requests beautifulsoup4

Exemplos:
    # catálogo (títulos, posters, tipo, capítulos recentes)
    python gerar_db_mangas.py

    # + página de cada mangá (descrição, géneros, lista de capítulos)
    python gerar_db_mangas.py --detalhes

    # + imagens de cada capítulo (1 pedido por capítulo!)
    python gerar_db_mangas.py --detalhes --imagens --limite-mangas 5 --limite-capitulos 10

    # TUDO (todos os mangás, todos os capítulos, todas as imagens) — pode demorar horas;
    # se parar, volte a correr o mesmo comando e ele retoma:
    python gerar_db_mangas.py --detalhes --imagens --continuar --sem-cache --compacto

    # testar sem rede com snapshots MHTML guardados do browser
    python gerar_db_mangas.py --offline mg.zip bl.zip --imagens

Estrutura do JSON de saída:
{
  "fonte": "...", "gerado_em": "...", "total_mangas": N,
  "generos": [ {"slug","nome","url","total_site"} ],
  "mangas": [
    {
      "slug", "titulo", "url", "tipo", "poster",
      "generos": ["Ação", ...],
      "descricao": "...",
      "total_capitulos": N,
      "capitulos": [
        {
          "manga": "Blue Lock",
          "capitulo": "160",
          "titulo": null,            (só preenchido quando o capítulo tem título)
          "url": "https://mangalivre.blog/capitulo/blue-lock-capitulo-160/",
          "total_paginas": 21,
          "paginas": [ {"page": 1, "url": "https://.../page-001-xxxx.webp"}, ... ]
        }
      ]
    }
  ]
}

Estado dos seletores:
  * Validados com snapshots reais: catálogo, lista de géneros, PÁGINA DO MANGÁ
    (título, capa, descrição, tags, lista completa de capítulos) e PÁGINA DO CAPÍTULO.
  * Se a lista de capítulos do mangá vier vazia, o script percorre os capítulos
    pelo botão "Capítulo Anterior", partindo do mais recente.
"""
import argparse
import email
import hashlib
import json
import re
import sys
import time
import zipfile
from email import policy
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://mangalivre.blog"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Referer": BASE + "/",
}
CACHE_DIR = Path(".cache_mangas")


# ==========================================================================
# Obtenção de HTML (online com cache em disco, ou offline via snapshots MHTML)
# ==========================================================================
class Fonte:
    def __init__(self, delay=1.0, offline=None, cache=True):
        self.cache = cache
        self.delay = delay
        self.sess = requests.Session()
        self.sess.headers.update(HEADERS)
        self.offline = {}
        if offline:
            for caminho in offline:
                self._carregar_offline(Path(caminho))
            print(f"[offline] {len(self.offline)} páginas carregadas", file=sys.stderr)
        elif cache:
            CACHE_DIR.mkdir(exist_ok=True)

    def _carregar_offline(self, caminho):
        blobs = []
        if caminho.suffix == ".zip":
            with zipfile.ZipFile(caminho) as z:
                blobs = [z.read(n) for n in z.namelist() if not n.endswith("/")]
        elif caminho.is_dir():
            blobs = [p.read_bytes() for p in caminho.glob("*") if p.is_file()]
        else:
            blobs = [caminho.read_bytes()]
        for b in blobs:
            msg = email.message_from_bytes(b, policy=policy.default)
            url = msg.get("Snapshot-Content-Location")
            for parte in msg.walk():
                if parte.get_content_type() == "text/html" and url:
                    bruto = parte.get_payload(decode=True) or b""
                    self.offline[self._norm(url)] = bruto.decode("utf-8", "replace")
                    break

    @staticmethod
    def _norm(url):
        return url.split("#")[0]

    def html(self, url):
        url = self._norm(url)
        if self.offline:
            return self.offline.get(url) or self.offline.get(url.split("?")[0])
        cache = CACHE_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
        if self.cache and cache.exists():
            return cache.read_text(encoding="utf-8")
        for tentativa in range(3):
            try:
                r = self.sess.get(url, timeout=30)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                r.encoding = "utf-8"
                if self.cache:
                    cache.write_text(r.text, encoding="utf-8")
                time.sleep(self.delay)
                return r.text
            except requests.RequestException as e:
                print(f"  ! {url} ({e}) tentativa {tentativa + 1}", file=sys.stderr)
                time.sleep(2 * (tentativa + 1))
        return None

    def soup(self, url):
        h = self.html(url)
        return BeautifulSoup(h, "html.parser") if h else None


# ==========================================================================
# Utilitários
# ==========================================================================
def slug_de(url, prefixo):
    m = re.search(rf"/{prefixo}/([^/?#]+)", url)
    return m.group(1) if m else None


def limpar(txt):
    return re.sub(r"\s+", " ", txt or "").strip()


def num_capitulo(texto_ou_url):
    """'.../blue-lock-capitulo-18-1/' -> '18.1' ; 'Cap. 25' -> '25'."""
    m = re.search(r"cap(?:[ií]tulo)?[\s._-]*([0-9]+(?:[.,-][0-9]+)?)", texto_ou_url, re.I)
    return m.group(1).replace(",", ".").replace("-", ".") if m else None


def chave_num(c):
    try:
        return float(c.get("capitulo") or c.get("numero") or 0)
    except ValueError:
        return 0.0


def img_url(tag, base):
    """URL real de uma <img> (lida com lazy-load)."""
    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        v = tag.get(attr)
        if v and not v.startswith("data:"):
            return urljoin(base, v.strip())
    srcset = tag.get("srcset") or tag.get("data-srcset")
    if srcset:
        return urljoin(base, srcset.split(",")[-1].strip().split(" ")[0])
    return None


def poster_valido(url):
    """Descarta a imagem de substituição (mangá sem capa)."""
    return None if not url or "no-cover" in url else url


# ==========================================================================
# Catálogo  /manga/page/N/  (validado)
# ==========================================================================
def parse_cards(soup):
    mangas = []
    for art in soup.select("article.home-manga-card"):
        a = art.select_one("a.home-manga-cover") or art.find("a", href=True)
        slug = slug_de(a["href"], "manga") if a else None
        if not slug:
            continue
        img = art.select_one("img")
        titulo = limpar((art.select_one("h3") or art).get_text()) or (img.get("alt") if img else slug)
        badge = art.select_one(".home-type-badge")
        tipo = re.sub(r"[^\w]+", " ", badge.get_text()).strip().lower() if badge else None
        recentes = []
        for ca in art.select(".home-card-chapters a[href]"):
            recentes.append({
                "capitulo": num_capitulo(ca["href"]) or num_capitulo(ca.get_text()),
                "url": ca["href"],
            })
        mangas.append({
            "slug": slug, "titulo": titulo, "url": a["href"], "tipo": tipo,
            "poster": poster_valido(img_url(img, BASE) if img else None),
            "recentes": recentes,
        })
    return mangas


def total_paginas(soup):
    nums = [int(x.get_text(strip=True))
            for x in soup.select(".manga-archive-pagination .page-numbers")
            if x.get_text(strip=True).isdigit()]
    return max(nums) if nums else 1


def url_catalogo(n, ordem):
    return f"{BASE}/manga/?ordem={ordem}" if n == 1 else f"{BASE}/manga/page/{n}/?ordem={ordem}"


def coletar_catalogo(fonte, max_paginas, ordem):
    mangas = {}
    s = fonte.soup(url_catalogo(1, ordem))
    if not s:
        sys.exit("Não consegui abrir o catálogo.")
    total = min(total_paginas(s), max_paginas) if max_paginas else total_paginas(s)
    print(f"[catálogo] {total} páginas", file=sys.stderr)
    for n in range(1, total + 1):
        sp = s if n == 1 else fonte.soup(url_catalogo(n, ordem))
        if not sp:
            print(f"  página {n}: indisponível", file=sys.stderr)
            continue
        cards = parse_cards(sp)
        for m in cards:
            mangas.setdefault(m["slug"], m)
        print(f"  página {n}/{total}: {len(cards)} mangás (acum. {len(mangas)})", file=sys.stderr)
    return mangas


# ==========================================================================
# Géneros  /genre/<slug>/  (lista validada)
# ==========================================================================
def coletar_generos(soup_home):
    generos = {}
    if not soup_home:
        return generos
    for a in soup_home.find_all("a", href=re.compile(r"/genre/[^/]+/?$")):
        slug = slug_de(a["href"], "genre")
        m = re.match(r"^(.*?)(\d+)$", limpar(a.get_text()))
        nome, total = (limpar(m.group(1)), int(m.group(2))) if m else (limpar(a.get_text()), None)
        if nome and slug not in generos:
            generos[slug] = {"slug": slug, "nome": nome, "url": a["href"], "total_site": total}
    return generos


def mapear_generos_por_listagem(fonte, generos, max_paginas=60):
    """slug_do_mangá -> [nomes de género], percorrendo /genre/<slug>/page/N/."""
    mapa = {}
    for g in generos.values():
        n = 1
        while n <= max_paginas:
            url = g["url"] if n == 1 else f"{g['url'].rstrip('/')}/page/{n}/"
            s = fonte.soup(url)
            cards = parse_cards(s) if s else []
            if not cards:
                break
            for c in cards:
                mapa.setdefault(c["slug"], set()).add(g["nome"])
            if n >= total_paginas(s):
                break
            n += 1
        print(f"  género {g['nome']}: {n} pág.", file=sys.stderr)
    return {k: sorted(v) for k, v in mapa.items()}


# ==========================================================================
# Página do mangá  /manga/<slug>/  (validado: Blue Lock e Tsukaenai...)
# Todos os capítulos vêm no HTML (a paginação é só visual, "is-page-hidden").
# ==========================================================================
def separar_titulo_capitulo(texto):
    """'Capítulo 9: MISSÃO SOLO' -> ('9', 'MISSÃO SOLO'); 'Capítulo 370.2' -> ('370.2', None)."""
    texto = limpar(texto)
    num = num_capitulo(texto)
    m = re.match(r"^cap[ií]tulo\s*[0-9]+(?:[.,][0-9]+)?\s*[:\-–—]?\s*(.*)$", texto, re.I)
    titulo = limpar(m.group(1)) if m and m.group(1) else None
    # o site repete "Capítulo N" como título em alguns mangás -> não é um título real
    if titulo and re.fullmatch(r"(?:cap[ií]tulo|cap\.?|ch\.?)\s*[0-9]+(?:[.,][0-9]+)?", titulo, re.I):
        titulo = None
    return num, titulo


def parse_detalhe(soup, slug):
    info = {"titulo": None, "poster": None, "descricao": None, "generos": [], "capitulos": []}

    t = soup.select_one("h1.manga-title")
    if t:
        info["titulo"] = limpar(t.get_text(" ")) or None

    img = soup.select_one("img.manga-cover-image")
    if img:
        info["poster"] = poster_valido(img_url(img, BASE))

    sin = soup.select_one(".synopsis-content") or soup.select_one(".manga-synopsis")
    if sin:
        txt = limpar(sin.get_text(" "))
        info["descricao"] = re.sub(r"^Sinopse\s*", "", txt) or None
    if not info["descricao"]:
        meta = (soup.find("meta", attrs={"property": "og:description"})
                or soup.find("meta", attrs={"name": "description"}))
        if meta and meta.get("content"):
            info["descricao"] = limpar(meta["content"])

    # Tags: o site mistura nomes (PT/EN) com IDs numéricos internos -> descarta os números
    for tag in soup.select(".manga-tags .manga-tag"):
        n = limpar(tag.get_text())
        if n and not n.isdigit() and n not in info["generos"]:
            info["generos"].append(n)

    vistos = set()
    for li in soup.select("li.chapter-item"):
        a = li.select_one("a.chapter-link") or li.select_one("a[href]")
        if not a or a["href"] in vistos:
            continue
        vistos.add(a["href"])
        num, titulo = separar_titulo_capitulo(a.get_text(" "))
        info["capitulos"].append({
            "capitulo": num or num_capitulo(a["href"]),
            "titulo": titulo,
            "url": a["href"],
        })
    return info


# ==========================================================================
# Página do capítulo  (validado com Blue Lock cap. 133)
# ==========================================================================
def parse_capitulo(soup, url):
    h1 = soup.select_one("h1.manga-title")
    manga_titulo = capitulo = manga_url = titulo_cap = None
    if h1:
        a = h1.find("a", href=True)
        if a:
            manga_url = a["href"]
            manga_titulo = limpar(a.get_text())
        capitulo, titulo_cap = separar_titulo_capitulo(
            h1.get_text(" ").split("/")[-1] if "/" in h1.get_text() else h1.get_text(" "))
    capitulo = capitulo or num_capitulo(url)

    paginas, vistos = [], set()
    imgs = soup.select(".chapter-images img.chapter-image") or soup.select("img.chapter-image")
    for i, img in enumerate(imgs, 1):
        u = img_url(img, url)
        if not u or u in vistos:
            continue
        vistos.add(u)
        m = re.search(r"P[áa]gina\s*(\d+)", img.get("alt") or "", re.I) \
            or re.search(r"page-0*(\d+)", u)
        paginas.append({"page": int(m.group(1)) if m else i, "url": u})
    paginas.sort(key=lambda p: p["page"])

    ant = soup.select_one("a.prev-chapter[href]")
    return {
        "manga": manga_titulo,
        "manga_url": manga_url,
        "capitulo": capitulo,
        "titulo": titulo_cap,
        "url": url,
        "paginas": paginas,
        "anterior": ant["href"] if ant else None,
    }


def montar_capitulo(dados, titulo_manga, titulo_cap=None):
    """Formato final de cada capítulo no JSON."""
    return {
        "manga": dados.get("manga") or titulo_manga,
        "capitulo": dados["capitulo"],
        "titulo": titulo_cap or dados.get("titulo"),
        "url": dados["url"],
        "total_paginas": len(dados["paginas"]),
        "paginas": dados["paginas"],
    }


def capitulo_sem_paginas(c, titulo_manga):
    return {"manga": titulo_manga, "capitulo": c["capitulo"], "titulo": c.get("titulo"),
            "url": c["url"], "total_paginas": 0, "paginas": []}


class Parar(Exception):
    """Tempo máximo (--tempo-max) atingido: grava o que há e termina."""


def coletar_capitulos(fonte, m, conhecidos, completo, limite, destino,
                      reutilizar=None, prazo=None):
    """Acrescenta a `destino` os capítulos (mais recentes primeiro) já com páginas.

    reutilizar: {url: capítulo} de uma corrida anterior (não volta a pedir).
    prazo: timestamp limite; ao passá-lo levanta Parar (destino fica com o já feito).
    """
    reutilizar = reutilizar or {}
    if completo:  # lista completa vinda da página do mangá
        alvo = sorted(conhecidos, key=chave_num, reverse=True)
        if limite:
            alvo = alvo[:limite]
        for c in alvo:
            if c["url"] in reutilizar:
                destino.append(reutilizar[c["url"]])
                continue
            if prazo and time.time() > prazo:
                raise Parar()
            s = fonte.soup(c["url"])
            if s:
                destino.append(montar_capitulo(parse_capitulo(s, c["url"]), m["titulo"], c.get("titulo")))
            else:
                destino.append(capitulo_sem_paginas(c, m["titulo"]))
            print(f"    cap {c['capitulo']}: {destino[-1]['total_paginas']} páginas", file=sys.stderr)
        return

    # sem lista completa: caminha pelo botão "Capítulo Anterior"
    if not conhecidos:
        return
    url, vistos, feitos = conhecidos[0]["url"], set(), 0
    while url and url not in vistos and (not limite or feitos < limite):
        if prazo and time.time() > prazo:
            raise Parar()
        vistos.add(url)
        s = fonte.soup(url)
        if not s:
            print(f"    ! capítulo indisponível: {url}", file=sys.stderr)
            destino.append(capitulo_sem_paginas(
                {"capitulo": num_capitulo(url), "url": url}, m["titulo"]))
            break
        d = parse_capitulo(s, url)
        destino.append(montar_capitulo(d, m["titulo"]))
        feitos += 1
        print(f"    cap {d['capitulo']}: {len(d['paginas'])} páginas", file=sys.stderr)
        url = d["anterior"]


# ==========================================================================
# Continuar / gravar
# ==========================================================================
def carregar_existente(caminho):
    p = Path(caminho)
    if not p.exists():
        print(f"[continuar] {caminho} não existe: começa do zero", file=sys.stderr)
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"Não consegui ler {caminho} para continuar ({e}). Apague-o ou corrija-o.")
    mangas = {m["slug"]: m for m in d.get("mangas", [])}
    print(f"[continuar] {len(mangas)} mangás já existentes em {caminho}", file=sys.stderr)
    return mangas


def gravar(caminho, db, compacto=False):
    tmp = Path(str(caminho) + ".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=None if compacto else 2,
                              separators=(",", ":") if compacto else None),
                   encoding="utf-8")
    tmp.replace(caminho)  # troca atómica: nunca deixa o JSON a meio


def ja_completo(ex, m, args):
    """O mangá já guardado está completo e sem capítulos novos no site?"""
    caps = ex.get("capitulos", [])
    urls = {c["url"] for c in caps}
    if any(c["url"] not in urls for c in m["recentes"]):
        return False  # há capítulo novo
    if ex.get("total_capitulos") != len(caps):
        return False
    if args.imagens and any(not c.get("paginas") for c in caps):
        return False
    if args.detalhes and not ex.get("descricao") and not ex.get("generos"):
        return False  # foi guardado sem página de detalhe
    return True


# ==========================================================================
# Principal
# ==========================================================================
def main():
    ap = argparse.ArgumentParser(description="Gera base JSON de mangás")
    ap.add_argument("--saida", default="mangas_db.json")
    ap.add_argument("--paginas", type=int, help="máx. de páginas do catálogo")
    ap.add_argument("--ordem", default="recentes", choices=["recentes", "popular"])
    ap.add_argument("--detalhes", action="store_true",
                    help="abrir a página de cada mangá (descrição, géneros, TODOS os capítulos)")
    ap.add_argument("--generos-por-listagem", action="store_true",
                    help="obter géneros de cada mangá via /genre/<slug>/ (não exige --detalhes)")
    ap.add_argument("--imagens", action="store_true",
                    help="abrir cada capítulo e recolher os links das páginas")
    ap.add_argument("--limite-mangas", type=int)
    ap.add_argument("--limite-capitulos", type=int, help="máx. de capítulos por mangá (mais recentes)")
    ap.add_argument("--delay", type=float, default=1.0, help="segundos entre pedidos")
    ap.add_argument("--continuar", action="store_true",
                    help="retoma a partir do JSON existente (salta o completo, reaproveita capítulos já feitos)")
    ap.add_argument("--tempo-max", type=float, metavar="MIN",
                    help="pára de forma limpa após MIN minutos (use com --continuar)")
    ap.add_argument("--salvar-a-cada", type=int, default=5, metavar="N",
                    help="grava o JSON a cada N mangás processados (padrão 5)")
    ap.add_argument("--compacto", action="store_true", help="JSON sem indentação (ficheiro bem menor)")
    ap.add_argument("--sem-cache", action="store_true",
                    help="não guarda o HTML em disco (recomendado para corridas completas)")
    ap.add_argument("--offline", nargs="+", help="zip(s)/pasta(s) com snapshots MHTML (teste)")
    args = ap.parse_args()

    fonte = Fonte(delay=args.delay, offline=args.offline, cache=not args.sem_cache)
    catalogo = coletar_catalogo(fonte, args.paginas, args.ordem)
    generos = coletar_generos(fonte.soup(BASE + "/"))
    print(f"[géneros] {len(generos)} encontrados", file=sys.stderr)

    lista = list(catalogo.values())
    if args.limite_mangas:
        lista = lista[:args.limite_mangas]

    mapa_generos = mapear_generos_por_listagem(fonte, generos) if args.generos_por_listagem else {}
    existentes = carregar_existente(args.saida) if args.continuar else {}
    prazo = time.time() + args.tempo_max * 60 if args.tempo_max else None
    feitos = {}  # slug -> entrada (ordem do catálogo)

    def montar_db():
        resto = [e for sl, e in existentes.items() if sl not in feitos]
        mangas = list(feitos.values()) + resto
        return {
            "fonte": BASE,
            "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "total_mangas": len(mangas),
            "generos": sorted(generos.values(), key=lambda g: g["nome"].lower()),
            "mangas": mangas,
        }

    parou, processados = False, 0
    try:
        for i, m in enumerate(lista, 1):
            if prazo and time.time() > prazo:
                parou = True
                break
            ex = existentes.get(m["slug"])
            if ex and ja_completo(ex, m, args):
                feitos[m["slug"]] = ex
                print(f"[{i}/{len(lista)}] {ex['titulo']} — já completo, salta", file=sys.stderr)
                continue

            descricao, nomes_generos = None, list(mapa_generos.get(m["slug"], []))
            titulo_final, poster_final = m["titulo"], m["poster"]
            conhecidos, completo = list(m["recentes"]), False
            if ex:  # não perder o que já se sabia
                descricao = ex.get("descricao")
                nomes_generos = sorted(set(nomes_generos) | set(ex.get("generos", [])))

            if args.detalhes:
                s = fonte.soup(m["url"])
                if s:
                    d = parse_detalhe(s, m["slug"])
                    descricao = d["descricao"] or descricao
                    titulo_final = d["titulo"] or titulo_final
                    poster_final = d["poster"] or poster_final
                    nomes_generos = sorted(set(nomes_generos) | set(d["generos"]))
                    if d["capitulos"]:
                        conhecidos, completo = d["capitulos"], True

            reutilizar = {c["url"]: c for c in (ex or {}).get("capitulos", []) if c.get("paginas")}
            capitulos = []
            if args.imagens:
                try:
                    coletar_capitulos(fonte, {**m, "titulo": titulo_final}, conhecidos, completo,
                                      args.limite_capitulos, capitulos, reutilizar, prazo)
                except Parar:
                    parou = True
            else:
                capitulos = [capitulo_sem_paginas(c, titulo_final) for c in conhecidos]
                if args.limite_capitulos:
                    capitulos = sorted(capitulos, key=chave_num, reverse=True)[:args.limite_capitulos]
            if ex:  # nunca perder capítulos já guardados (retoma, tempo-max, limites)
                vistos = {c["url"] for c in capitulos}
                capitulos += [c for c in ex.get("capitulos", []) if c["url"] not in vistos]
            capitulos.sort(key=chave_num)  # ordem crescente no JSON

            feitos[m["slug"]] = {
                "slug": m["slug"],
                "titulo": titulo_final,
                "url": m["url"],
                "tipo": m["tipo"],
                "poster": poster_final,
                "generos": nomes_generos,
                "descricao": descricao,
                "total_capitulos": len(conhecidos) if completo else len(capitulos),
                "capitulos": capitulos,
            }
            processados += 1
            print(f"[{i}/{len(lista)}] {titulo_final} — {len(capitulos)}/"
                  f"{feitos[m['slug']]['total_capitulos']} cap.", file=sys.stderr)
            if parou:
                break
            if processados % args.salvar_a_cada == 0:
                gravar(args.saida, montar_db(), args.compacto)
    except KeyboardInterrupt:
        print("\nInterrompido: a gravar o que já foi recolhido…", file=sys.stderr)
        parou = True

    if parou and prazo and time.time() > prazo:
        print("Tempo máximo atingido: a gravar. Volte a correr com --continuar.", file=sys.stderr)
    db = montar_db()
    gravar(args.saida, db, args.compacto)
    n_caps = sum(len(m["capitulos"]) for m in db["mangas"])
    n_pags = sum(c["total_paginas"] for m in db["mangas"] for c in m["capitulos"])
    print(f"\nOK -> {args.saida}: {db['total_mangas']} mangás, {n_caps} capítulos, {n_pags} páginas"
          + ("  [INCOMPLETO: use --continuar]" if parou else ""), file=sys.stderr)


if __name__ == "__main__":
    main()

import os, csv, time, math, requests, datetime, re

SEARCH_TERM = "letramento"
LANG = "pt"
PER_PAGE = 200
OUT_CSV = "planilha_final.csv"
REMOVED_CSV = "openalex_letramento_pt_removed.csv"
SLEEP_BETWEEN = 1.0
TIMEOUT = 30

FILTER_CLAUSE = f'title_and_abstract.search:"{SEARCH_TERM}",language:{LANG}'

HEADER = [
    "id","title","abstract","abstract_length","abstract_truncated",
    "year","year_source","publication_year_raw","publication_date","biblio_year",
    "citations_count","doi","venue","is_oa","url","year_suspect","suspect_reason"
]
REMOVED_HEADER = ["id","reason","title","publication_year_raw","publication_date","biblio_year","url"]

YEAR_MIN, YEAR_MAX = 1900, datetime.date.today().year
MAX_ABS_CHARS = 4000  # ajustar se quiser maior/menor

def get_json(url):
    for _ in range(5):
        try:
            r = requests.get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(5); continue
        except Exception:
            time.sleep(5)
    raise RuntimeError("Falha após múltiplas tentativas.")

def parse_year_from_date(date_str):
    if not date_str:
        return None
    m = re.match(r"^(\d{4})", str(date_str))
    if not m:
        return None
    y = int(m.group(1))
    return y if YEAR_MIN <= y <= YEAR_MAX else None

def coerce_year_int(y):
    try:
        yi = int(y)
        return yi if YEAR_MIN <= yi <= YEAR_MAX else None
    except:
        return None

def choose_year(work):
    pub_date = work.get("publication_date")
    biblio_year = (work.get("biblio") or {}).get("year")
    pub_year = work.get("publication_year")

    y_date = parse_year_from_date(pub_date)
    y_biblio = coerce_year_int(biblio_year)
    y_pub = coerce_year_int(pub_year)

    for y, src in ((y_date, "publication_date"),
                   (y_biblio, "biblio.year"),
                   (y_pub, "publication_year")):
        if y is not None:
            return y, src
    return None, None

def reconstruct_abstract_raw(work):
    """Tenta pegar o abstract cru (sem limpar), de onde estiver."""
    # 1) campo 'abstract' (quando existir)
    abs_text = work.get("abstract")
    if abs_text:
        return str(abs_text)

    # 2) 'abstract_inverted_index'
    inv = work.get("abstract_inverted_index")
    if isinstance(inv, dict) and inv:
        max_pos = max((max(v) for v in inv.values() if v), default=-1)
        if max_pos >= 0:
            tokens = [""] * (max_pos + 1)
            for word, positions in inv.items():
                for p in positions:
                    if 0 <= p < len(tokens):
                        tokens[p] = word
            return " ".join([t for t in tokens if t])

    # 3) 'abstracts' (lista de dicionários)
    abstracts = work.get("abstracts")
    if isinstance(abstracts, list):
        for a in abstracts:
            if isinstance(a, dict) and a.get("text"):
                return str(a["text"])

    return ""

def clean_abstract(text):
    """Normaliza o abstract:
       - remove soft hyphen
       - des-hifeniza quebras de linha (palavra- \n continuação)
       - remove quebras de linha restantes
       - compacta espaços
       - trunca e sinaliza se necessário
    """
    if not text:
        return "", 0, False

    # remove soft hyphen (SHY)
    text = text.replace("\u00AD", "")

    # normaliza \r\n -> \n
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # des-hifeniza quebras em fim de linha: "palavra-\ncontinuacao" (inclui vários tipos de hífen)
    text = re.sub(r"(\w)[\-\u2010\u2011\u2012\u2013\u2014]\s*\n\s*(\w)", r"\1\2", text)

    # remove quebras de linha restantes -> espaço
    text = text.replace("\n", " ")

    # compacta espaços
    text = re.sub(r"\s+", " ", text).strip()

    # truncamento opcional
    truncated = False
    if len(text) > MAX_ABS_CHARS:
        text = text[:MAX_ABS_CHARS].rstrip()
        truncated = True

    return text, len(text), truncated

def fetch_openalex(filter_clause, per_page=200):
    count_url = (
        "https://api.openalex.org/works?"
        f"filter={requests.utils.quote(filter_clause)}&per-page=1"
    )
    meta = get_json(count_url).get("meta", {})
    total = meta.get("count", 0)
    total_pages = math.ceil(total / per_page)
    print(f"Filtro: {filter_clause}")
    print(f"Total encontrado (API): {total} | Páginas: {total_pages}\n")

    # sobrescreve arquivos a cada execução
    f_out = open(OUT_CSV, "w", encoding="utf-8", newline="")
    # QUOTE_ALL para garantir que nenhum campo quebre linha na leitura
    writer = csv.DictWriter(f_out, fieldnames=HEADER, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writeheader()

    f_rm = open(REMOVED_CSV, "w", encoding="utf-8", newline="")
    w_rm = csv.DictWriter(f_rm, fieldnames=REMOVED_HEADER, quoting=csv.QUOTE_ALL, lineterminator="\n")
    w_rm.writeheader()

    cursor = "*"
    page = 0
    saved = 0
    removed_counts = {}
    seen_ids = set()

    try:
        while cursor:
            print(f"Página {page+1}/{total_pages} | Salvos: {saved}")
            url = (
                "https://api.openalex.org/works?"
                f"filter={requests.utils.quote(filter_clause)}"
                f"&per-page={per_page}&cursor={requests.utils.quote(cursor)}"
            )
            data = get_json(url)

            for w in data.get("results", []):
                oid = w.get("id") or ""
                title = (w.get("title") or "").replace("\n", " ").strip()

                raw_abs = reconstruct_abstract_raw(w)
                abstract, abs_len, abs_trunc = clean_abstract(raw_abs)

                # Motivo 1: duplicado
                if oid in seen_ids:
                    reason = "duplicate_id"
                    w_rm.writerow({
                        "id": oid, "reason": reason, "title": title,
                        "publication_year_raw": w.get("publication_year") or "",
                        "publication_date": w.get("publication_date") or "",
                        "biblio_year": (w.get("biblio") or {}).get("year") or "",
                        "url": oid
                    })
                    removed_counts[reason] = removed_counts.get(reason, 0) + 1
                    continue
                seen_ids.add(oid)

                # Motivo 2: título e abstract vazios
                if (not title) and (abs_len == 0):
                    reason = "empty_title_and_abstract"
                    w_rm.writerow({
                        "id": oid, "reason": reason, "title": title,
                        "publication_year_raw": w.get("publication_year") or "",
                        "publication_date": w.get("publication_date") or "",
                        "biblio_year": (w.get("biblio") or {}).get("year") or "",
                        "url": oid
                    })
                    removed_counts[reason] = removed_counts.get(reason, 0) + 1
                    continue

                # Resolver ano e flags
                year, year_src = choose_year(w)
                pub_year_raw = w.get("publication_year")
                pub_date = w.get("publication_date")
                biblio_year = (w.get("biblio") or {}).get("year")

                suspect = False
                reasons = []
                if year is None:
                    suspect = True; reasons.append("sem_ano_resolvido")
                else:
                    if year < 1985:
                        suspect = True; reasons.append("ano_muito_antigo")
                    try:
                        if isinstance(pub_year_raw, int) and pub_year_raw != year:
                            reasons.append("diverge_publication_year")
                        elif isinstance(pub_year_raw, str) and pub_year_raw.isdigit() and int(pub_year_raw) != year:
                            reasons.append("diverge_publication_year")
                    except:
                        pass

                writer.writerow({
                    "id": oid,
                    "title": title,
                    "abstract": abstract,
                    "abstract_length": abs_len,
                    "abstract_truncated": abs_trunc,
                    "year": year if year is not None else "",
                    "year_source": year_src or "",
                    "publication_year_raw": pub_year_raw or "",
                    "publication_date": pub_date or "",
                    "biblio_year": biblio_year or "",
                    "citations_count": w.get("cited_by_count") or 0,
                    "doi": w.get("doi") or "",
                    "venue": (w.get("host_venue") or {}).get("display_name") or "",
                    "is_oa": (w.get("open_access") or {}).get("is_oa"),
                    "url": oid,
                    "year_suspect": suspect,
                    "suspect_reason": ",".join(reasons)
                })
                saved += 1

            cursor = (data.get("meta") or {}).get("next_cursor")
            page += 1
            time.sleep(SLEEP_BETWEEN)

        print(f"\n✅ Concluído: {saved} linhas únicas salvas em {OUT_CSV}")
        if removed_counts:
            print("🧹 Removidos durante a coleta (ver REMOVED_CSV):")
            for k, v in removed_counts.items():
                print(f"  - {k}: {v}")
        else:
            print("Nenhuma linha removida durante a coleta.")
    finally:
        f_out.close()
        f_rm.close()

fetch_openalex(FILTER_CLAUSE, PER_PAGE)

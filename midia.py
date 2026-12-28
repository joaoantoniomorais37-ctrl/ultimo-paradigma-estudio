import hashlib, json, os, re, time, unicodedata, urllib.request, urllib.parse

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/1.0 (canal de documentario)"}
GENERICO = {"camera", "cameras", "security", "surveillance", "cctv", "hotel",
            "elevator", "building", "city", "street", "night", "dark",
            "water", "tank", "roof", "door", "corridor", "hallway"}
BANIDOS = {"beaton", "portrait", "fashion", "vogue", "model", "actress",
           "actor", "singer", "painting", "drawing", "poster", "logo",
           "map", "stamp", "coin", "flag", "coat", "arms"}

def chamar_gemini(prompt):
    corpo = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 500}
    }).encode()
    for modelo in MODELOS:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + modelo + ":generateContent")
        req = urllib.request.Request(url, data=corpo, headers={
            "Content-Type": "application/json", "x-goog-api-key": CHAVE})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                dados = json.loads(r.read().decode())
            texto = "".join(p.get("text", "") for p in
                            dados["candidates"][0]["content"]["parts"]).strip()
            if texto:
                return texto
        except Exception as e:
            print("Modelo", modelo, "falhou:", e)
    return ""

def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))

def palavras_chave(termo):
    palavras = re.findall(r"[a-z0-9]+", normalizar(termo))
    return [p for p in palavras if len(p) > 3 and p not in GENERICO]

def titulo_serve(titulo, termo):
    t = normalizar(titulo)
    palavras_titulo = set(re.findall(r"[a-z0-9]+", t))
    if palavras_titulo & BANIDOS:
        return False
    frase = normalizar(termo).strip()
    if frase and frase in t:
        return True
    chaves = palavras_chave(termo)
    if len(chaves) >= 2:
        return sum(1 for c in chaves if c in palavras_titulo) >= 2
    return bool(chaves) and chaves[0] in palavras_titulo and "hotel" in palavras_titulo

def buscar_commons(termo):
    params = urllib.parse.urlencode({
        "action": "query", "format": "json",
        "generator": "search", "gsrnamespace": "6", "gsrlimit": "30",
        "gsrsearch": '"' + termo + '" filetype:bitmap',
        "prop": "imageinfo", "iiprop": "url|extmetadata|mime|sha1",
        "iiurlwidth": "1280"
    })
    req = urllib.request.Request(
        "https://commons.wikimedia.org/w/api.php?" + params, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = json.loads(r.read().decode())
    paginas = dados.get("query", {}).get("pages", {}) or {}
    print("Busca", repr(termo), "devolveu", len(paginas), "arquivos")
    achados = []
    for pagina in paginas.values():
        titulo = pagina.get("title", "")
        if not titulo_serve(titulo, termo):
            print("Descartou pelo titulo:", titulo)
            continue
        infos = pagina.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        meta = info.get("extmetadata", {})
        licenca = (meta.get("LicenseShortName", {}) or {}).get("value", "")
        autor = re.sub("<[^>]+>", "", (meta.get("Artist", {}) or {}).get("value", ""))
        endereco = info.get("thumburl") or info.get("url")
        if licenca.startswith(("Public domain", "CC0", "CC BY")) and endereco:
            achados.append({
                "titulo": titulo, "url": endereco, "sha1": info.get("sha1", ""),
                "pagina": info.get("descriptionurl", ""),
                "licenca": licenca, "autor": autor.strip()[:120]
            })
    return achados

def buscar_insistindo(termo):
    for tentativa in range(3):
        try:
            resultados = buscar_commons(termo)
        except Exception as e:
            print("Busca", termo, "tentativa", tentativa + 1, "falhou:", e)
            resultados = []
        if resultados:
            return resultados
        time.sleep(3)
    return []

def main():
    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    resposta = chamar_gemini(
        "Do pacote abaixo, extraia ate 4 termos de busca EM INGLES para achar "
        "fotos reais DO LUGAR do caso no Wikimedia Commons. "
        "REGRA DURA: somente NOMES PROPRIOS completos do lugar, sempre com o "
        "tipo do lugar junto. Exemplo bom: Cecil Hotel. Exemplo proibido: Cecil. "
        "PROIBIDO termo generico: security camera, elevator, dark corridor. "
        "Nada de nome de vitima, nada de nome de pessoa. "
        "Responda SO os termos, um por linha, sem numeracao.\n\n" + pacote[:6000])
    termos = [t.strip(" -*") for t in resposta.splitlines() if t.strip()][:4]
    termos = [t for t in termos if len(t.split()) >= 2 and palavras_chave(t)]
    print("Termos de busca:", termos)

    os.makedirs("saida/midia", exist_ok=True)
    creditos, vistos, impressoes, baixadas = [], set(), set(), 0
    for termo in termos:
        if baixadas >= 6:
            break
        resultados = buscar_insistindo(termo)
        print(termo, "->", len(resultados), "fotos livres e do lugar certo")
        desta_busca = 0
        for item in resultados:
            if baixadas >= 6 or desta_busca >= 3:
                break
            if item["titulo"] in vistos or (item["sha1"] and item["sha1"] in vistos):
                print("Repetida, pulando:", item["titulo"])
                continue
            nome = "foto_%02d.jpg" % (baixadas + 1)
            try:
                req = urllib.request.Request(item["url"], headers=CABECALHO)
                with urllib.request.urlopen(req, timeout=60) as r:
                    dados = r.read()
                if len(dados) < 20000:
                    continue
                impressao = hashlib.md5(dados).hexdigest()
                if impressao in impressoes:
                    print("Mesma foto com outro nome, pulando:", item["titulo"])
                    continue
                with open("saida/midia/" + nome, "wb") as f:
                    f.write(dados)
            except Exception as e:
                print("Download falhou:", item["titulo"], e)
                continue
            vistos.add(item["titulo"])
            if item["sha1"]:
                vistos.add(item["sha1"])
            impressoes.add(impressao)
            baixadas += 1
            desta_busca += 1
            creditos.append(nome + " | " + item["titulo"] + " | licenca: "
                            + item["licenca"] + " | autor: " + item["autor"]
                            + " | fonte: " + item["pagina"])
            print("Baixou", nome, item["titulo"], item["licenca"])

    with open("saida/midia/creditos.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(creditos) if creditos else "NENHUMA IMAGEM REAL LIVRE E RELEVANTE ENCONTRADA")
    if baixadas == 0:
        with open("saida/SEM_MIDIA_REAL.txt", "w", encoding="utf-8") as f:
            f.write("Caso bloqueado: sem foto real livre do lugar. Nao usar foto generica nem IA como se fosse do caso.")
        print("SEM MIDIA REAL: caso bloqueado.")
    print("Total de fotos reais e diferentes do caso:", baixadas)

if __name__ == "__main__":
    main()

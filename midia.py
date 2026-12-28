import json, os, re, unicodedata, urllib.request, urllib.parse

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/1.0 (canal de documentario)"}
GENERICO = {"camera", "cameras", "security", "surveillance", "cctv", "hotel",
            "elevator", "building", "city", "street", "night", "dark",
            "water", "tank", "roof", "door", "corridor", "hallway"}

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

def buscar_commons(termo):
    params = urllib.parse.urlencode({
        "action": "query", "format": "json",
        "generator": "search", "gsrnamespace": "6", "gsrlimit": "20",
        "gsrsearch": termo + " filetype:bitmap",
        "prop": "imageinfo", "iiprop": "url|extmetadata|mime",
        "iiurlwidth": "1280"
    })
    req = urllib.request.Request(
        "https://commons.wikimedia.org/w/api.php?" + params, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = json.loads(r.read().decode())
    chaves = palavras_chave(termo)
    achados = []
    for pagina in (dados.get("query", {}).get("pages", {}) or {}).values():
        titulo = pagina.get("title", "")
        titulo_norm = normalizar(titulo)
        if chaves and not any(c in titulo_norm for c in chaves):
            print("Descartada, titulo nao bate com", termo, ":", titulo)
            continue
        infos = pagina.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        meta = info.get("extmetadata", {})
        licenca = (meta.get("LicenseShortName", {}) or {}).get("value", "")
        autor = re.sub("<[^>]+>", "", (meta.get("Artist", {}) or {}).get("value", ""))
        if licenca.startswith(("Public domain", "CC0", "CC BY")) and info.get("thumburl"):
            achados.append({
                "titulo": titulo, "url": info["thumburl"],
                "pagina": info.get("descriptionurl", ""),
                "licenca": licenca, "autor": autor.strip()[:120]
            })
    return achados

def main():
    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    resposta = chamar_gemini(
        "Do pacote abaixo, extraia ate 4 termos de busca EM INGLES para achar "
        "fotos reais DO CASO no Wikimedia Commons. "
        "REGRA DURA: somente NOMES PROPRIOS do caso: nome do predio, do lugar, "
        "da cidade com o ponto famoso. Exemplo bom: Cecil Hotel Los Angeles. "
        "PROIBIDO termo generico sozinho: security camera, elevator, hotel, "
        "dark corridor, water tank. Nada de nome de vitima. "
        "Responda SO os termos, um por linha, sem numeracao.\n\n" + pacote[:6000])
    termos = [t.strip(" -*") for t in resposta.splitlines() if t.strip()][:4]
    termos = [t for t in termos if palavras_chave(t)]
    print("Termos de busca:", termos)

    os.makedirs("saida/midia", exist_ok=True)
    creditos, vistos, baixadas = [], set(), 0
    for termo in termos:
        if baixadas >= 6:
            break
        try:
            resultados = buscar_commons(termo)
        except Exception as e:
            print("Busca falhou para", termo, e)
            continue
        print(termo, "->", len(resultados), "fotos livres e relevantes")
        desta_busca = 0
        for item in resultados:
            if baixadas >= 6 or desta_busca >= 2:
                break
            if item["titulo"] in vistos:
                continue
            nome = "foto_%02d.jpg" % (baixadas + 1)
            try:
                req = urllib.request.Request(item["url"], headers=CABECALHO)
                with urllib.request.urlopen(req, timeout=60) as r:
                    dados = r.read()
                if len(dados) < 20000:
                    continue
                with open("saida/midia/" + nome, "wb") as f:
                    f.write(dados)
            except Exception as e:
                print("Download falhou:", item["titulo"], e)
                continue
            vistos.add(item["titulo"])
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
    print("Total de fotos reais do caso:", baixadas)

if __name__ == "__main__":
    main()

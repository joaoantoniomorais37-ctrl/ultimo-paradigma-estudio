import json, os, re, urllib.request, urllib.parse

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/1.0 (canal de documentario)"}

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

def buscar_commons(termo):
    params = urllib.parse.urlencode({
        "action": "query", "format": "json",
        "generator": "search", "gsrnamespace": "6", "gsrlimit": "12",
        "gsrsearch": termo + " filetype:bitmap",
        "prop": "imageinfo", "iiprop": "url|extmetadata|mime",
        "iiurlwidth": "1280"
    })
    req = urllib.request.Request(
        "https://commons.wikimedia.org/w/api.php?" + params, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = json.loads(r.read().decode())
    achados = []
    for pagina in (dados.get("query", {}).get("pages", {}) or {}).values():
        infos = pagina.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        meta = info.get("extmetadata", {})
        licenca = (meta.get("LicenseShortName", {}) or {}).get("value", "")
        autor = re.sub("<[^>]+>", "", (meta.get("Artist", {}) or {}).get("value", ""))
        livre = licenca.startswith(("Public domain", "CC0", "CC BY"))
        if livre and info.get("thumburl"):
            achados.append({
                "titulo": pagina.get("title", ""),
                "url": info["thumburl"],
                "pagina": info.get("descriptionurl", ""),
                "licenca": licenca, "autor": autor.strip()[:120]
            })
    return achados

def main():
    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    resposta = chamar_gemini(
        "Do pacote abaixo, extraia ate 4 termos de busca EM INGLES para achar "
        "fotos reais do caso no Wikimedia Commons: nome do lugar, do predio, "
        "da cidade, do objeto famoso. Nada de nome de vitima. "
        "Responda SO os termos, um por linha, sem numeracao.\n\n" + pacote[:6000])
    termos = [t.strip(" -*") for t in resposta.splitlines() if t.strip()][:4]
    print("Termos de busca:", termos)

    os.makedirs("saida/midia", exist_ok=True)
    creditos = []
    baixadas = 0
    for termo in termos:
        if baixadas >= 6:
            break
        try:
            resultados = buscar_commons(termo)
        except Exception as e:
            print("Busca falhou para", termo, e)
            continue
        print(termo, "->", len(resultados), "imagens livres")
        for item in resultados:
            if baixadas >= 6:
                break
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
            baixadas += 1
            creditos.append(nome + " | " + item["titulo"] + " | licenca: "
                            + item["licenca"] + " | autor: " + item["autor"]
                            + " | fonte: " + item["pagina"])
            print("Baixou", nome, item["titulo"], item["licenca"])

    with open("saida/midia/creditos.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(creditos) if creditos else "NENHUMA IMAGEM REAL LIVRE ENCONTRADA")
    if baixadas == 0:
        with open("saida/SEM_MIDIA_REAL.txt", "w", encoding="utf-8") as f:
            f.write("Caso bloqueado: sem foto real livre. Nao usar imagem de IA como se fosse real.")
        print("SEM MIDIA REAL: caso bloqueado.")
    print("Total de fotos reais baixadas:", baixadas)

if __name__ == "__main__":
    main()

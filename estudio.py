import datetime, json, os, re, unicodedata, urllib.error, urllib.request

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]

def chamar_gemini(prompt, limite=4000):
    corpo = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": limite, "temperature": 0.7}
    }).encode()
    ultimo_erro = ""
    for modelo in MODELOS:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + modelo + ":generateContent")
        req = urllib.request.Request(url, data=corpo, headers={
            "Content-Type": "application/json", "x-goog-api-key": CHAVE})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                dados = json.loads(r.read().decode())
            texto = "".join(p.get("text", "") for p in
                            dados["candidates"][0]["content"]["parts"]).strip()
            if texto:
                print("Modelo que respondeu:", modelo)
                return texto
        except urllib.error.HTTPError as e:
            ultimo_erro = str(e.code) + " " + e.read().decode()[:300]
            print("Modelo", modelo, "falhou:", ultimo_erro)
            if e.code in (400, 401, 403):
                raise SystemExit("CHAVE RECUSADA pelo Google. Confere o segredo GEMINI_API_KEY.")
        except Exception as e:
            ultimo_erro = str(e)
            print("Modelo", modelo, "falhou:", e)
    raise SystemExit("Nenhum modelo respondeu. Ultimo erro: " + ultimo_erro)

def normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto).lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", " ", texto).strip()

def extrair_json(texto):
    texto = re.sub(r"```(json)?", "", texto).strip()
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim < 0:
        return None
    try:
        return json.loads(texto[inicio:fim + 1])
    except Exception as e:
        print("JSON da ficha quebrado:", e)
        return None

def validar_ficha(ficha, usados):
    problemas = []
    if not ficha:
        return ["ficha vazia ou ilegivel"]
    for campo in ["caso", "local", "cidade", "pais", "data", "titulo", "texto_capa"]:
        if len(str(ficha.get(campo, "")).strip()) < 3:
            problemas.append("sem " + campo)
    try:
        lat, lon = float(ficha["latitude"]), float(ficha["longitude"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            problemas.append("coordenadas invalidas")
    except Exception:
        problemas.append("sem coordenadas numericas")
    fontes = ficha.get("fontes") or []
    if len([f for f in fontes if len(str(f)) > 8]) < 2:
        problemas.append("menos de 2 fontes")
    if len(str(ficha.get("resumo_fatos", ""))) < 200:
        problemas.append("resumo de fatos curto demais")
    nome = normalizar(ficha.get("caso", ""))
    for usado in usados:
        u = normalizar(usado)
        if nome and u and (nome in u or u in nome):
            problemas.append("caso repetido: " + str(usado))
    genericos = ["camera", "cameras", "hotel misterioso", "casa assombrada",
                 "lugar desconhecido", "cidade desconhecida"]
    if any(g == normalizar(ficha.get("local", "")) for g in genericos):
        problemas.append("local generico")
    return problemas

def pedir_ficha(tema, usados, rejeitados):
    prompt = (
        "Você é o pesquisador documental do canal Último Paradigma. "
        "Escolha UM caso real, famoso e amplamente documentado sobre o tema: "
        + tema + ". "
        "REGRAS DURAS: o caso precisa ter nome próprio, lugar verdadeiro com nome, "
        "cidade, país, data ou período histórico e coordenadas geográficas reais "
        "do lugar. Proibido inventar caso, lugar, data, coordenada, pessoa comum, "
        "empresa, documento ou citação. Se não tiver certeza, escolha outro caso "
        "mais famoso. Diferencie fato comprovado de relato e hipótese no resumo. "
        "Proibido repetir estes casos já usados: " + (", ".join(usados) or "nenhum") + ". "
        "Proibido repetir estes rejeitados agora: " + (", ".join(rejeitados) or "nenhum") + ". "
        "Responda SOMENTE um JSON válido, em português com acentos, com os campos: "
        "caso, nome_alternativo, local, cidade, pais, data, latitude, longitude, "
        "personagens, tema_central, fontes (lista com pelo menos 3 fontes reais e "
        "conferíveis: livro, jornal grande, revista, museu, universidade ou arquivo), "
        "resumo_fatos (pelo menos 250 palavras só com fatos documentados, marcando "
        "o que é relato ou hipótese), contradicoes, titulo (título do vídeo), "
        "texto_capa (máximo 4 palavras), descricao (pronta pro YouTube), "
        "tags (lista com 15), imagens (lista de fotos reais do lugar que existem "
        "em arquivo público, descrevendo cada uma)."
    )
    return extrair_json(chamar_gemini(prompt, 4000))

def escrever_parte(ficha, parte, palavras):
    partes = {
        1: "COLD OPEN e CONTEXTO: comece no elemento mais forte do caso, prendendo "
           "em 30 segundos sem revelar tudo, depois apresente época, lugar e personagens.",
        2: "CRONOLOGIA: conte os acontecimentos documentados em ordem, com datas "
           "somente quando tiver certeza, criando tensão crescente.",
        3: "INVESTIGAÇÃO e CONTRADIÇÕES: documentos, evidências, relatos marcados "
           "como relato, versões divergentes e o que não se encaixa.",
        4: "REVELAÇÕES, CONCLUSÃO e ENCERRAMENTO: o que se sabe, o que continua "
           "desconhecido, hipóteses com sustentação marcadas como hipótese, e feche "
           "com convite discreto para acompanhar o Último Paradigma."
    }
    prompt = (
        "Você é o roteirista do canal Último Paradigma, documentário investigativo "
        "sério, narração calma e grave. Escreva a PARTE " + str(parte) + " de 4 do "
        "roteiro de narração, com cerca de " + str(palavras) + " palavras. "
        + partes[parte] + " "
        "Use SOMENTE os fatos desta ficha, sem inventar detalhe novo: "
        + json.dumps(ficha, ensure_ascii=False) + " "
        "Português do Brasil CORRETO, com todos os acentos: ciência, segurança, "
        "razão, câmera, história. Frases naturais para voz sintetizada, números "
        "por extenso quando forem falados. Sem markdown, sem título, sem instrução "
        "interna, sem repetir o que as outras partes contam. "
        "Responda só com o texto narrado."
    )
    texto = chamar_gemini(prompt, 3000)
    return re.sub(r"\s+", " ", texto).strip()

def main():
    if not CHAVE:
        raise SystemExit("SEM CHAVE. O segredo GEMINI_API_KEY esta vazio.")
    print("Chave encontrada no cofre, tamanho:", len(CHAVE))

    with open("agenda.json", encoding="utf-8") as f:
        agenda = json.load(f)

    pedido = None
    for p in agenda.get("pedidos", []):
        if not p.get("feito"):
            pedido = p
            break
    if not pedido and agenda.get("pedidos"):
        pedido = agenda["pedidos"][-1]
        print("Sem pedido novo: fazendo caso novo do ultimo tema.")
    if not pedido:
        print("Agenda vazia. Robo voltando a dormir.")
        return

    tema = pedido["texto"]
    minutos = int(pedido.get("duracao_minutos", 10))
    minutos = max(6, min(minutos, 12))
    palavras_total = minutos * 135
    usados = agenda.get("temas_ja_usados", [])
    print("Pedido:", tema, "| minutos reais:", minutos,
          "| palavras alvo:", palavras_total)

    ficha, rejeitados = None, []
    for tentativa in range(1, 4):
        print("Pesquisador escolhendo caso, tentativa", tentativa)
        candidata = pedir_ficha(tema, usados, rejeitados)
        problemas = validar_ficha(candidata, usados)
        if not problemas:
            ficha = candidata
            break
        nome = str((candidata or {}).get("caso", "sem nome"))
        print("CASO REJEITADO:", nome, "| motivos:", "; ".join(problemas))
        rejeitados.append(nome)
    if not ficha:
        raise SystemExit("Nenhum caso aprovado em 3 tentativas. "
                         "Nada de video generico: tenta de novo na proxima execucao.")
    print("CASO APROVADO:", ficha["caso"], "|", ficha["local"],
          "|", ficha["cidade"], "|", ficha["data"])

    por_parte = palavras_total // 4
    partes = []
    for i in range(1, 5):
        print("Roteirista escrevendo parte", i, "de 4...")
        parte = escrever_parte(ficha, i, por_parte)
        print("Parte", i, ":", len(parte.split()), "palavras")
        partes.append(parte)
    roteiro = "\n\n".join(partes)
    total_palavras = len(roteiro.split())
    print("Roteiro total:", total_palavras, "palavras, cerca de",
          round(total_palavras / 135, 1), "minutos de narracao")
    if total_palavras < palavras_total * 0.55:
        print("AVISO: roteiro abaixo do alvo, mas acima do minimo de producao.")
    if total_palavras < 700:
        raise SystemExit("Roteiro curto demais (" + str(total_palavras) +
                         " palavras). Producao cancelada sem inventar enchimento.")

    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", roteiro.replace("\n", " "))
              if len(f.strip()) > 3]
    fontes = "\n".join("- " + str(f) for f in ficha.get("fontes", []))
    imagens = "\n".join("- " + str(i) for i in ficha.get("imagens", []))
    tags = ", ".join(str(t) for t in ficha.get("tags", []))

    pacote = (
        "CANAL: " + agenda.get("canal", "Ultimo Paradigma") +
        " (" + agenda.get("arroba", "") + ")\n"
        "PEDIDO: " + tema + "\n"
        "GERADO EM: " + datetime.datetime.now().isoformat() + "\n\n"
        "TITULO:\n" + str(ficha["titulo"]) + "\n\n"
        "TEXTO DA CAPA:\n" + str(ficha["texto_capa"]).upper() + "\n\n"
        "LOCAL:\n" + str(ficha["local"]) + "\n\n"
        "CIDADE:\n" + str(ficha["cidade"]) + "\n\n"
        "PAIS:\n" + str(ficha["pais"]) + "\n\n"
        "DATA:\n" + str(ficha["data"]) + "\n\n"
        "COORDENADAS:\n" + str(ficha["latitude"]) + ", " + str(ficha["longitude"]) + "\n\n"
        "FONTES:\n" + fontes + "\n\n"
        "DESCRICAO:\n" + str(ficha.get("descricao", "")) + "\n\n"
        "TAGS:\n" + tags + "\n\n"
        "ROTEIRO DA NARRACAO:\n" + roteiro + "\n\n"
        "LEGENDAS:\n" + "\n".join(frases) + "\n\n"
        "IMAGENS:\n" + imagens + "\n\n"
        "AVISOS:\nCaso aprovado na validacao: nome, lugar, cidade, data, "
        "coordenadas e fontes presentes. Roteiro com " + str(total_palavras) +
        " palavras. Relatos e hipoteses devem estar marcados no texto. "
        "Foto real continua obrigatoria: sem foto livre do lugar, a montagem bloqueia.\n"
    )

    os.makedirs("saida", exist_ok=True)
    with open("saida/pacote.txt", "w", encoding="utf-8") as f:
        f.write(pacote)
    print("Pacote salvo, tamanho:", len(pacote))

    pedido["feito"] = True
    if ficha["caso"] not in usados:
        usados.append(ficha["caso"])
    agenda["temas_ja_usados"] = usados
    produzidos = agenda.get("casos_produzidos", [])
    produzidos.append({
        "caso": ficha["caso"],
        "nome_alternativo": ficha.get("nome_alternativo", ""),
        "local": ficha["local"], "cidade": ficha["cidade"],
        "pais": ficha["pais"], "data": ficha["data"],
        "personagens": ficha.get("personagens", ""),
        "tema_central": ficha.get("tema_central", ""),
        "produzido_em": datetime.datetime.now().isoformat(),
        "status": "aprovado"
    })
    agenda["casos_produzidos"] = produzidos
    with open("agenda.json", "w", encoding="utf-8") as f:
        json.dump(agenda, f, ensure_ascii=False, indent=2)
    print("PRONTO. Caso registrado na agenda:", ficha["caso"])

if __name__ == "__main__":
    main()

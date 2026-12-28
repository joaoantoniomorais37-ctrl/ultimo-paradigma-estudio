import json, os, urllib.request, urllib.error, datetime

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]

def chamar_gemini(prompt):
    corpo = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 8000}
    }).encode()
    ultimo_erro = ""
    for modelo in MODELOS:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + modelo + ":generateContent")
        req = urllib.request.Request(url, data=corpo, headers={
            "Content-Type": "application/json",
            "x-goog-api-key": CHAVE
        })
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
    raise SystemExit("Nenhum modelo respondeu. Ultimo erro: " + ultimo_erro)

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
        print("Sem pedido novo: refazendo o ultimo com o revisor novo.")
    if not pedido:
        print("Agenda vazia. Robo voltando a dormir.")
        return

    tema = pedido["texto"]
    minutos = pedido.get("duracao_minutos", 28)
    casos = 1 if pedido.get("piloto") else 12
    palavras = minutos * 140
    usados = agenda.get("temas_ja_usados", [])
    print("Pedido:", tema, "| minutos:", minutos, "| palavras alvo:", palavras)

    regras = (
        "REGRAS DE VERDADE, SEM EXCECAO: "
        "1) Somente casos reais, famosos e amplamente documentados, com livro, "
        "jornal grande, revista conhecida ou pagina publica facil de conferir. "
        "2) PROIBIDO inventar: numero de ocorrencia, nome de empresa, nome de "
        "pessoa comum, data exata, documento oficial ou citacao. Se nao tiver "
        "certeza absoluta, NAO escreva o detalhe. "
        "3) Sem certeza de que o caso e real e documentado, escreva "
        "RELATO NAO CONFIRMADO e a narracao deve dizer isso em voz alta. "
        "4) Nada de IA fingindo ser gravacao real. Imagem: indique a verdadeira "
        "a usar e avise quando precisar de licenca. "
        "5) Portugues do Brasil COM ACENTOS normais em tudo. "
        "6) PROIBIDO repetir estes temas ja usados: "
        + (", ".join(usados) or "nenhum ainda") + ". "
    )

    prompt = (
        "Monte o pacote completo de um video de terror para o canal "
        + agenda.get("canal", "Ultimo Paradigma") + " (" + agenda.get("arroba", "") + "). "
        "Pedido: " + tema + ". Duracao alvo: " + str(minutos) + " minutos, "
        + str(casos) + " caso(s). O ROTEIRO DA NARRACAO deve ter cerca de "
        + str(palavras) + " palavras, nem metade disso. "
        "Estilo: documentario investigativo serio, clima de arquivo antigo, "
        "narracao calma e grave, comeco prendendo em 30 segundos. "
        + regras +
        "Responda em portugues com acentos, texto puro, sem markdown, nestas secoes: "
        "TITULO DO VIDEO: / TEXTO DA CAPA: (max 4 palavras) / "
        "DESCRICAO: (pronta pro YouTube, com capitulos) / TAGS: (15) / "
        "CASOS E FONTES: (nome do caso e onde conferir) / "
        "ROTEIRO DA NARRACAO: / LEGENDAS: (uma fala por linha) / "
        "IMAGENS VERDADEIRAS A USAR: / AVISOS DO REVISOR:"
    )

    print("Agentes montando o pacote...")
    pacote = chamar_gemini(prompt)

    print("Revisor cacando invencao...")
    revisao = (
        "Voce e o revisor anti-invencao do canal Ultimo Paradigma. "
        "Leia o pacote abaixo e devolva o pacote INTEIRO corrigido, nas mesmas secoes. "
        "Sua unica missao: cacar mentira com cara de verdade. "
        "Apague ou marque RELATO NAO CONFIRMADO em: numero de ocorrencia, empresa, "
        "pessoa comum, data exata, documento oficial e citacao que nao sejam de caso "
        "famoso e amplamente documentado. Se o caso inteiro nao for famoso e "
        "documentado, troque por um caso famoso e documentado do mesmo tema, ou "
        "marque o pacote inteiro como RELATO NAO CONFIRMADO. "
        "Nunca invente desculpa para falta de imagem ou fonte. "
        "Garanta acentos normais e roteiro com cerca de " + str(palavras) + " palavras. "
        "Na secao AVISOS DO REVISOR, liste o que voce cortou ou marcou e por que. "
        "Responda so com o pacote corrigido, texto puro, sem markdown.\n\n"
        "PACOTE:\n" + pacote
    )
    pacote = chamar_gemini(revisao)

    os.makedirs("saida", exist_ok=True)
    cabecalho = ("CANAL: " + agenda.get("canal", "") + " (" + agenda.get("arroba", "") + ")\n"
                 "PEDIDO: " + tema + "\n"
                 "DURACAO ALVO: " + str(minutos) + " min\n"
                 "GERADO EM: " + datetime.datetime.now().isoformat() + "\n\n")
    with open("saida/pacote.txt", "w", encoding="utf-8") as f:
        f.write(cabecalho + pacote)
    print("Pacote revisado salvo, tamanho:", len(pacote))

    pedido["feito"] = True
    if tema not in usados:
        usados.append(tema)
    agenda["temas_ja_usados"] = usados
    with open("agenda.json", "w", encoding="utf-8") as f:
        json.dump(agenda, f, ensure_ascii=False, indent=2)
    print("PRONTO. Pacote esperando aprovacao do dono do canal.")

if __name__ == "__main__":
    main()

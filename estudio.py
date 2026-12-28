import json, os, urllib.request, urllib.error, datetime

CHAVE = os.environ.get("GEMINI_API_KEY", "").strip()
MODELOS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash"]

def chamar_gemini(prompt):
    corpo = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 4000}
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
            with urllib.request.urlopen(req, timeout=120) as r:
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
    if not pedido:
        print("Nenhum pedido pendente na agenda. Robô voltando a dormir.")
        return

    tema = pedido["texto"]
    minutos = pedido.get("duracao_minutos", 28)
    casos = 1 if pedido.get("piloto") else 12
    usados = agenda.get("temas_ja_usados", [])
    print("Pedido:", tema, "| minutos:", minutos, "| casos:", casos)
    print("Anti-repeticao, temas proibidos:", usados)

    prompt = (
        "Monte o pacote completo de um video de terror para o canal "
        + agenda.get("canal", "Ultimo Paradigma") + " (" + agenda.get("arroba", "") + "). "
        "Pedido: " + tema + ". Duracao alvo: " + str(minutos) + " minutos, "
        + str(casos) + " caso(s). Estilo: documentario investigativo serio, "
        "clima de arquivo antigo, narracao calma e grave. "
        "REGRAS: somente casos reais verificaveis, cite a fonte de cada caso; "
        "sem certeza escreva FONTE A CONFIRMAR, nunca invente; "
        "nada de IA fingindo ser gravacao real; indique imagem verdadeira a usar "
        "e avise quando precisar de licenca. "
        "PROIBIDO repetir estes temas ja usados: " + (", ".join(usados) or "nenhum ainda") + ". "
        "Responda em portugues, texto puro, sem markdown, nestas secoes: "
        "TITULO DO VIDEO: / TEXTO DA CAPA: (max 4 palavras) / "
        "DESCRICAO: (pronta pro YouTube, com capitulos) / TAGS: (15) / "
        "CASOS E FONTES: / ROTEIRO DA NARRACAO: (comeco prendendo em 30 segundos) / "
        "LEGENDAS: (uma fala por linha) / IMAGENS VERDADEIRAS A USAR: / "
        "AVISOS DO REVISOR:"
    )

    print("Agentes trabalhando...")
    pacote = chamar_gemini(prompt)

    os.makedirs("saida", exist_ok=True)
    cabecalho = ("CANAL: " + agenda.get("canal", "") + " (" + agenda.get("arroba", "") + ")\n"
                 "PEDIDO: " + tema + "\n"
                 "DURACAO ALVO: " + str(minutos) + " min\n"
                 "GERADO EM: " + datetime.datetime.now().isoformat() + "\n\n")
    with open("saida/pacote.txt", "w", encoding="utf-8") as f:
        f.write(cabecalho + pacote)
    print("Pacote salvo em saida/pacote.txt, tamanho:", len(pacote))

    pedido["feito"] = True
    if tema not in usados:
        usados.append(tema)
    agenda["temas_ja_usados"] = usados
    with open("agenda.json", "w", encoding="utf-8") as f:
        json.dump(agenda, f, ensure_ascii=False, indent=2)
    print("Agenda atualizada: pedido feito e tema na anti-repeticao.")
    print("PRONTO. Pacote esperando aprovacao do dono do canal.")

if __name__ == "__main__":
    main()

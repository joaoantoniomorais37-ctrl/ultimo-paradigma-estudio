
import json, os, re, urllib.request
from datetime import datetime, timezone

CHAVE = os.environ.get("GEMINI_API_KEY", "")
MODELOS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]


def perguntar(prompt):
    if not CHAVE:
        raise SystemExit("Falta GEMINI_API_KEY nos Secrets.")
    corpo = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 4096},
    }).encode("utf-8")
    ultimo_erro = ""
    for modelo in MODELOS:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + modelo + ":generateContent?key=" + CHAVE)
        req = urllib.request.Request(
            url, data=corpo, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                dados = json.loads(r.read().decode("utf-8"))
            texto = dados["candidates"][0]["content"]["parts"][0]["text"]
            if texto.strip():
                return texto.strip()
        except Exception as e:
            ultimo_erro = str(e)
            print("Modelo", modelo, "falhou:", e)
    raise SystemExit("Gemini nao respondeu: " + ultimo_erro)


def pegar_json(texto):
    texto = re.sub(r"```(json)?", "", texto).strip()
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim < 0:
        return None
    try:
        return json.loads(texto[inicio:fim + 1])
    except Exception:
        return None


def normalizar(texto):
    """Normaliza títulos para detectar repetição sem diferenciar maiúsculas/acento."""
    import unicodedata
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def adicionar_texto(lista, valor):
    if isinstance(valor, str) and valor.strip():
        lista.append(valor.strip())


def ler_agenda():
    """Lê o formato novo e também os campos antigos sem descartar histórico."""
    if not os.path.exists("agenda.json"):
        return [], {
            "canal": "Último Paradigma",
            "casos": [],
            "temas_ja_usados": [],
            "casos_produzidos": [],
            "pedidos": []
        }

    try:
        with open("agenda.json", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception as e:
        raise SystemExit(
            "agenda.json existe, mas não pôde ser lido. "
            "Não vou apagá-lo: " + str(e)
        )

    if not isinstance(dados, dict):
        raise SystemExit(
            "Formato inesperado em agenda.json. "
            "Esperava um objeto JSON; nada foi alterado."
        )

    historico = []

    casos = dados.get("casos", [])
    if isinstance(casos, list):
        for item in casos:
            if isinstance(item, str):
                adicionar_texto(historico, item)
            elif isinstance(item, dict):
                for chave in ("titulo", "caso", "nome_alternativo"):
                    adicionar_texto(historico, item.get(chave))

    temas = dados.get("temas_ja_usados", [])
    if isinstance(temas, list):
        for item in temas:
            adicionar_texto(historico, item)

    produzidos = dados.get("casos_produzidos", [])
    if isinstance(produzidos, list):
        for item in produzidos:
            if isinstance(item, str):
                adicionar_texto(historico, item)
            elif isinstance(item, dict):
                for chave in (
                    "caso", "titulo", "nome_alternativo", "tema_central"
                ):
                    adicionar_texto(historico, item.get(chave))

    # Remove duplicatas do próprio histórico sem apagar os campos originais.
    unicos, vistos = [], set()
    for item in historico:
        chave = normalizar(item)
        if chave and chave not in vistos:
            vistos.add(chave)
            unicos.append(item)

    return unicos, dados


def salvar_agenda(agenda, caso):
    """Atualiza os três formatos de histórico, mantendo pedidos e metadados."""
    titulo = str(caso.get("titulo", "")).strip()
    alternativo = str(caso.get("nome_alternativo", "")).strip()
    tema = str(caso.get("tema_central", "")).strip()

    if not titulo:
        raise SystemExit("Caso sem título; agenda não foi atualizada.")

    casos = agenda.setdefault("casos", [])
    if not isinstance(casos, list):
        casos = []
        agenda["casos"] = casos

    if not any(
        normalizar(x if isinstance(x, str) else x.get("titulo", ""))
        == normalizar(titulo)
        for x in casos if isinstance(x, (str, dict))
    ):
        casos.append(titulo)

    temas = agenda.setdefault("temas_ja_usados", [])
    if not isinstance(temas, list):
        temas = []
        agenda["temas_ja_usados"] = temas

    for valor in (titulo, alternativo, tema):
        if valor and normalizar(valor) not in {
            normalizar(x) for x in temas if isinstance(x, str)
        }:
            temas.append(valor)

    produzidos = agenda.setdefault("casos_produzidos", [])
    if not isinstance(produzidos, list):
        produzidos = []
        agenda["casos_produzidos"] = produzidos

    if not any(
        isinstance(x, dict)
        and normalizar(x.get("caso", x.get("titulo", ""))) == normalizar(titulo)
        for x in produzidos
    ):
        registro = {
            "caso": titulo,
            "nome_alternativo": alternativo,
            "local": caso.get("local", ""),
            "cidade": caso.get("cidade", ""),
            "pais": caso.get("pais", ""),
            "data": caso.get("data", ""),
            "personagens": caso.get("personagens", []),
            "tema_central": tema,
            "produzido_em": datetime.now(timezone.utc).isoformat(),
            "status": "roteiro_gerado"
        }
        produzidos.append(registro)

    temporario = "agenda.json.tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(agenda, f, ensure_ascii=False, indent=2)
        f.write("\n")

    os.replace(temporario, "agenda.json")


def escolher_caso(ja_feitos):
    proibidos = "; ".join(str(c) for c in ja_feitos[-40:]) or "nenhum"

    for tentativa in range(3):
        resposta = perguntar(
            "Você é pesquisador de um canal brasileiro de documentários investigativos "
            "sobre mistérios reais e casos históricos documentados.\n"
            "Escolha UM caso real, bem documentado, com local físico identificável "
            "que possa ser fotografado e localizado no mapa.\n"
            "Casos já feitos, proibido repetir: " + proibidos + "\n"
            "Responda SOMENTE com JSON válido, sem markdown, neste formato:\n"
            '{"titulo": "título chamativo e honesto em português", '
            '"capa": "2 a 4 palavras fortes para a capa", '
            '"local": "nome exato do lugar", "cidade": "cidade", "pais": "país", '
            '"data": "data ou período do acontecimento", '
            '"latitude": 0.0, "longitude": 0.0, '
            '"resumo": "resumo factual do caso em 5 frases", '
            '"buscas": ["termo de busca de imagem 1", "termo 2"], '
            '"fontes": ["fonte real 1", "fonte real 2", "fonte real 3"]}\n'
            "Em buscas, coloque de 6 a 10 termos curtos para pesquisar imagens reais "
            "deste caso no Wikimedia Commons, preferencialmente em inglês quando o "
            "caso for estrangeiro: nome do local, nome das pessoas envolvidas, "
            "instituições, documentos, jornais da época e termos históricos. "
            "Somente nomes e termos que realmente fazem parte do caso. "
            "Não invente pessoa, documento nem acontecimento para preencher a lista.\n"
            "As coordenadas devem ser as verdadeiras do local citado. "
            "Não invente caso, local nem coordenada."
        )

        caso = pegar_json(resposta)
        if not caso:
            print("Tentativa", tentativa + 1, ": JSON invalido")
            continue

        try:
            lat, lon = float(caso["latitude"]), float(caso["longitude"])
        except Exception:
            print("Tentativa", tentativa + 1, ": sem coordenadas")
            continue

        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue

        if (
            not caso.get("local")
            or not caso.get("cidade")
            or not caso.get("pais")
            or not caso.get("titulo")
        ):
            print(
                "Tentativa", tentativa + 1,
                ": faltam título, local, cidade ou país"
            )
            continue

        titulo_normalizado = normalizar(caso.get("titulo"))
        if any(
            titulo_normalizado == normalizar(item)
            for item in ja_feitos
        ):
            print(
                "Tentativa", tentativa + 1,
                ": o modelo sugeriu um caso já registrado"
            )
            continue

        caso["latitude"], caso["longitude"] = lat, lon

        buscas = [
            str(b).strip()
            for b in (caso.get("buscas") or [])
            if str(b).strip()
        ]

        if len(buscas) < 3:
            buscas = [
                caso["local"],
                caso["local"] + " " + caso["cidade"],
                caso["cidade"] + " " + str(caso.get("pais", ""))
            ]

        caso["buscas"] = buscas[:10]
        return caso

    raise SystemExit("Nenhum caso com local verificado foi aprovado.")


def escrever_cold_open(caso):
    texto = perguntar(
        "Escreva a abertura (cold open) de um documentário investigativo brasileiro.\n"
        "Caso: " + caso["titulo"] + "\nLocal: " + caso["local"] + ", "
        + caso["cidade"] + ", " + caso["pais"] + "\nData: "
        + str(caso.get("data", ""))
        + "\nResumo factual: " + caso.get("resumo", "") + "\n"
        "Regras: entre 90 e 120 palavras. Comece com um fato verdadeiro e intrigante. "
        "Crie uma pergunta na cabeça do espectador. NÃO revele a conclusão. "
        "NÃO invente nada. Frases curtas, português brasileiro correto, com acentos. "
        "Responda somente com o texto da narração, sem título e sem marcações."
    )
    return re.sub(r"\s+", " ", texto).strip()


def planejar(caso, cold_open):
    resposta = perguntar(
        "Monte o plano de um documentário investigativo de 10 a 12 minutos.\n"
        "Caso: " + caso["titulo"] + "\nResumo: " + caso.get("resumo", "")
        + "\nA abertura já escrita foi: " + cold_open + "\n"
        "Crie 5 partes em ordem cronológica e lógica: contexto do lugar, "
        "o acontecimento, a investigação, as contradições, consequências e conclusão. "
        "Cada parte trata de um assunto DIFERENTE, sem repetir eventos das outras.\n"
        "Responda SOMENTE com JSON válido, sem markdown:\n"
        '{"partes": [{"assunto": "o que esta parte conta", '
        '"proibido": "o que ela não pode repetir"}]} '
        "com exatamente 5 itens."
    )

    plano = pegar_json(resposta)
    if plano and len(plano.get("partes", [])) == 5:
        return plano["partes"]

    return [
        {"assunto": "contexto e história do lugar", "proibido": "o acontecimento principal"},
        {"assunto": "o acontecimento, em ordem cronológica", "proibido": "a investigação"},
        {"assunto": "a investigação e as evidências", "proibido": "recontar o acontecimento"},
        {"assunto": "contradições e perguntas sem resposta", "proibido": "repetir evidências"},
        {"assunto": "consequências, situação atual e conclusão", "proibido": "resumir tudo de novo"},
    ]


def escrever_parte(caso, plano, numero, ja_contado):
    parte = plano[numero]

    texto = perguntar(
        "Você é roteirista de documentário investigativo brasileiro.\n"
        "Caso: " + caso["titulo"] + " | Local: " + caso["local"] + ", "
        + caso["cidade"] + ", " + caso["pais"] + " | Data: "
        + str(caso.get("data", ""))
        + "\nResumo factual: " + caso.get("resumo", "")
        + "\nVocê está escrevendo a PARTE " + str(numero + 1) + " de 5.\n"
        "Assunto desta parte: " + parte.get("assunto", "")
        + "\nProibido nesta parte: " + parte.get("proibido", "")
        + "\nJá foi contado nas partes anteriores, NÃO repita: "
        + (ja_contado or "nada ainda")
        + "\nRegras: entre 300 e 360 palavras. Somente fatos documentados, "
        "hipótese sempre apresentada como hipótese. Frases curtas e claras para "
        "narração. Português brasileiro correto, com todos os acentos. "
        "Sem título, sem marcações, sem listas. Somente o texto narrado."
    )

    texto = re.sub(r"\s+", " ", texto).strip()

    if len(texto.split()) < 260:
        texto = re.sub(r"\s+", " ", perguntar(
            "Expanda o texto abaixo para 320 a 360 palavras, acrescentando somente "
            "contexto factual do caso " + caso["titulo"] + ", sem repetir frases "
            "e sem inventar acontecimentos. Mantenha português correto com acentos. "
            "Responda somente com o texto expandido:\n\n" + texto
        )).strip()

    return texto


def main():
    ja_feitos, agenda = ler_agenda()
    caso = escolher_caso(ja_feitos)

    print("CASO APROVADO:", caso["titulo"])
    print("LOCAL:", caso["local"], "|", caso["cidade"], "|", caso["pais"])
    print("COORDENADAS:", caso["latitude"], caso["longitude"])
    print("BUSCAS:", " | ".join(caso["buscas"]))

    cold_open = escrever_cold_open(caso)
    print("COLD OPEN:", len(cold_open.split()), "palavras")

    plano = planejar(caso, cold_open)
    partes, ja_contado = [], ""

    for i in range(5):
        texto = escrever_parte(caso, plano, i, ja_contado)
        partes.append(texto)
        ja_contado += (
            " Parte " + str(i + 1) + ": "
            + plano[i].get("assunto", "") + "."
        )
        print("PARTE", i + 1, ":", len(texto.split()), "palavras")

    roteiro = "\n\n".join(partes)
    total = len(cold_open.split()) + len(roteiro.split())

    print(
        "TOTAL:", total, "palavras, cerca de",
        round(total / 140), "minutos de voz"
    )

    if total < 1200:
        print("AVISO: roteiro abaixo da meta de 8 minutos.")

    fontes = caso.get("fontes") or []
    os.makedirs("saida", exist_ok=True)

    with open("saida/pacote.txt", "w", encoding="utf-8") as f:
        f.write("TITULO:\n" + caso["titulo"] + "\n\n")
        f.write(
            "TEXTO DA CAPA:\n"
            + str(caso.get("capa", "MISTERIO REAL")).upper()
            + "\n\n"
        )
        f.write("LOCAL:\n" + caso["local"] + "\n\n")
        f.write("CIDADE:\n" + caso["cidade"] + "\n\n")
        f.write("PAIS:\n" + caso["pais"] + "\n\n")
        f.write("DATA:\n" + str(caso.get("data", "")) + "\n\n")
        f.write(
            "COORDENADAS:\n%.6f, %.6f\n\n"
            % (caso["latitude"], caso["longitude"])
        )
        f.write("COLD OPEN:\n" + cold_open + "\n\n")
        f.write("ROTEIRO DA NARRACAO:\n" + roteiro + "\n\n")
        f.write(
            "BUSCAS:\n"
            + "\n".join("- " + b for b in caso["buscas"])
            + "\n\n"
        )
        f.write(
            "FONTES:\n"
            + "\n".join("- " + str(x) for x in fontes)
            + "\n"
        )

    print("Pacote gravado em saida/pacote.txt")

    salvar_agenda(agenda, caso)
    print("Agenda atualizada sem apagar o histórico antigo.")


if __name__ == "__main__":
    main()

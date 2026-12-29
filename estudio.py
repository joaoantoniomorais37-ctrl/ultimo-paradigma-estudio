#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ESTÚDIO ÚLTIMO PARADIGMA — ESCRITOR

Gera o roteiro e o pacote que serão usados por midia.py e montagem.py.

Variáveis:
GEMINI_API_KEY  chave da API do Gemini
INPUT_PEDIDO    pedido enviado pelo Jarvis
DURACAO_MINUTOS duração desejada (padrão: 11)
GEMINI_MODEL    modelo preferido (opcional)
"""

import hashlib
import json
import math
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
AGENDA = RAIZ / "agenda.json"

MODELO = os.getenv("GEMINI_MODEL", "").strip()

GEMINI_API = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "models/{modelo}:generateContent"
)

NOMINATIM = "https://nominatim.openstreetmap.org/search"

CABECALHO = {
    "User-Agent": (
        "UltimoParadigmaEstudio/4.0 "
        "(canal brasileiro de documentarios)"
    )
}

PALAVRAS_POR_MINUTO = 140
TENTATIVAS_REDE = 4


# ============================================================
# UTILITÁRIOS
# ============================================================

def agora():
    return datetime.now(timezone.utc).isoformat()


def sem_acento(texto):
    return "".join(
        caractere
        for caractere in unicodedata.normalize(
            "NFD", str(texto or "").lower()
        )
        if unicodedata.category(caractere) != "Mn"
    )


def normalizar(texto):
    texto = re.sub(
        r"[^a-z0-9áéíóúâêôãõç]+",
        " ",
        str(texto or "").lower(),
    )
    return " ".join(texto.split())


def ler_json(caminho, padrao):
    try:
        with caminho.open("r", encoding="utf-8") as arquivo:
            dado = json.load(arquivo)

        return dado if isinstance(dado, dict) else dict(padrao)

    except (OSError, json.JSONDecodeError):
        return dict(padrao)


def salvar_json(caminho, dado):
    caminho.parent.mkdir(parents=True, exist_ok=True)

    temporario = caminho.with_suffix(
        caminho.suffix + ".tmp"
    )

    with temporario.open("w", encoding="utf-8") as arquivo:
        json.dump(
            dado,
            arquivo,
            ensure_ascii=False,
            indent=2,
        )
        arquivo.write("\n")

    os.replace(temporario, caminho)


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)

    (SAIDA / "BLOQUEIO.txt").write_text(
        motivo + "\n",
        encoding="utf-8",
    )

    raise SystemExit("BLOQUEADO: " + motivo)


def requisitar(url, timeout=60, metodo="GET", dados=None, headers=None):
    cabecalhos = dict(CABECALHO)

    if headers:
        cabecalhos.update(headers)

    ultimo_erro = None

    for tentativa in range(1, TENTATIVAS_REDE + 1):
        requisicao = urllib.request.Request(
            url,
            data=dados,
            headers=cabecalhos,
            method=metodo,
        )

        try:
            with urllib.request.urlopen(
                requisicao,
                timeout=timeout,
            ) as resposta:
                return resposta.read(), resposta.status, resposta.geturl()

        except urllib.error.HTTPError as erro:
            ultimo_erro = erro

            if erro.code not in (408, 425, 429, 500, 502, 503, 504):
                raise

            if tentativa < TENTATIVAS_REDE:
                espera = min(8 * tentativa, 45)

                retry_after = erro.headers.get("Retry-After")

                if retry_after:
                    try:
                        espera = max(
                            espera,
                            min(float(retry_after), 90),
                        )
                    except (TypeError, ValueError):
                        pass

                espera += random.uniform(0.3, 1.5)

                print(
                    f"  Serviço temporariamente indisponível. "
                    f"Nova tentativa em {espera:.1f}s."
                )

                time.sleep(espera)

        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
        ) as erro:
            ultimo_erro = erro

            if tentativa < TENTATIVAS_REDE:
                espera = min(5 * tentativa, 30)
                espera += random.uniform(0.2, 1.0)

                print(
                    f"  Falha de conexão. "
                    f"Nova tentativa em {espera:.1f}s."
                )

                time.sleep(espera)

    raise RuntimeError(
        f"Falha de rede após {TENTATIVAS_REDE} tentativas: "
        f"{ultimo_erro}"
    )


# ============================================================
# ANTI-REPETIÇÃO
# ============================================================

def chave_caso(caso):
    base = "|".join([
        normalizar(caso.get("pessoa_principal", "")),
        normalizar(
            caso.get(
                "evento",
                caso.get("titulo", ""),
            )
        ),
        normalizar(caso.get("local", "")),
    ]).strip("|")

    if not base:
        base = normalizar(caso.get("titulo", ""))

    return hashlib.sha256(
        base.encode("utf-8")
    ).hexdigest()[:16]


def historico_bloqueado(agenda):
    usados = set()

    for item in agenda.get("temas_ja_usados", []) or []:
        usados.add(normalizar(item))

    for item in agenda.get("casos_produzidos", []) or []:
        if not isinstance(item, dict):
            continue

        usados.add(normalizar(item.get("caso", "")))
        usados.add(normalizar(item.get("nome_alternativo", "")))

        if item.get("caso_id"):
            usados.add(str(item["caso_id"]))

    for item in agenda.get("casos", []) or []:
        if isinstance(item, dict):
            usados.add(
                normalizar(
                    item.get(
                        "titulo",
                        item.get("caso", ""),
                    )
                )
            )

    return {
        item for item in usados
        if item
    }


# ============================================================
# GEMINI
# ============================================================

def modelo_texto_valido(nome):
    nome = (nome or "").lower()

    if not nome.startswith("gemini-"):
        return False

    proibidos = (
        "tts",
        "image",
        "preview",
        "latest",
        "customtools",
        "embedding",
        "aqa",
    )

    if any(item in nome for item in proibidos):
        return False

    return "flash" in nome or "pro" in nome


def listar_modelos(chave):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models?key="
        + urllib.parse.quote(chave)
    )

    bruto, _, _ = requisitar(url, timeout=60)

    dados = json.loads(
        bruto.decode("utf-8")
    )

    nomes = []

    for modelo in dados.get("models", []) or []:
        nome = str(modelo.get("name", ""))

        metodos = modelo.get(
            "supportedGenerationMethods",
            [],
        ) or []

        if (
            nome.startswith("models/gemini-")
            and "generateContent" in metodos
        ):
            curto = nome.replace("models/", "")

            if modelo_texto_valido(curto):
                nomes.append(curto)

    return nomes


def codigo_http(erro):
    codigo = (
        getattr(erro, "code", None)
        or getattr(erro, "status", None)
    )

    if codigo:
        return int(codigo)

    resultado = re.search(
        r"HTTP Error (\d+)",
        str(erro),
    )

    return int(resultado.group(1)) if resultado else None


def detalhe_erro(erro):
    try:
        corpo = erro.read()

        if isinstance(corpo, bytes):
            corpo = corpo.decode(
                "utf-8",
                "replace",
            )

        return " ".join(str(corpo).split())[:500]

    except Exception:
        return str(erro)


def peso_modelo(nome):
    nome = nome.lower()

    if "2.5-flash-lite" in nome:
        return 0

    if "2.5-flash" in nome:
        return 1

    if "2.5-pro" in nome:
        return 2

    if "2.0-flash-lite" in nome:
        return 3

    if "2.0-flash" in nome:
        return 4

    if "flash" in nome:
        return 5

    return 9


def chamar_gemini(instrucao, temperatura=0.55):
    chave = os.getenv("GEMINI_API_KEY", "").strip()

    if not chave:
        raise RuntimeError(
            "Falta configurar GEMINI_API_KEY nos segredos do GitHub."
        )

    reserva = [
        MODELO,
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-2.0-flash-lite",
        "gemini-2.0-flash",
    ]

    try:
        descobertos = listar_modelos(chave)

        print(
            "  [Gemini] Modelos disponíveis: "
            + ", ".join(descobertos[:12])
        )

    except Exception as erro:
        descobertos = []

        print(
            f"  [Gemini] Não consegui listar modelos: {erro}"
        )

    modelos = []

    for nome in sorted(descobertos, key=peso_modelo) + reserva:
        nome = (nome or "").strip()

        if (
            modelo_texto_valido(nome)
            and nome not in modelos
        ):
            modelos.append(nome)

    if not modelos:
        modelos = [
            "gemini-2.5-flash-lite",
            "gemini-2.5-flash",
        ]

    corpo = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": instrucao}
                ],
            }
        ],
        "generationConfig": {
            "temperature": temperatura,
            "responseMimeType": "application/json",
            "maxOutputTokens": 16384,
        },
    }

    ultimo_erro = None

    for modelo in modelos:
        url = GEMINI_API.format(
            modelo=urllib.parse.quote(modelo)
        )

        url += "?key=" + urllib.parse.quote(chave)

        dados_post = json.dumps(
            corpo,
            ensure_ascii=False,
        ).encode("utf-8")

        for tentativa in range(1, 4):
            try:
                bruto, _, _ = requisitar(
                    url,
                    timeout=180,
                    metodo="POST",
                    dados=dados_post,
                    headers={
                        "Content-Type": "application/json",
                    },
                )

                resposta = json.loads(
                    bruto.decode("utf-8")
                )

                candidatos = resposta.get(
                    "candidates",
                    [],
                ) or []

                if not candidatos:
                    raise RuntimeError(
                        "O Gemini não retornou candidatos."
                    )

                partes = (
                    candidatos[0]
                    .get("content", {})
                    .get("parts", [])
                )

                texto = "\n".join(
                    parte.get("text", "")
                    for parte in partes
                )

                texto = re.sub(
                    r"^\s*```(?:json)?\s*|\s*```\s*$",
                    "",
                    texto,
                    flags=re.I,
                ).strip()

                resultado = json.loads(texto)

                if not isinstance(resultado, dict):
                    raise RuntimeError(
                        "O Gemini retornou JSON que não é um objeto."
                    )

                print(
                    f"  [Gemini] Resposta recebida de {modelo}."
                )

                return resultado

            except Exception as erro:
                ultimo_erro = erro
                codigo = codigo_http(erro)

                print(
                    f"  [Gemini] {modelo}, tentativa {tentativa}: "
                    f"HTTP {codigo} — {detalhe_erro(erro)}"
                )

                if codigo in (400, 401, 403, 404):
                    break

                if tentativa < 3:
                    espera = min(15 * tentativa, 45)
                    espera += random.uniform(0.5, 2.0)

                    print(
                        f"  [Gemini] Tentando novamente em "
                        f"{espera:.1f}s."
                    )

                    time.sleep(espera)

    raise RuntimeError(
        f"O Gemini não respondeu em nenhum modelo: {ultimo_erro}"
    )


# ============================================================
# VERIFICAÇÃO DAS FONTES
# ============================================================

def verificar_fontes(fontes):
    verificadas = []

    for fonte_original in fontes or []:
        if not isinstance(fonte_original, dict):
            continue

        fonte = dict(fonte_original)

        url = str(
            fonte.get("url", "")
        ).strip()

        if not url.startswith(("https://", "http://")):
            fonte["situacao"] = "URL ausente ou inválida"
            verificadas.append(fonte)
            continue

        try:
            _, status, url_final = requisitar(
                url,
                timeout=25,
            )

            fonte["situacao"] = (
                f"URL acessível (HTTP {status}); "
                "conteúdo ainda exige conferência editorial"
            )

            fonte["url_final"] = url_final

        except Exception as erro:
            fonte["situacao"] = (
                "Não verificada: "
                f"{type(erro).__name__}: {erro}"
            )

        verificadas.append(fonte)

        time.sleep(0.5)

    return verificadas


# ============================================================
# CONFERÊNCIA DE COORDENADAS
# ============================================================

def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371.0

    p1 = math.radians(lat1)
    p2 = math.radians(lat2)

    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1)
        * math.cos(p2)
        * math.sin(dl / 2) ** 2
    )

    return 2 * raio * math.asin(
        math.sqrt(a)
    )


def conferir_coordenadas(local, cidade, pais, lat, lon):
    partes = [
        str(valor).strip()
        for valor in (local, cidade, pais)
        if str(valor or "").strip()
    ]

    consultas = []

    combinacoes = [
        partes,
        [local, pais],
        [local],
        [cidade, pais],
    ]

    for itens in combinacoes:
        consulta = ", ".join(
            str(valor).strip()
            for valor in itens
            if str(valor or "").strip()
        )

        if consulta and consulta not in consultas:
            consultas.append(consulta)

    local_norm = sem_acento(local)

    if (
        "flannan" in local_norm
        or "eilean mor" in local_norm
    ):
        consultas.extend([
            "Flannan Isles Lighthouse, Scotland",
            "Flannan Isles Lighthouse, Outer Hebrides, Scotland",
            "Eilean Mor Lighthouse, Scotland",
        ])

    # Remove consultas repetidas sem alterar a ordem.
    consultas_unicas = []

    for consulta in consultas:
        if consulta not in consultas_unicas:
            consultas_unicas.append(consulta)

    candidatos = []
    ultimo_detalhe = ""

    for consulta in consultas_unicas:
        parametros = urllib.parse.urlencode({
            "q": consulta,
            "format": "json",
            "limit": "5",
            "addressdetails": "1",
        })

        url = f"{NOMINATIM}?{parametros}"

        try:
            bruto, _, _ = requisitar(
                url,
                timeout=35,
                headers={
                    "Accept-Language": "en",
                },
            )

            resultados = json.loads(
                bruto.decode("utf-8")
            )

        except Exception as erro:
            ultimo_detalhe = (
                f"falha na consulta '{consulta}': {erro}"
            )

            time.sleep(1.2)
            continue

        for achado in resultados or []:
            try:
                latitude_real = float(achado["lat"])
                longitude_real = float(achado["lon"])

            except (KeyError, TypeError, ValueError):
                continue

            km = distancia_km(
                lat,
                lon,
                latitude_real,
                longitude_real,
            )

            nome = achado.get(
                "display_name",
                consulta,
            )

            candidatos.append((
                km,
                nome,
                consulta,
            ))

        if candidatos and min(
            item[0] for item in candidatos
        ) <= 30:
            break

        # O Nominatim público exige consultas espaçadas.
        time.sleep(1.2)

    if not candidatos:
        detalhe = (
            ultimo_detalhe
            or "nenhum resultado para: "
            + " | ".join(consultas_unicas)
        )

        return None, (
            f"lugar não encontrado no mapa ({detalhe})"
        )

    melhor = min(
        candidatos,
        key=lambda item: item[0],
    )

    return (
        melhor[0],
        f"{melhor[1]} [consulta: {melhor[2]}]",
    )


# ============================================================
# INSTRUÇÃO EDITORIAL
# ============================================================

def montar_instrucao(pedido, bloqueados, minutos_alvo):
    palavras_alvo = int(
        minutos_alvo * PALAVRAS_POR_MINUTO
    )

    modo = (
        f"PEDIDO PRIORITÁRIO DO USUÁRIO: {pedido}"
        if pedido
        else (
            "MODO AUTOMÁTICO: escolha um caso real, "
            "bem documentado, com local físico identificável "
            "e que não apareça no histórico."
        )
    )

    return f"""
Você é o roteirista-chefe do canal brasileiro ÚLTIMO PARADIGMA.

Produza um documentário investigativo de aproximadamente
{minutos_alvo} minutos, em português brasileiro correto,
com frases naturais e boas para narração.

{modo}

CASOS QUE NÃO PODEM SER REPETIDOS:
{json.dumps(sorted(bloqueados), ensure_ascii=False)}

REGRAS EDITORIAIS OBRIGATÓRIAS:

1. Use somente casos reais e documentados.
2. Não invente pessoas, documentos, datas, locais,
   coordenadas, fontes ou acontecimentos.
3. O caso precisa ter local físico identificável,
   cidade, país, data e coordenadas.
4. Hipóteses devem ser apresentadas como hipóteses.
5. Relatos de testemunhas devem ser identificados como relatos.
6. Preserve a dignidade das pessoas envolvidas.
7. Não invente falas nem citações diretas.
8. Prefira fontes primárias e institucionais.
9. Não apresente especulação como fato.
10. Não repita o mesmo acontecimento em capítulos diferentes.
11. Cada capítulo deve acrescentar informação nova.
12. Não use suspense falso nem prometa provas inexistentes.

ESTRUTURA OBRIGATÓRIA:

Entregue somente JSON válido, com este formato:

{{
  "titulo": "Título chamativo e honesto",
  "texto_capa": "Frase curta para a capa",
  "subtitulo": "Linha de apoio",
  "pergunta_central": "Pergunta que o vídeo responde",
  "pessoa_principal": "Pessoa ou grupo central",
  "evento": "Descrição factual do acontecimento",
  "local": "Nome real do local",
  "cidade": "Cidade",
  "pais": "País",
  "data": "Data ou período documentado",
  "coordenadas": {{
    "lat": 0.0,
    "lon": 0.0
  }},
  "resumo": "Resumo factual em 3 ou 4 frases",
  "palavras_chave_midia": [
    "termo específico 1",
    "termo específico 2",
    "termo específico 3",
    "termo específico 4",
    "termo específico 5",
    "termo específico 6"
  ],
  "fontes": [
    {{
      "nome": "Nome da fonte",
      "url": "https://...",
      "uso": "O que a fonte confirma"
    }}
  ],
  "cold_open": "Abertura fria de 90 a 120 palavras",
  "capitulos": [
    {{
      "titulo": "O lugar e o contexto",
      "objetivo": "O que este capítulo conta",
      "texto": "Texto completo para narração"
    }},
    {{
      "titulo": "O acontecimento",
      "objetivo": "O que este capítulo conta",
      "texto": "Texto completo para narração"
    }},
    {{
      "titulo": "A investigação",
      "objetivo": "O que este capítulo conta",
      "texto": "Texto completo para narração"
    }},
    {{
      "titulo": "As contradições e hipóteses",
      "objetivo": "O que este capítulo conta",
      "texto": "Texto completo para narração"
    }},
    {{
      "titulo": "Consequências e conclusão",
      "objetivo": "O que este capítulo conta",
      "texto": "Texto completo para narração"
    }}
  ],
  "limites_e_duvidas": [
    "Pontos que exigem conferência"
  ]
}}

EXTENSÃO:

Meta aproximada: {palavras_alvo} palavras.
Ritmo: {PALAVRAS_POR_MINUTO} palavras por minuto.
A abertura fria deve ter aproximadamente 110 palavras.
Distribua o restante entre os cinco capítulos.

Não repita informações para atingir a duração.
Se o caso não sustentar a duração solicitada, escreva
o máximo que for possível com honestidade e explique
a limitação em limites_e_duvidas.

COORDENADAS:

Use coordenadas reais do local.
Se não souber a coordenada exata, use a coordenada
da cidade somente quando isso for claramente informado
em limites_e_duvidas.

FONTES:

Não invente URLs.
Se não souber a URL exata, deixe a lista vazia.
Uma URL acessível não significa que seu conteúdo
foi confirmado editorialmente.

Responda somente com JSON válido.
"""


# ============================================================
# ROTEIRO
# ============================================================

def contar_palavras(caso):
    total = len(
        str(caso.get("cold_open", "")).split()
    )

    for capitulo in caso.get("capitulos", []) or []:
        if isinstance(capitulo, dict):
            total += len(
                str(capitulo.get("texto", "")).split()
            )

    return total


def gerar_roteiro(pedido, bloqueados, minutos_alvo):
    instrucao = montar_instrucao(
        pedido,
        bloqueados,
        minutos_alvo,
    )

    resultado = chamar_gemini(instrucao)

    if not isinstance(resultado, dict):
        raise RuntimeError(
            "O Gemini não entregou um objeto JSON."
        )

    if not resultado.get("titulo"):
        raise RuntimeError(
            "O roteiro veio sem título."
        )

    capitulos = resultado.get("capitulos")

    if (
        not isinstance(capitulos, list)
        or len(capitulos) < 3
    ):
        raise RuntimeError(
            "O roteiro precisa ter pelo menos três capítulos."
        )

    for indice, capitulo in enumerate(capitulos, start=1):
        if not isinstance(capitulo, dict):
            raise RuntimeError(
                f"Capítulo {indice} está em formato inválido."
            )

        if not str(capitulo.get("texto", "")).strip():
            raise RuntimeError(
                f"Capítulo {indice} está sem texto."
            )

    resultado["caso_id"] = chave_caso(resultado)

    titulo_normalizado = normalizar(
        resultado.get("titulo", "")
    )

    if (
        titulo_normalizado in bloqueados
        or resultado["caso_id"] in bloqueados
    ):
        bloquear(
            "O caso parece repetido e está na agenda. "
            "A produção foi interrompida."
        )

    resultado["fontes"] = verificar_fontes(
        resultado.get("fontes", [])
    )

    resultado["modo"] = (
        "sob_demanda"
        if pedido
        else "automatico"
    )

    resultado["pedido_original"] = pedido
    resultado["gerado_em"] = agora()
    resultado["status"] = "roteiro_pronto"
    resultado["duracao_alvo_minutos"] = minutos_alvo
    resultado["palavras_roteiro"] = contar_palavras(resultado)

    return resultado


# ============================================================
# VALIDAÇÃO DO CASO E DO MAPA
# ============================================================

def validar_e_conferir(caso):
    obrigatorios = (
        "local",
        "cidade",
        "pais",
        "data",
    )

    for campo in obrigatorios:
        if not str(caso.get(campo, "")).strip():
            bloquear(
                f"Roteiro sem {campo.upper()}. "
                "O documentário exige local, cidade, país e data."
            )

    coordenadas = caso.get("coordenadas") or {}

    try:
        lat = float(coordenadas["lat"])
        lon = float(coordenadas["lon"])

    except (KeyError, TypeError, ValueError):
        bloquear(
            "Roteiro sem coordenadas válidas. "
            "A latitude e a longitude são obrigatórias."
        )

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        bloquear(
            "Latitude ou longitude fora dos limites geográficos."
        )

    try:
        km, detalhe = conferir_coordenadas(
            caso["local"],
            caso["cidade"],
            caso["pais"],
            lat,
            lon,
        )

    except Exception as erro:
        bloquear(
            "Não consegui conferir a coordenada no mapa: "
            f"{type(erro).__name__}: {erro}"
        )

    if km is None:
        bloquear(
            f"Local não confirmado no mapa: {detalhe}"
        )

    if km > 30:
        bloquear(
            f"Coordenada não corresponde ao local. "
            f"A distância encontrada foi {km:.1f} km. "
            f"Resultado: {detalhe}"
        )

    caso["conferencia_mapa"] = {
        "distancia_km": round(km, 2),
        "lugar_encontrado": detalhe,
        "conferido_em": agora(),
    }

    print(
        f"Mapa conferido: {km:.1f} km — {detalhe}"
    )

    return caso


# ============================================================
# PACOTE.TXT — CONTRATO COM MIDIA.PY E MONTAGEM.PY
# ============================================================

def montar_pacote(caso):
    coordenadas = caso.get("coordenadas") or {}

    linhas = [
        "TITULO:",
        str(caso.get("titulo", "")).strip(),
        "",
        "TEXTO DA CAPA:",
        str(
            caso.get("texto_capa")
            or caso.get("titulo", "")
        ).strip().upper()[:60],
        "",
        "LOCAL:",
        str(caso.get("local", "")).strip(),
        "",
        "CIDADE:",
        str(caso.get("cidade", "")).strip(),
        "",
        "PAIS:",
        str(caso.get("pais", "")).strip(),
        "",
        "DATA:",
        str(caso.get("data", "")).strip(),
        "",
        "COORDENADAS:",
        f"{coordenadas.get('lat')}, {coordenadas.get('lon')}",
        "",
        "COLD OPEN:",
        str(caso.get("cold_open", "")).strip(),
        "",
        "ROTEIRO DA NARRACAO:",
    ]

    for indice, capitulo in enumerate(
        caso.get("capitulos", []) or [],
        start=1,
    ):
        linhas.append(
            f"CAPITULO {indice}: "
            f"{capitulo.get('titulo', 'Sem título')}"
        )

        linhas.append(
            str(capitulo.get("texto", "")).strip()
        )

        linhas.append("")

    linhas.append("BUSCAS:")

    buscas = [
        str(termo).strip()
        for termo in caso.get("palavras_chave_midia", []) or []
        if str(termo).strip()
    ]

    if not buscas:
        buscas = [
            f"{caso.get('local', '')} "
            f"{caso.get('cidade', '')}".strip()
        ]

    for termo in buscas:
        linhas.append(f"- {termo}")

    linhas.extend([
        "",
        "FONTES:",
    ])

    for fonte in caso.get("fontes", []) or []:
        if not isinstance(fonte, dict):
            continue

        linhas.append(
            f"- {fonte.get('nome', 'Fonte')}: "
            f"{fonte.get('url', '')} | "
            f"{fonte.get('situacao', '')}"
        )

    for duvida in caso.get("limites_e_duvidas", []) or []:
        linhas.append(
            f"- DUVIDA: {duvida}"
        )

    return "\n".join(linhas) + "\n"


# ============================================================
# AGENDA E ANTI-REPETIÇÃO
# ============================================================

def registrar_na_agenda(agenda, caso, pedido):
    agenda.setdefault("temas_ja_usados", [])
    agenda.setdefault("casos_produzidos", [])
    agenda.setdefault("pedidos", [])

    caso_id = caso["caso_id"]

    # Evita duplicar o mesmo caso se o processo for repetido.
    ja_registrado = any(
        isinstance(item, dict)
        and item.get("caso_id") == caso_id
        for item in agenda["casos_produzidos"]
    )

    if not ja_registrado:
        if caso["titulo"] not in agenda["temas_ja_usados"]:
            agenda["temas_ja_usados"].append(
                caso["titulo"]
            )

        if pedido and pedido not in agenda["temas_ja_usados"]:
            agenda["temas_ja_usados"].append(pedido)

        agenda["casos_produzidos"].append({
            "caso": caso["titulo"],
            "caso_id": caso_id,
            "local": caso.get("local", ""),
            "cidade": caso.get("cidade", ""),
            "pais": caso.get("pais", ""),
            "data": caso.get("data", ""),
            "palavras_roteiro": caso.get("palavras_roteiro", 0),
            "duracao_alvo_minutos": caso.get(
                "duracao_alvo_minutos",
                11,
            ),
            "produzido_em": caso["gerado_em"],
            "status": "roteiro_pronto",
        })

    if pedido:
        pedido_ja_registrado = any(
            isinstance(item, dict)
            and item.get("texto") == pedido
            for item in agenda["pedidos"]
        )

        if not pedido_ja_registrado:
            agenda["pedidos"].append({
                "texto": pedido,
                "feito_em": caso["gerado_em"],
            })

    salvar_json(
        AGENDA,
        agenda,
    )


# ============================================================
# DURAÇÃO
# ============================================================

def minutos_alvo():
    try:
        valor = float(
            os.getenv("DURACAO_MINUTOS", "11")
        )

    except (TypeError, ValueError):
        valor = 11.0

    return max(
        5.0,
        min(60.0, valor),
    )


# ============================================================
# PRINCIPAL
# ============================================================

def main():
    SAIDA.mkdir(
        parents=True,
        exist_ok=True,
    )

    agenda = ler_json(
        AGENDA,
        {
            "canal": "Último Paradigma",
            "temas_ja_usados": [],
            "casos_produzidos": [],
            "pedidos": [],
        },
    )

    pedido = (
        os.getenv("INPUT_PEDIDO")
        or os.getenv("PEDIDO_VIDEO")
        or ""
    ).strip()

    alvo = minutos_alvo()

    print(
        f"Gerando roteiro de aproximadamente {alvo:.0f} minutos..."
    )

    caso = gerar_roteiro(
        pedido,
        historico_bloqueado(agenda),
        alvo,
    )

    caso = validar_e_conferir(caso)

    # Salva os arquivos de forma atômica sempre que possível.
    salvar_json(
        SAIDA / "roteiro.json",
        caso,
    )

    pacote_temporario = SAIDA / "pacote.txt.tmp"

    pacote_temporario.write_text(
        montar_pacote(caso),
        encoding="utf-8",
    )

    os.replace(
        pacote_temporario,
        SAIDA / "pacote.txt",
    )

    registrar_na_agenda(
        agenda,
        caso,
        pedido,
    )

    minutos_estimados = (
        caso["palavras_roteiro"]
        / PALAVRAS_POR_MINUTO
    )

    print("")
    print("========================================")
    print("ROTEIRO GERADO")
    print("========================================")
    print(f"Título: {caso['titulo']}")
    print(f"Palavras: {caso['palavras_roteiro']}")
    print(
        f"Duração estimada: {minutos_estimados:.1f} minutos"
    )
    print(f"Local: {caso['local']}")
    print(f"Cidade: {caso['cidade']}")
    print(f"País: {caso['pais']}")
    print("Pacote salvo em saida/pacote.txt")
    print("Agenda de anti-repetição atualizada.")
    print("========================================")


if __name__ == "__main__":
    try:
        main()

    except SystemExit:
        raise

    except Exception as erro:
        print(
            f"ERRO NO ESTÚDIO: "
            f"{type(erro).__name__}: {erro}",
            file=sys.stderr,
        )

        raise

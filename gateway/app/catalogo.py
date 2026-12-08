# catalogo global: le o catalogo.json e diz qual fragmento fica em qual no

import json
from pathlib import Path

from app.adapters import MongoAdapter, MySQLAdapter, PostgresAdapter

with open(Path(__file__).parent / "catalogo.json", encoding="utf-8") as f:
    CATALOGO = json.load(f)

ADAPTERS = {
    "postgres": PostgresAdapter(),
    "mysql": MySQLAdapter(),
    "mongo": MongoAdapter(),
}


def entidade(nome):
    return CATALOGO[nome]


def fragmentos(nome):
    return CATALOGO[nome]["fragmentos"]


def adapter(fragmento):
    return ADAPTERS[fragmento["no"]]


def como_lista(valor):
    return list(valor) if isinstance(valor, (list, tuple, set)) else [valor]


def bate_predicado(fragmento, valores):
    # o fragmento so e descartado se o filtro contradiz o predicado dele
    for campo, permitidos in fragmento.get("predicado", {}).items():
        if campo in valores and valores[campo] is not None:
            if not set(como_lista(valores[campo])) & set(permitidos):
                return False
    return True


def fragmentos_relevantes(nome, filtro):
    """otimizacao de localizacao: so os fragmentos que podem ter o dado"""
    return [f for f in fragmentos(nome) if bate_predicado(f, filtro or {})]


def fragmento_destino(nome, valores):
    """roteamento de insercao: o fragmento cujo predicado aceita o registro"""
    candidatos = []
    for f in fragmentos(nome):
        pred = f.get("predicado", {})
        if all(campo in valores and valores[campo] in permitidos for campo, permitidos in pred.items()):
            candidatos.append(f)
    return candidatos[0] if len(candidatos) == 1 else None


def filtro_local(nome, filtro):
    """tira do filtro os atributos que nao existem fisicamente no fragmento"""
    virtuais = CATALOGO[nome].get("atributos_virtuais", [])
    return {k: v for k, v in (filtro or {}).items() if k not in virtuais}


def completar_virtuais(nome, fragmento, linha):
    """reconstroi o atributo virtual (ex.: tipo_cliente do pedido) a partir do predicado"""
    for campo in CATALOGO[nome].get("atributos_virtuais", []):
        permitidos = fragmento["predicado"][campo]
        if len(permitidos) == 1:
            linha[campo] = permitidos[0]
    return linha


def dividir_vertical(nome, registro):
    """separa os atributos de um registro entre os fragmentos verticais"""
    partes = []
    for f in fragmentos(nome):
        parte = {k: v for k, v in registro.items() if k in f["atributos"]}
        partes.append((f, parte))
    return partes

# adapters (wrappers): todos tem a mesma interface
# find, insert, update, delete, count, aggregate
# o gateway nao tem sql nem comando do mongo, so chama esses metodos

import os
import re
import threading
from abc import ABC, abstractmethod
from datetime import date, datetime
from decimal import Decimal

import psycopg2
import psycopg2.extras
import pymysql
import pymysql.cursors
from pymysql.constants import CLIENT
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError


class NoIndisponivel(Exception):
    def __init__(self, no, erro=""):
        self.no = no
        super().__init__(f"no {no} indisponivel: {erro}")


def normalizar(linha):
    # deixa tudo no mesmo formato (json simples)
    saida = {}
    for k, v in linha.items():
        if k == "_id":
            continue
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (date, datetime)):
            v = v.isoformat()
        saida[k] = v
    return saida


def checar_nome(nome):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", nome):
        raise ValueError(f"nome invalido: {nome}")
    return nome


class Adapter(ABC):
    nome = ""

    @abstractmethod
    def find(self, tabela, filtro=None, campos=None, limite=None): ...

    @abstractmethod
    def insert(self, tabela, registro): ...

    @abstractmethod
    def update(self, tabela, filtro, valores): ...

    @abstractmethod
    def delete(self, tabela, filtro): ...

    @abstractmethod
    def count(self, tabela, filtro=None): ...

    @abstractmethod
    def aggregate(self, tabela, agrupar_por, metricas, filtro=None):
        """
        agrupar_por: lista de campos ("mes:data_pedido" agrupa por mes)
        metricas: {"total": ("sum", "valor_total"), "qtd": ("count", "*")}
        """

    @abstractmethod
    def ping(self): ...


# ---------- relacionais ----------

class SQLAdapter(Adapter):
    """parte comum do postgres e do mysql"""

    def __init__(self):
        self.local = threading.local()

    # cada filho implementa
    def conectar(self): ...
    def conexao_aberta(self, conn): ...
    def erro_de_conexao(self, erro): ...
    def expr_mes(self, coluna): ...
    def cursor(self, conn): ...

    def pegar_conexao(self):
        conn = getattr(self.local, "conn", None)
        if conn is None or not self.conexao_aberta(conn):
            conn = self.conectar()
            self.local.conn = conn
        return conn

    def fechar(self):
        conn = getattr(self.local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        self.local.conn = None

    def executar(self, sql, params=(), buscar=False):
        # tenta 2 vezes: se o no caiu e voltou, a conexao velha morre e reconecta
        for tentativa in range(2):
            try:
                conn = self.pegar_conexao()
                cur = self.cursor(conn)
                cur.execute(sql, params)
                if buscar:
                    return [normalizar(dict(l)) for l in cur.fetchall()]
                return cur.rowcount
            except Exception as e:
                if not self.erro_de_conexao(e):
                    raise
                self.fechar()
                if tentativa == 1:
                    raise NoIndisponivel(self.nome, e)

    def montar_where(self, filtro):
        if not filtro:
            return "", []
        partes, params = [], []
        for campo, valor in filtro.items():
            checar_nome(campo)
            if isinstance(valor, (list, tuple, set)):
                valor = list(valor)
                if not valor:
                    partes.append("1 = 0")
                    continue
                partes.append(f"{campo} in ({', '.join(['%s'] * len(valor))})")
                params.extend(valor)
            else:
                partes.append(f"{campo} = %s")
                params.append(valor)
        return " where " + " and ".join(partes), params

    def find(self, tabela, filtro=None, campos=None, limite=None):
        cols = ", ".join(checar_nome(c) for c in campos) if campos else "*"
        where, params = self.montar_where(filtro)
        sql = f"select {cols} from {checar_nome(tabela)}{where}"
        if limite:
            sql += " limit %s"
            params.append(int(limite))
        return self.executar(sql, params, buscar=True)

    def insert(self, tabela, registro):
        cols = [checar_nome(c) for c in registro]
        sql = f"insert into {checar_nome(tabela)} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})"
        self.executar(sql, list(registro.values()))

    def update(self, tabela, filtro, valores):
        sets = ", ".join(f"{checar_nome(c)} = %s" for c in valores)
        where, params = self.montar_where(filtro)
        sql = f"update {checar_nome(tabela)} set {sets}{where}"
        return self.executar(sql, list(valores.values()) + params)

    def delete(self, tabela, filtro):
        where, params = self.montar_where(filtro)
        return self.executar(f"delete from {checar_nome(tabela)}{where}", params)

    def count(self, tabela, filtro=None):
        where, params = self.montar_where(filtro)
        linhas = self.executar(f"select count(*) as n from {checar_nome(tabela)}{where}", params, buscar=True)
        return int(linhas[0]["n"])

    def aggregate(self, tabela, agrupar_por, metricas, filtro=None):
        grupos, aliases = [], []
        for g in agrupar_por:
            if g.startswith("mes:"):
                coluna = checar_nome(g.split(":")[1])
                grupos.append(self.expr_mes(coluna))
                aliases.append("mes")
            else:
                grupos.append(checar_nome(g))
                aliases.append(g)

        selects = [f"{expr} as {alias}" for expr, alias in zip(grupos, aliases)]
        for nome, (func, campo) in metricas.items():
            func = func.lower()
            if func not in ("sum", "count", "avg", "min", "max"):
                raise ValueError(f"funcao invalida: {func}")
            alvo = "*" if campo == "*" else checar_nome(campo)
            selects.append(f"{func}({alvo}) as {checar_nome(nome)}")

        where, params = self.montar_where(filtro)
        sql = f"select {', '.join(selects)} from {checar_nome(tabela)}{where}"
        if grupos:
            sql += f" group by {', '.join(grupos)}"
        return self.executar(sql, params, buscar=True)

    def ping(self):
        self.executar("select 1", buscar=True)
        return True


class PostgresAdapter(SQLAdapter):
    nome = "postgres"

    def conectar(self):
        try:
            conn = psycopg2.connect(
                host=os.getenv("PG_HOST", "postgres"),
                dbname="loja",
                user=os.getenv("PG_USER"),
                password=os.getenv("PG_PASSWORD"),
                connect_timeout=3,
            )
        except psycopg2.OperationalError as e:
            raise NoIndisponivel(self.nome, e)
        conn.autocommit = True
        return conn

    def conexao_aberta(self, conn):
        return conn.closed == 0

    def erro_de_conexao(self, erro):
        return isinstance(erro, (psycopg2.OperationalError, psycopg2.InterfaceError, NoIndisponivel))

    def cursor(self, conn):
        return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def expr_mes(self, coluna):
        return f"to_char({coluna}, 'YYYY-MM')"


class MySQLAdapter(SQLAdapter):
    nome = "mysql"

    def conectar(self):
        try:
            return pymysql.connect(
                host=os.getenv("MYSQL_HOST", "mysql"),
                database="loja",
                user="root",
                password=os.getenv("MYSQL_ROOT_PASSWORD"),
                cursorclass=pymysql.cursors.DictCursor,
                autocommit=True,
                connect_timeout=3,
                client_flag=CLIENT.FOUND_ROWS,  # update devolve linhas encontradas
            )
        except pymysql.err.OperationalError as e:
            raise NoIndisponivel(self.nome, e)

    def conexao_aberta(self, conn):
        return conn.open

    def erro_de_conexao(self, erro):
        if isinstance(erro, (pymysql.err.InterfaceError, NoIndisponivel)):
            return True
        # no pymysql alguns erros de sql tambem sao OperationalError, entao olha o codigo
        if isinstance(erro, pymysql.err.OperationalError):
            return erro.args and erro.args[0] in (2003, 2006, 2013, 2055)
        return False

    def cursor(self, conn):
        return conn.cursor()

    def expr_mes(self, coluna):
        return f"date_format({coluna}, '%%Y-%%m')"


# ---------- mongo ----------

class MongoAdapter(Adapter):
    nome = "mongo"

    def __init__(self):
        self.cliente = None

    def db(self):
        if self.cliente is None:
            usuario = os.getenv("MONGO_USER")
            senha = os.getenv("MONGO_PASSWORD")
            host = os.getenv("MONGO_HOST", "mongo")
            self.cliente = MongoClient(
                f"mongodb://{usuario}:{senha}@{host}:27017/",
                serverSelectionTimeoutMS=3000,
            )
        return self.cliente["loja"]

    def rodar(self, func):
        try:
            return func(self.db())
        except (ConnectionFailure, ServerSelectionTimeoutError) as e:
            raise NoIndisponivel(self.nome, e)

    @staticmethod
    def filtro_mongo(filtro):
        saida = {}
        for campo, valor in (filtro or {}).items():
            if isinstance(valor, (list, tuple, set)):
                saida[campo] = {"$in": list(valor)}
            else:
                saida[campo] = valor
        return saida

    def find(self, tabela, filtro=None, campos=None, limite=None):
        projecao = {c: 1 for c in campos} if campos else None

        def f(db):
            cursor = db[tabela].find(self.filtro_mongo(filtro), projecao)
            if limite:
                cursor = cursor.limit(int(limite))
            return [normalizar(d) for d in cursor]

        return self.rodar(f)

    def insert(self, tabela, registro):
        self.rodar(lambda db: db[tabela].insert_one(dict(registro)))

    def update(self, tabela, filtro, valores):
        return self.rodar(lambda db: db[tabela].update_many(self.filtro_mongo(filtro), {"$set": valores}).matched_count)

    def delete(self, tabela, filtro):
        return self.rodar(lambda db: db[tabela].delete_many(self.filtro_mongo(filtro)).deleted_count)

    def count(self, tabela, filtro=None):
        return self.rodar(lambda db: db[tabela].count_documents(self.filtro_mongo(filtro)))

    def aggregate(self, tabela, agrupar_por, metricas, filtro=None):
        grupo = {"_id": {g: f"${g}" for g in agrupar_por}}
        for nome, (func, campo) in metricas.items():
            func = func.lower()
            if func == "count":
                grupo[nome] = {"$sum": 1}
            elif func in ("sum", "avg", "min", "max"):
                grupo[nome] = {f"${func}": f"${campo}"}
            else:
                raise ValueError(f"funcao invalida: {func}")

        pipeline = [{"$match": self.filtro_mongo(filtro)}, {"$group": grupo}]

        def f(db):
            saida = []
            for d in db[tabela].aggregate(pipeline):
                linha = dict(d["_id"] or {})
                linha.update({k: v for k, v in d.items() if k != "_id"})
                saida.append(normalizar(linha))
            return saida

        return self.rodar(f)

    def ping(self):
        self.rodar(lambda db: db.command("ping"))
        return True

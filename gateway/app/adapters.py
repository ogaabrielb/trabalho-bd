import os

import psycopg2
import psycopg2.extras
import pymysql
from pymongo import MongoClient


# varejo
class PostgresAdapter:

    def conectar(self):
        return psycopg2.connect(
            host="postgres",
            dbname="loja",
            user=os.getenv("PG_USER"),
            password=os.getenv("PG_PASSWORD"),
        )

    def consultar(self, sql, params=None):
        conn = self.conectar()
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute(sql, params)
            return [dict(linha) for linha in cur.fetchall()]
        finally:
            conn.close()

    def executar(self, sql, params=None):
        conn = self.conectar()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
        finally:
            conn.close()


# atacado
class MySQLAdapter:

    def conectar(self):
        return pymysql.connect(
            host="mysql",
            database="loja",
            user="root",
            password=os.getenv("MYSQL_ROOT_PASSWORD"),
            cursorclass=pymysql.cursors.DictCursor,
        )

    def consultar(self, sql, params=None):
        conn = self.conectar()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        finally:
            conn.close()

    def executar(self, sql, params=None):
        conn = self.conectar()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            conn.commit()
        finally:
            conn.close()


# produtos
class MongoAdapter:

    def __init__(self):
        usuario = os.getenv("MONGO_USER")
        senha = os.getenv("MONGO_PASSWORD")
        self.cliente = MongoClient(f"mongodb://{usuario}:{senha}@mongo:27017/")
        self.db = self.cliente["loja"]

    def listar_produtos(self):
        return list(self.db.produtos.find())

    def buscar_produto(self, id_produto):
        return self.db.produtos.find_one({"_id": id_produto})
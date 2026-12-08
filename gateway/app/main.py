# varejo no postgres, atacado no mysql, produtos no mongo

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.adapters import MongoAdapter, MySQLAdapter, PostgresAdapter

app = FastAPI(title="Gateway - Loja Distribuida")

pg = PostgresAdapter()
my = MySQLAdapter()
mongo = MongoAdapter()


def banco_por_tipo(tipo):
    if tipo == "varejo":
        return pg
    if tipo == "atacado":
        return my
    raise HTTPException(400, "tipo_cliente tem que ser varejo ou atacado")


def banco_por_id(id_registro):
    # impar = varejo, par = atacado
    return pg if id_registro % 2 == 1 else my


# clientes

@app.get("/clientes")
def listar_clientes(tipo: str | None = None):
    if tipo:
        return banco_por_tipo(tipo).consultar("select * from clientes order by id_cliente")

    varejo = pg.consultar("select * from clientes")
    atacado = my.consultar("select * from clientes")
    return sorted(varejo + atacado, key=lambda c: c["id_cliente"])


@app.get("/clientes/{id_cliente}")
def buscar_cliente(id_cliente: int):
    banco = banco_por_id(id_cliente)
    resultado = banco.consultar("select * from clientes where id_cliente = %s", (id_cliente,))
    if not resultado:
        raise HTTPException(404, "cliente nao encontrado")
    return resultado[0]


class NovoCliente(BaseModel):
    id_cliente: int
    nome: str
    email: str
    tipo_cliente: str
    cidade: str | None = None
    cnpj: str | None = None


@app.post("/clientes", status_code=201)
def criar_cliente(c: NovoCliente):
    banco = banco_por_tipo(c.tipo_cliente)

    if banco_por_id(c.id_cliente) is not banco:
        raise HTTPException(400, "varejo usa id impar e atacado usa id par")

    if banco is pg:
        pg.executar(
            "insert into clientes (id_cliente, nome, email, tipo_cliente, cidade) values (%s, %s, %s, %s, %s)",
            (c.id_cliente, c.nome, c.email, c.tipo_cliente, c.cidade),
        )
    else:
        my.executar(
            "insert into clientes (id_cliente, nome, email, tipo_cliente, cidade, cnpj) values (%s, %s, %s, %s, %s, %s)",
            (c.id_cliente, c.nome, c.email, c.tipo_cliente, c.cidade, c.cnpj),
        )

    return {"msg": "cliente criado", "banco": "postgres" if banco is pg else "mysql"}


# produtos

@app.get("/produtos")
def listar_produtos():
    return mongo.listar_produtos()


@app.get("/produtos/{id_produto}")
def buscar_produto(id_produto: int):
    produto = mongo.buscar_produto(id_produto)
    if not produto:
        raise HTTPException(404, "produto nao encontrado")
    return produto


# pedidos

@app.get("/pedidos/{id_pedido}")
def buscar_pedido(id_pedido: int):
    banco = banco_por_id(id_pedido)

    pedido = banco.consultar("select * from pedidos where id_pedido = %s", (id_pedido,))
    if not pedido:
        raise HTTPException(404, "pedido nao encontrado")
    pedido = pedido[0]

    itens = banco.consultar("select * from itens_pedido where id_pedido = %s", (id_pedido,))

    for item in itens:
        produto = mongo.buscar_produto(item["id_produto"])
        item["produto"] = produto["nome"] if produto else None

    pedido["itens"] = itens
    pedido["banco"] = "postgres" if banco is pg else "mysql"
    return pedido
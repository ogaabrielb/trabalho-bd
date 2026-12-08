# gateway (mediador) do banco distribuido
# o cliente so fala com ele; quem decide onde cada dado esta e o catalogo
# aqui nao tem sql nem comando do mongo, tudo passa pelos adapters

import logging
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.adapters import NoIndisponivel
from app.catalogo import (
    ADAPTERS, adapter, completar_virtuais, dividir_vertical, entidade,
    filtro_local, fragmento_destino, fragmentos, fragmentos_relevantes,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("gateway")

app = FastAPI(title="Gateway - Loja Distribuida")
executor = ThreadPoolExecutor(max_workers=8)

HISTORICO = deque(maxlen=200)
TRANSACOES = {"confirmadas": 0, "compensadas": 0, "falha_na_compensacao": 0}


@app.exception_handler(NoIndisponivel)
def no_fora(request: Request, erro: NoIndisponivel):
    return JSONResponse(status_code=503, content={"erro": str(erro), "no": erro.no})


def registrar(operacao, nos, avisos=None):
    nos = sorted(set(nos))
    HISTORICO.append({
        "hora": datetime.now().strftime("%H:%M:%S"),
        "operacao": operacao,
        "nos_acessados": nos,
        "avisos": avisos or [],
    })
    log.info(f"[{operacao}] nos acessados: {', '.join(nos) or '-'}" + (f" | avisos: {avisos}" if avisos else ""))


def resposta(dados, nos, avisos, **extra):
    return {"total": len(dados), "nos_acessados": sorted(set(nos)), "avisos": avisos, **extra, "dados": dados}


def ler(nome, filtro=None, campos=None, limite=None, operacao=None, registrar_log=True):
    """decompoe a leitura global em leituras nos fragmentos (em paralelo) e junta (uniao)"""
    frags = fragmentos_relevantes(nome, filtro)
    local = filtro_local(nome, filtro)
    tarefas = [(f, executor.submit(adapter(f).find, f["tabela"], local, campos, limite)) for f in frags]

    dados, nos, avisos = [], [], []
    for f, tarefa in tarefas:
        nos.append(f["no"])
        try:
            for linha in tarefa.result():
                dados.append(completar_virtuais(nome, f, linha))
        except NoIndisponivel as e:
            avisos.append(f"{f['nome']} fora do ar ({f['no']}), resultado parcial")

    if registrar_log:
        registrar(operacao or f"ler {nome}", nos, avisos)
    return dados, nos, avisos


def localizar(nome, filtro, operacao):
    """acha um registro sem o cliente dizer onde ele esta; devolve (linha, fragmento)"""
    frags = fragmentos_relevantes(nome, filtro)
    local = filtro_local(nome, filtro)
    tarefas = [(f, executor.submit(adapter(f).find, f["tabela"], local)) for f in frags]

    achado, frag_achado, fora = None, None, []
    for f, tarefa in tarefas:
        try:
            linhas = tarefa.result()
            if linhas and achado is None:
                achado, frag_achado = completar_virtuais(nome, f, linhas[0]), f
        except NoIndisponivel:
            fora.append(f["no"])

    registrar(operacao, [f["no"] for f in frags], [f"{n} fora do ar" for n in fora])
    if achado is None and fora:
        raise HTTPException(503, f"nao achei nos nos disponiveis e {', '.join(fora)} esta fora do ar")
    return achado, frag_achado


def frag_irmao(nome, tipo_cliente):
    # fragmento derivado que acompanha o tipo do cliente
    return fragmento_destino(nome, {"tipo_cliente": tipo_cliente})


# ================= modelos =================

class ClienteIn(BaseModel):
    id_cliente: int
    nome: str
    email: str
    tipo_cliente: str
    cidade: str | None = None
    uf: str | None = None
    cnpj: str | None = None


class ClienteUpdate(BaseModel):
    nome: str | None = None
    email: str | None = None
    tipo_cliente: str | None = None
    cidade: str | None = None
    uf: str | None = None
    cnpj: str | None = None


class ProdutoIn(BaseModel):
    id_produto: int
    nome: str
    preco: float = Field(gt=0)
    estoque: int = Field(ge=0)
    categoria: str | None = None
    descricao: str | None = None
    especificacoes: dict = {}


class ProdutoUpdate(BaseModel):
    nome: str | None = None
    preco: float | None = Field(default=None, gt=0)
    estoque: int | None = Field(default=None, ge=0)
    categoria: str | None = None
    descricao: str | None = None
    especificacoes: dict | None = None


class AvaliacaoIn(BaseModel):
    id_avaliacao: int
    id_produto: int
    id_cliente: int
    nota: int = Field(ge=1, le=5)
    comentario: str | None = None
    data: str | None = None


class ItemIn(BaseModel):
    id_produto: int
    quantidade: int = Field(gt=0)


class PedidoIn(BaseModel):
    id_pedido: int
    id_cliente: int
    data_pedido: date | None = None
    itens: list[ItemIn] = Field(min_length=1)


class PedidoUpdate(BaseModel):
    status: str


# ================= clientes =================

@app.get("/clientes", tags=["clientes"])
def listar_clientes(tipo_cliente: str | None = None, uf: str | None = None, cidade: str | None = None, limite: int | None = None):
    filtro = {k: v for k, v in {"tipo_cliente": tipo_cliente, "uf": uf, "cidade": cidade}.items() if v}
    dados, nos, avisos = ler("Cliente", filtro, limite=limite, operacao=f"GET /clientes {filtro}")
    dados.sort(key=lambda c: c["id_cliente"])
    if limite:
        dados = dados[:limite]
    return resposta(dados, nos, avisos)


@app.get("/clientes/{id_cliente}", tags=["clientes"])
def buscar_cliente(id_cliente: int):
    cliente, _ = localizar("Cliente", {"id_cliente": id_cliente}, f"GET /clientes/{id_cliente}")
    if not cliente:
        raise HTTPException(404, "cliente nao encontrado")
    return cliente


@app.post("/clientes", status_code=201, tags=["clientes"])
def criar_cliente(c: ClienteIn):
    registro = c.model_dump()
    destino = fragmento_destino("Cliente", registro)
    if not destino:
        raise HTTPException(400, "tipo_cliente tem que ser varejo ou atacado")

    existe, _ = localizar("Cliente", {"id_cliente": c.id_cliente}, "POST /clientes (checa id)")
    if existe:
        raise HTTPException(409, "ja existe cliente com esse id")

    adapter(destino).insert(destino["tabela"], registro)
    registrar("POST /clientes", [destino["no"]])
    return {"msg": "cliente criado", "fragmento": destino["nome"], "no": destino["no"]}


@app.put("/clientes/{id_cliente}", tags=["clientes"])
def atualizar_cliente(id_cliente: int, c: ClienteUpdate):
    atual, origem = localizar("Cliente", {"id_cliente": id_cliente}, f"PUT /clientes/{id_cliente}")
    if not atual:
        raise HTTPException(404, "cliente nao encontrado")

    valores = c.model_dump(exclude_unset=True)
    if not valores:
        return atual
    novo = {**atual, **valores}
    destino = fragmento_destino("Cliente", novo)
    if not destino:
        raise HTTPException(400, "tipo_cliente tem que ser varejo ou atacado")

    if destino["nome"] == origem["nome"]:
        adapter(origem).update(origem["tabela"], {"id_cliente": id_cliente}, valores)
        registrar(f"PUT /clientes/{id_cliente}", [origem["no"]])
        return {"msg": "cliente atualizado", "no": origem["no"]}

    # mudou de tipo: o cliente troca de fragmento (e de banco)
    frag_ped = frag_irmao("Pedido", atual["tipo_cliente"])
    if adapter(frag_ped).count(frag_ped["tabela"], {"id_cliente": id_cliente}) > 0:
        raise HTTPException(409, "cliente tem pedidos, nao da pra mudar o tipo")

    adapter(destino).insert(destino["tabela"], novo)
    try:
        adapter(origem).delete(origem["tabela"], {"id_cliente": id_cliente})
    except Exception:
        adapter(destino).delete(destino["tabela"], {"id_cliente": id_cliente})  # desfaz
        raise
    registrar(f"PUT /clientes/{id_cliente} (migrou)", [origem["no"], destino["no"]])
    return {"msg": "cliente mudou de fragmento", "de": origem["nome"], "para": destino["nome"]}


@app.delete("/clientes/{id_cliente}", tags=["clientes"])
def apagar_cliente(id_cliente: int):
    atual, frag = localizar("Cliente", {"id_cliente": id_cliente}, f"DELETE /clientes/{id_cliente}")
    if not atual:
        raise HTTPException(404, "cliente nao encontrado")
    frag_ped = frag_irmao("Pedido", atual["tipo_cliente"])
    if adapter(frag_ped).count(frag_ped["tabela"], {"id_cliente": id_cliente}) > 0:
        raise HTTPException(409, "cliente tem pedidos")
    adapter(frag).delete(frag["tabela"], {"id_cliente": id_cliente})
    return {"msg": "cliente apagado", "no": frag["no"]}


# ================= produtos (fragmentacao vertical) =================

def ler_produtos(ids=None, categoria=None, limite=None, operacao="ler produtos"):
    basico_f, detalhe_f = fragmentos("Produto")
    nos, avisos = [basico_f["no"], detalhe_f["no"]], []

    if categoria:
        detalhes = adapter(detalhe_f).find(detalhe_f["tabela"], {"categoria": categoria}, limite=limite)
        ids = [d["id_produto"] for d in detalhes]
        basicos = adapter(basico_f).find(basico_f["tabela"], {"id_produto": ids})
    else:
        filtro = {"id_produto": ids} if ids is not None else None
        basicos = adapter(basico_f).find(basico_f["tabela"], filtro, limite=limite)
        try:
            ids_b = [b["id_produto"] for b in basicos]
            detalhes = adapter(detalhe_f).find(detalhe_f["tabela"], {"id_produto": ids_b})
        except NoIndisponivel:
            detalhes = []
            avisos.append("Produto_detalhe fora do ar (mongo), so os atributos basicos")

    # reconstrucao: juncao pela chave
    por_id = {d["id_produto"]: d for d in detalhes}
    dados = [{**b, **por_id.get(b["id_produto"], {})} for b in basicos]
    dados.sort(key=lambda p: p["id_produto"])
    registrar(operacao, nos, avisos)
    return dados, nos, avisos


@app.get("/produtos", tags=["produtos"])
def listar_produtos(categoria: str | None = None, limite: int | None = 50):
    dados, nos, avisos = ler_produtos(categoria=categoria, limite=limite, operacao="GET /produtos")
    return resposta(dados, nos, avisos)


@app.get("/produtos/{id_produto}", tags=["produtos"])
def buscar_produto(id_produto: int):
    dados, _, avisos = ler_produtos(ids=[id_produto], operacao=f"GET /produtos/{id_produto}")
    if not dados:
        raise HTTPException(404, "produto nao encontrado")
    return {**dados[0], "avisos": avisos} if avisos else dados[0]


@app.post("/produtos", status_code=201, tags=["produtos"])
def criar_produto(p: ProdutoIn):
    basico_f = fragmentos("Produto")[0]
    if adapter(basico_f).count(basico_f["tabela"], {"id_produto": p.id_produto}) > 0:
        raise HTTPException(409, "ja existe produto com esse id")

    # escreve nos dois nos; se o segundo falhar, desfaz o primeiro
    feitos = []
    try:
        for f, parte in dividir_vertical("Produto", p.model_dump()):
            adapter(f).insert(f["tabela"], parte)
            feitos.append(f)
    except Exception:
        for f in feitos:
            adapter(f).delete(f["tabela"], {"id_produto": p.id_produto})
        raise
    registrar("POST /produtos", [f["no"] for f in feitos])
    return {"msg": "produto criado", "fragmentos": [f["nome"] for f in feitos]}


@app.put("/produtos/{id_produto}", tags=["produtos"])
def atualizar_produto(id_produto: int, p: ProdutoUpdate):
    valores = p.model_dump(exclude_unset=True)
    feitos = []
    try:
        for f, parte in dividir_vertical("Produto", valores):
            if not parte:
                continue
            antigo = adapter(f).find(f["tabela"], {"id_produto": id_produto}, campos=list(parte))
            if not antigo:
                raise HTTPException(404, "produto nao encontrado")
            adapter(f).update(f["tabela"], {"id_produto": id_produto}, parte)
            feitos.append((f, antigo[0]))
    except Exception:
        for f, antigo in reversed(feitos):
            adapter(f).update(f["tabela"], {"id_produto": id_produto}, antigo)
        raise
    registrar(f"PUT /produtos/{id_produto}", [f["no"] for f, _ in feitos])
    return {"msg": "produto atualizado", "fragmentos": [f["nome"] for f, _ in feitos]}


@app.delete("/produtos/{id_produto}", tags=["produtos"])
def apagar_produto(id_produto: int):
    apagados = 0
    for f in fragmentos("Produto"):
        apagados += adapter(f).delete(f["tabela"], {"id_produto": id_produto})
    if not apagados:
        raise HTTPException(404, "produto nao encontrado")
    registrar(f"DELETE /produtos/{id_produto}", [f["no"] for f in fragmentos("Produto")])
    return {"msg": "produto apagado"}


# ================= avaliacoes =================

@app.get("/avaliacoes", tags=["avaliacoes"])
def listar_avaliacoes(id_produto: int | None = None, id_cliente: int | None = None, limite: int | None = 50):
    filtro = {k: v for k, v in {"id_produto": id_produto, "id_cliente": id_cliente}.items() if v is not None}
    dados, nos, avisos = ler("Avaliacao", filtro, limite=limite, operacao="GET /avaliacoes")
    return resposta(dados, nos, avisos)


@app.post("/avaliacoes", status_code=201, tags=["avaliacoes"])
def criar_avaliacao(a: AvaliacaoIn):
    frag = fragmentos("Avaliacao")[0]
    basico_f = fragmentos("Produto")[0]
    if adapter(frag).count(frag["tabela"], {"id_avaliacao": a.id_avaliacao}) > 0:
        raise HTTPException(409, "ja existe avaliacao com esse id")
    if adapter(basico_f).count(basico_f["tabela"], {"id_produto": a.id_produto}) == 0:
        raise HTTPException(404, "produto nao existe")
    cliente, _ = localizar("Cliente", {"id_cliente": a.id_cliente}, "POST /avaliacoes (checa cliente)")
    if not cliente:
        raise HTTPException(404, "cliente nao existe")

    registro = a.model_dump()
    registro["data"] = registro["data"] or date.today().isoformat()
    adapter(frag).insert(frag["tabela"], registro)
    registrar("POST /avaliacoes", [frag["no"]])
    return {"msg": "avaliacao criada", "no": frag["no"]}


@app.delete("/avaliacoes/{id_avaliacao}", tags=["avaliacoes"])
def apagar_avaliacao(id_avaliacao: int):
    frag = fragmentos("Avaliacao")[0]
    if not adapter(frag).delete(frag["tabela"], {"id_avaliacao": id_avaliacao}):
        raise HTTPException(404, "avaliacao nao encontrada")
    return {"msg": "avaliacao apagada"}


# ================= pedidos =================

@app.get("/pedidos", tags=["pedidos"])
def listar_pedidos(tipo_cliente: str | None = None, id_cliente: int | None = None, status: str | None = None, limite: int | None = 50):
    filtro = {k: v for k, v in {"tipo_cliente": tipo_cliente, "id_cliente": id_cliente, "status": status}.items() if v is not None}
    dados, nos, avisos = ler("Pedido", filtro, limite=limite, operacao=f"GET /pedidos {filtro}")
    dados.sort(key=lambda p: p["id_pedido"])
    if limite:
        dados = dados[:limite]
    return resposta(dados, nos, avisos)


@app.get("/pedidos/{id_pedido}", tags=["pedidos"])
def buscar_pedido(id_pedido: int):
    pedido, _ = localizar("Pedido", {"id_pedido": id_pedido}, f"GET /pedidos/{id_pedido}")
    if not pedido:
        raise HTTPException(404, "pedido nao encontrado")

    frag_item = frag_irmao("ItemPedido", pedido["tipo_cliente"])
    itens = adapter(frag_item).find(frag_item["tabela"], {"id_pedido": id_pedido})

    basico_f = fragmentos("Produto")[0]
    nomes = {p["id_produto"]: p["nome"] for p in adapter(basico_f).find(
        basico_f["tabela"], {"id_produto": [i["id_produto"] for i in itens]}, campos=["id_produto", "nome"])}
    for i in itens:
        i["produto"] = nomes.get(i["id_produto"])

    registrar(f"GET /pedidos/{id_pedido} (itens + produtos)", [frag_item["no"], basico_f["no"]])
    return {**pedido, "itens": itens}


@app.post("/pedidos", status_code=201, tags=["pedidos"])
def criar_pedido(p: PedidoIn, simular_falha: bool = False):
    """
    escrita em mais de um no usando SAGA:
    1) insere o pedido no fragmento do cliente (postgres ou mysql)
    2) insere os itens no mesmo no
    3) baixa o estoque no Produto_basico (postgres)
    se algum passo falhar, as compensacoes desfazem os anteriores na ordem inversa
    """
    cliente, _ = localizar("Cliente", {"id_cliente": p.id_cliente}, "POST /pedidos (acha cliente)")
    if not cliente:
        raise HTTPException(404, "cliente nao existe")

    tipo = cliente["tipo_cliente"]
    frag_ped = frag_irmao("Pedido", tipo)
    frag_item = frag_irmao("ItemPedido", tipo)
    basico_f = fragmentos("Produto")[0]

    existe, _ = localizar("Pedido", {"id_pedido": p.id_pedido}, "POST /pedidos (checa id)")
    if existe:
        raise HTTPException(409, "ja existe pedido com esse id")

    ids = [i.id_produto for i in p.itens]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "produto repetido no pedido")
    produtos = {x["id_produto"]: x for x in adapter(basico_f).find(basico_f["tabela"], {"id_produto": ids})}
    for i in p.itens:
        if i.id_produto not in produtos:
            raise HTTPException(404, f"produto {i.id_produto} nao existe")
        if produtos[i.id_produto]["estoque"] < i.quantidade:
            raise HTTPException(409, f"estoque insuficiente do produto {i.id_produto}")

    valor_total = round(sum(i.quantidade * produtos[i.id_produto]["preco"] for i in p.itens), 2)
    passos = []  # (descricao, compensacao)

    try:
        adapter(frag_ped).insert(frag_ped["tabela"], {
            "id_pedido": p.id_pedido,
            "id_cliente": p.id_cliente,
            "data_pedido": (p.data_pedido or date.today()).isoformat(),
            "status": "pendente",
            "valor_total": valor_total,
        })
        passos.append((f"inserir pedido no {frag_ped['no']}",
                       lambda: adapter(frag_ped).delete(frag_ped["tabela"], {"id_pedido": p.id_pedido})))

        for i in p.itens:
            adapter(frag_item).insert(frag_item["tabela"], {
                "id_pedido": p.id_pedido,
                "id_produto": i.id_produto,
                "quantidade": i.quantidade,
                "preco_unitario": produtos[i.id_produto]["preco"],
            })
            passos.append((f"inserir item {i.id_produto} no {frag_item['no']}",
                           lambda pid=i.id_produto: adapter(frag_item).delete(
                               frag_item["tabela"], {"id_pedido": p.id_pedido, "id_produto": pid})))

        for i in p.itens:
            antigo = produtos[i.id_produto]["estoque"]
            adapter(basico_f).update(basico_f["tabela"], {"id_produto": i.id_produto}, {"estoque": antigo - i.quantidade})
            passos.append((f"baixar estoque do produto {i.id_produto} no {basico_f['no']}",
                           lambda pid=i.id_produto, antigo=antigo: adapter(basico_f).update(
                               basico_f["tabela"], {"id_produto": pid}, {"estoque": antigo})))

        if simular_falha:
            raise RuntimeError("falha simulada depois de baixar o estoque")

        adapter(frag_ped).update(frag_ped["tabela"], {"id_pedido": p.id_pedido}, {"status": "confirmado"})

    except Exception as erro:
        desfeitos, falhas = [], []
        for descricao, compensar in reversed(passos):
            try:
                compensar()
                desfeitos.append(descricao)
            except Exception as e:
                falhas.append(f"{descricao}: {e}")

        TRANSACOES["falha_na_compensacao" if falhas else "compensadas"] += 1
        registrar(f"POST /pedidos {p.id_pedido} (saga compensada)", [frag_ped["no"], basico_f["no"]], [str(erro)])
        raise HTTPException(503 if isinstance(erro, NoIndisponivel) else 500, {
            "msg": "pedido cancelado, saga compensada",
            "erro": str(erro),
            "passos_desfeitos": desfeitos,
            "falhas_na_compensacao": falhas,
        })

    TRANSACOES["confirmadas"] += 1
    registrar(f"POST /pedidos {p.id_pedido} (saga confirmada)", [frag_ped["no"], basico_f["no"]])
    return {
        "msg": "pedido criado",
        "id_pedido": p.id_pedido,
        "valor_total": valor_total,
        "fragmento": frag_ped["nome"],
        "passos": [d for d, _ in passos],
    }


@app.put("/pedidos/{id_pedido}", tags=["pedidos"])
def atualizar_pedido(id_pedido: int, u: PedidoUpdate):
    pedido, frag = localizar("Pedido", {"id_pedido": id_pedido}, f"PUT /pedidos/{id_pedido}")
    if not pedido:
        raise HTTPException(404, "pedido nao encontrado")
    adapter(frag).update(frag["tabela"], {"id_pedido": id_pedido}, {"status": u.status})
    return {"msg": "status atualizado", "no": frag["no"]}


@app.delete("/pedidos/{id_pedido}", tags=["pedidos"])
def apagar_pedido(id_pedido: int):
    pedido, frag = localizar("Pedido", {"id_pedido": id_pedido}, f"DELETE /pedidos/{id_pedido}")
    if not pedido:
        raise HTTPException(404, "pedido nao encontrado")
    frag_item = frag_irmao("ItemPedido", pedido["tipo_cliente"])
    basico_f = fragmentos("Produto")[0]

    itens = adapter(frag_item).find(frag_item["tabela"], {"id_pedido": id_pedido})
    if pedido["status"] == "confirmado":
        # devolve o estoque
        for i in itens:
            atual = adapter(basico_f).find(basico_f["tabela"], {"id_produto": i["id_produto"]}, campos=["estoque"])
            if atual:
                adapter(basico_f).update(basico_f["tabela"], {"id_produto": i["id_produto"]},
                                         {"estoque": atual[0]["estoque"] + i["quantidade"]})
    adapter(frag_item).delete(frag_item["tabela"], {"id_pedido": id_pedido})
    adapter(frag).delete(frag["tabela"], {"id_pedido": id_pedido})
    registrar(f"DELETE /pedidos/{id_pedido}", [frag["no"], basico_f["no"]])
    return {"msg": "pedido apagado e estoque devolvido"}


# ================= consultas distribuidas =================

@app.get("/consultas/faturamento", tags=["consultas distribuidas"])
def faturamento(tipo_cliente: str | None = None):
    """agregacao em mais de um no: faturamento por mes e por tipo de cliente"""
    filtro = {"tipo_cliente": tipo_cliente} if tipo_cliente else {}
    frags = fragmentos_relevantes("Pedido", filtro)
    tarefas = [(f, executor.submit(
        adapter(f).aggregate, f["tabela"], ["mes:data_pedido"],
        {"total": ("sum", "valor_total"), "qtd": ("count", "*")}, {"status": "confirmado"})) for f in frags]

    por_tipo, por_mes, avisos = [], {}, []
    for f, tarefa in tarefas:
        try:
            parciais = tarefa.result()
        except NoIndisponivel:
            avisos.append(f"{f['nome']} fora do ar ({f['no']}), resultado parcial")
            continue
        tipo = f["predicado"]["tipo_cliente"][0]
        for linha in parciais:
            por_tipo.append({"tipo_cliente": tipo, "mes": linha["mes"],
                             "total": round(float(linha["total"] or 0), 2), "qtd": int(linha["qtd"])})
            m = por_mes.setdefault(linha["mes"], {"mes": linha["mes"], "total": 0.0, "qtd": 0})
            m["total"] = round(m["total"] + float(linha["total"] or 0), 2)
            m["qtd"] += int(linha["qtd"])

    nos = [f["no"] for f in frags]
    registrar(f"GET /consultas/faturamento {filtro}", nos, avisos)
    return {
        "nos_acessados": sorted(set(nos)),
        "avisos": avisos,
        "por_mes": sorted(por_mes.values(), key=lambda x: x["mes"]),
        "por_tipo_e_mes": sorted(por_tipo, key=lambda x: (x["mes"], x["tipo_cliente"])),
    }


@app.get("/consultas/mais-vendidos", tags=["consultas distribuidas"])
def mais_vendidos(limite: int = 10, tipo_cliente: str | None = None):
    """junta dados relacionais (itens e produtos) com o mongo (avaliacoes e categoria)"""
    filtro = {"tipo_cliente": tipo_cliente} if tipo_cliente else {}
    frags = fragmentos_relevantes("ItemPedido", filtro)
    tarefas = [(f, executor.submit(adapter(f).aggregate, f["tabela"], ["id_produto"],
                                   {"vendidos": ("sum", "quantidade")})) for f in frags]

    vendidos, avisos = {}, []
    for f, tarefa in tarefas:
        try:
            for linha in tarefa.result():
                vendidos[linha["id_produto"]] = vendidos.get(linha["id_produto"], 0) + int(linha["vendidos"])
        except NoIndisponivel:
            avisos.append(f"{f['nome']} fora do ar ({f['no']}), resultado parcial")

    top = sorted(vendidos.items(), key=lambda x: x[1], reverse=True)[:limite]
    ids = [pid for pid, _ in top]

    basico_f, detalhe_f = fragmentos("Produto")
    aval_f = fragmentos("Avaliacao")[0]
    t_nomes = executor.submit(adapter(basico_f).find, basico_f["tabela"], {"id_produto": ids}, ["id_produto", "nome"])
    t_cat = executor.submit(adapter(detalhe_f).find, detalhe_f["tabela"], {"id_produto": ids}, ["id_produto", "categoria"])
    t_notas = executor.submit(adapter(aval_f).aggregate, aval_f["tabela"], ["id_produto"],
                              {"nota_media": ("avg", "nota"), "avaliacoes": ("count", "*")}, {"id_produto": ids})

    nomes = {x["id_produto"]: x["nome"] for x in t_nomes.result()}
    try:
        categorias = {x["id_produto"]: x.get("categoria") for x in t_cat.result()}
        notas = {x["id_produto"]: x for x in t_notas.result()}
    except NoIndisponivel:
        categorias, notas = {}, {}
        avisos.append("mongo fora do ar, sem categoria e sem notas")

    dados = []
    for pid, qtd in top:
        nota = notas.get(pid, {})
        dados.append({
            "id_produto": pid,
            "nome": nomes.get(pid),
            "categoria": categorias.get(pid),
            "quantidade_vendida": qtd,
            "nota_media": round(nota["nota_media"], 2) if nota.get("nota_media") is not None else None,
            "qtd_avaliacoes": nota.get("avaliacoes", 0),
        })

    nos = [f["no"] for f in frags] + [basico_f["no"], detalhe_f["no"], aval_f["no"]]
    registrar(f"GET /consultas/mais-vendidos {filtro}", nos, avisos)
    return resposta(dados, nos, avisos)


# ================= evidencias =================

@app.get("/stats", tags=["evidencias"])
def stats():
    """quantos registros de cada fragmento estao em cada banco"""
    nos = {}
    for nome_no, ad in ADAPTERS.items():
        try:
            ad.ping()
            nos[nome_no] = "no ar"
        except Exception:
            nos[nome_no] = "fora do ar"

    tarefas = []
    for nome_ent, ent in [(n, entidade(n)) for n in ["Cliente", "Pedido", "ItemPedido", "Produto", "Avaliacao"]]:
        for f in ent["fragmentos"]:
            tarefas.append((nome_ent, ent, f, executor.submit(adapter(f).count, f["tabela"])))

    lista, por_no = [], {n: 0 for n in ADAPTERS}
    for nome_ent, ent, f, tarefa in tarefas:
        item = {"entidade": nome_ent, "tipo": ent["tipo"], "fragmento": f["nome"], "no": f["no"], "tabela": f["tabela"]}
        if "predicado" in f:
            item["predicado"] = f["predicado"]
        if "atributos" in f:
            item["atributos"] = f["atributos"]
        try:
            item["registros"] = tarefa.result()
            por_no[f["no"]] += item["registros"]
        except NoIndisponivel:
            item["registros"] = None
        lista.append(item)

    registrar("GET /stats", list(ADAPTERS))
    return {"nos": nos, "registros_por_no": por_no, "fragmentos": lista, "transacoes_multi_no": TRANSACOES}


@app.get("/validacao", tags=["evidencias"])
def validacao():
    """confere completude, disjuncao, reconstrucao e integridade entre fragmentos"""

    def por_fragmento(nome, campos):
        saida = {}
        for f in fragmentos(nome):
            saida[f["nome"]] = (f, adapter(f).find(f["tabela"], campos=campos))
        return saida

    checks = []

    def check(nome, ok, detalhe=""):
        checks.append({"verificacao": nome, "ok": bool(ok), "detalhe": detalhe})

    # horizontais
    for nome_ent, chave in [("Cliente", "id_cliente"), ("Pedido", "id_pedido")]:
        campos = [chave, "tipo_cliente"] if nome_ent == "Cliente" else [chave, "id_cliente"]
        partes = por_fragmento(nome_ent, campos)
        conjuntos = {n: {l[chave] for l in linhas} for n, (_, linhas) in partes.items()}
        nomes = list(conjuntos)
        inter = conjuntos[nomes[0]] & conjuntos[nomes[1]]
        soma = sum(len(linhas) for _, linhas in partes.values())
        uniao = set().union(*conjuntos.values())
        global_, _, _ = ler(nome_ent, campos=[chave], registrar_log=False)

        check(f"{nome_ent}: disjuncao (nenhum id em dois fragmentos)", not inter, f"{len(inter)} ids repetidos")
        check(f"{nome_ent}: reconstrucao (uniao dos fragmentos = relacao global)",
              soma == len(uniao) == len(global_),
              f"soma dos fragmentos={soma}, uniao={len(uniao)}, global pelo gateway={len(global_)}")
        dist = {n: f"{len(c)} ({100 * len(c) / max(soma, 1):.1f}%)" for n, c in conjuntos.items()}
        check(f"{nome_ent}: distribuicao", True, str(dist))

        if nome_ent == "Cliente":
            fora = [l for f, linhas in partes.values() for l in linhas
                    if l["tipo_cliente"] not in f["predicado"]["tipo_cliente"]]
            check("Cliente: completude (todo registro esta no fragmento do seu predicado)", not fora,
                  f"{len(fora)} registros fora do lugar")
            clientes_por_frag = {f["predicado"]["tipo_cliente"][0]: conjuntos[n] for n, (f, _) in partes.items()}
            todos_clientes = uniao
        else:
            ruins = 0
            for n, (f, linhas) in partes.items():
                ids_cli = clientes_por_frag[f["predicado"]["tipo_cliente"][0]]
                ruins += sum(1 for l in linhas if l["id_cliente"] not in ids_cli)
            check("Pedido: fragmentacao derivada (pedido no mesmo no do cliente)", ruins == 0, f"{ruins} pedidos orfaos")
            pedidos_por_frag = {f["predicado"]["tipo_cliente"][0]: conjuntos[n] for n, (f, _) in partes.items()}

    # itens
    basico_f, detalhe_f = fragmentos("Produto")
    ids_basico = {l["id_produto"] for l in adapter(basico_f).find(basico_f["tabela"], campos=["id_produto"])}
    ids_detalhe = {l["id_produto"] for l in adapter(detalhe_f).find(detalhe_f["tabela"], campos=["id_produto"])}

    ruins_ped, ruins_prod, total_itens = 0, 0, 0
    for n, (f, linhas) in por_fragmento("ItemPedido", ["id_pedido", "id_produto"]).items():
        ids_ped = pedidos_por_frag[f["predicado"]["tipo_cliente"][0]]
        total_itens += len(linhas)
        ruins_ped += sum(1 for l in linhas if l["id_pedido"] not in ids_ped)
        ruins_prod += sum(1 for l in linhas if l["id_produto"] not in ids_basico)
    check("ItemPedido: fragmentacao derivada (item no mesmo no do pedido)", ruins_ped == 0, f"{ruins_ped} de {total_itens}")
    check("ItemPedido: integridade com Produto (outro no)", ruins_prod == 0, f"{ruins_prod} itens com produto inexistente")

    # vertical
    check("Produto: reconstrucao vertical (mesmas chaves nos dois fragmentos, juncao sem perda)",
          ids_basico == ids_detalhe,
          f"basico={len(ids_basico)}, detalhe={len(ids_detalhe)}, so no basico={len(ids_basico - ids_detalhe)}, so no detalhe={len(ids_detalhe - ids_basico)}")

    # avaliacoes
    aval_f = fragmentos("Avaliacao")[0]
    avals = adapter(aval_f).find(aval_f["tabela"], campos=["id_produto", "id_cliente", "nota"])
    check("Avaliacao: produto existe", all(a["id_produto"] in ids_basico for a in avals))
    check("Avaliacao: cliente existe", all(a["id_cliente"] in todos_clientes for a in avals))
    check("Avaliacao: nota entre 1 e 5", all(1 <= a["nota"] <= 5 for a in avals))

    registrar("GET /validacao", list(ADAPTERS))
    return {"tudo_ok": all(c["ok"] for c in checks), "verificacoes": checks}


@app.get("/log", tags=["evidencias"])
def ver_log(limite: int = 30):
    """ultimas operacoes e quais nos cada uma acessou"""
    return list(HISTORICO)[-limite:][::-1]


@app.get("/catalogo", tags=["evidencias"])
def ver_catalogo():
    from app.catalogo import CATALOGO
    return CATALOGO

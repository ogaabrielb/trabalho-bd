# gera os dados com faker e insere tudo PELO GATEWAY (nunca direto no banco)
# rodar: docker compose exec gateway python scripts/carga.py

import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

from faker import Faker

URL = os.getenv("GATEWAY_URL", "http://localhost:8000")

N_CLIENTES = 3000
N_PRODUTOS = 200
N_PEDIDOS = 3000
N_AVALIACOES = 1500

fake = Faker("pt_BR")
Faker.seed(42)
random.seed(42)

# uf com peso parecido com a populacao (pra distribuicao ficar plausivel)
UFS = {"SP": 22, "MG": 10, "RJ": 8, "BA": 7, "PR": 6, "RS": 5, "PE": 5, "CE": 5, "PA": 4,
       "SC": 4, "GO": 3, "MA": 3, "AM": 2, "PB": 2, "ES": 2, "RN": 2, "MT": 2, "AL": 2,
       "PI": 2, "DF": 2, "MS": 1, "SE": 1, "RO": 1, "TO": 1, "AC": 1, "AP": 1, "RR": 1}

CATEGORIAS = {
    "eletronicos": (["Fone Bluetooth", "Caixa de Som", "Carregador", "Mouse", "Teclado", "Webcam"],
                    lambda: {"cor": random.choice(["preto", "branco", "azul"]), "garantia_meses": random.choice([3, 6, 12]),
                             "bateria_h": random.randint(5, 40)}),
    "vestuario": (["Camiseta", "Bermuda", "Moletom", "Meia", "Bone", "Jaqueta"],
                  lambda: {"tamanhos": random.sample(["PP", "P", "M", "G", "GG"], 3), "tecido": random.choice(["algodao", "poliester", "malha"])}),
    "casa": (["Caneca", "Panela", "Toalha", "Luminaria", "Organizador", "Garrafa Termica"],
             lambda: {"material": random.choice(["ceramica", "inox", "plastico", "vidro"]), "capacidade_ml": random.choice([300, 500, 750, 1000])}),
    "mercearia": (["Cafe", "Arroz", "Feijao", "Azeite", "Biscoito", "Achocolatado"],
                  lambda: {"peso_g": random.choice([250, 500, 1000, 5000]), "validade_dias": random.randint(90, 720)}),
    "papelaria": (["Caderno", "Caneta", "Mochila", "Estojo", "Agenda", "Marca Texto"],
                  lambda: {"folhas": random.choice([96, 160, 200]), "cor": random.choice(["azul", "preto", "vermelho"])}),
}

COMENTARIOS = {
    5: ["Excelente, recomendo", "Chegou rapido e muito bom", "Melhor compra que fiz"],
    4: ["Muito bom", "Bom custo beneficio", "Gostei, mas a entrega demorou"],
    3: ["Razoavel", "Cumpre o que promete", "Esperava um pouco mais"],
    2: ["Qualidade fraca", "Veio diferente da foto"],
    1: ["Pessimo", "Chegou com defeito"],
}


def post(caminho, dados):
    req = urllib.request.Request(URL + caminho, data=json.dumps(dados).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def get(caminho):
    with urllib.request.urlopen(URL + caminho, timeout=60) as r:
        return json.loads(r.read())


def enviar(nome, caminho, registros):
    inicio, erros = time.time(), 0
    for n, reg in enumerate(registros, 1):
        status, resp = post(caminho, reg)
        if status >= 300:
            erros += 1
            if erros <= 5:
                print(f"  erro {status} em {nome}: {resp}")
        if n % 500 == 0:
            print(f"  {nome}: {n}/{len(registros)}")
    print(f"{nome}: {len(registros) - erros} ok, {erros} erros ({time.time() - inicio:.1f}s)")


def gerar_clientes():
    clientes = []
    ufs, pesos = list(UFS), list(UFS.values())
    for i in range(1, N_CLIENTES + 1):
        atacado = random.random() < 0.25
        clientes.append({
            "id_cliente": i,
            "nome": fake.company() if atacado else fake.name(),
            "email": f"cliente{i}@{fake.free_email_domain()}",
            "tipo_cliente": "atacado" if atacado else "varejo",
            "cidade": fake.city(),
            "uf": random.choices(ufs, pesos)[0],
            "cnpj": fake.cnpj() if atacado else None,
        })
    return clientes


def gerar_produtos():
    produtos = []
    for i in range(1, N_PRODUTOS + 1):
        categoria = random.choice(list(CATEGORIAS))
        nomes, specs = CATEGORIAS[categoria]
        nome = f"{random.choice(nomes)} {fake.last_name()} {random.choice(['Basic', 'Plus', 'Pro', 'Max', ''])}".strip()
        produtos.append({
            "id_produto": i,
            "nome": nome,
            "preco": round(random.uniform(5, 400), 2),
            "estoque": random.randint(3000, 20000),
            "categoria": categoria,
            "descricao": fake.sentence(nb_words=12),
            "especificacoes": specs(),
        })
    return produtos


def gerar_pedidos(clientes):
    pedidos = []
    inicio = date(2026, 1, 1)
    for i in range(1, N_PEDIDOS + 1):
        cli = random.choice(clientes)
        atacado = cli["tipo_cliente"] == "atacado"
        prods = random.sample(range(1, N_PRODUTOS + 1), random.randint(1, 4))
        pedidos.append({
            "id_pedido": i,
            "id_cliente": cli["id_cliente"],
            "data_pedido": (inicio + timedelta(days=random.randint(0, 333))).isoformat(),
            "itens": [{"id_produto": p, "quantidade": random.randint(10, 60) if atacado else random.randint(1, 3)} for p in prods],
        })
    return pedidos


def gerar_avaliacoes():
    avaliacoes = []
    for i in range(1, N_AVALIACOES + 1):
        nota = random.choices([1, 2, 3, 4, 5], [5, 8, 17, 35, 35])[0]
        avaliacoes.append({
            "id_avaliacao": i,
            "id_produto": random.randint(1, N_PRODUTOS),
            "id_cliente": random.randint(1, N_CLIENTES),
            "nota": nota,
            "comentario": random.choice(COMENTARIOS[nota]),
            "data": (date(2026, 1, 1) + timedelta(days=random.randint(0, 333))).isoformat(),
        })
    return avaliacoes


if __name__ == "__main__":
    print(f"gateway: {URL}")
    clientes = gerar_clientes()
    enviar("clientes", "/clientes", clientes)
    enviar("produtos", "/produtos", gerar_produtos())
    enviar("pedidos", "/pedidos", gerar_pedidos(clientes))
    enviar("avaliacoes", "/avaliacoes", gerar_avaliacoes())

    print("\n=== stats ===")
    s = get("/stats")
    for f in s["fragmentos"]:
        print(f"  {f['fragmento']:<20} {f['no']:<9} {f['registros']}")
    print("  por no:", s["registros_por_no"])

    print("\n=== validacao ===")
    v = get("/validacao")
    for c in v["verificacoes"]:
        print(f"  [{'ok' if c['ok'] else 'FALHOU'}] {c['verificacao']} {c['detalhe']}")
    sys.exit(0 if v["tudo_ok"] else 1)

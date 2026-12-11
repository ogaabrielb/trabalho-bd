# Trabalho BD2 - Banco de Dados Distribuído

Loja (e-commerce) com os dados espalhados em 3 SGBDs no Docker (PostgreSQL, MySQL e MongoDB) e um gateway em FastAPI que funciona como servidor lógico (mediador + adapters). O cliente só acessa o gateway e não sabe em qual banco cada dado está.

## Fragmentação e alocação

| Entidade | Tipo | Fragmento | Nó |
|---|---|---|---|
| Cliente | horizontal primária | Cliente_varejo = σ tipo_cliente='varejo' (Cliente) | PostgreSQL |
| | | Cliente_atacado = σ tipo_cliente='atacado' (Cliente) | MySQL |
| Pedido | horizontal derivada | Pedido_varejo = Pedido ⋉ Cliente_varejo | PostgreSQL |
| | | Pedido_atacado = Pedido ⋉ Cliente_atacado | MySQL |
| ItemPedido | horizontal derivada | ItemPedido_varejo = ItemPedido ⋉ Pedido_varejo | PostgreSQL |
| | | ItemPedido_atacado = ItemPedido ⋉ Pedido_atacado | MySQL |
| Produto | vertical | Produto_basico = π id_produto, nome, preco, estoque (Produto) | PostgreSQL |
| | | Produto_detalhe = π id_produto, categoria, descricao, especificacoes (Produto) | MongoDB |
| Avaliacao | não fragmentada | Avaliacao | MongoDB |

O catálogo global está em `gateway/app/catalogo.json`.

## Como rodar

1. Copiar o `.env.example` para `.env` (no Windows: `copy .env.example .env`)
2. Subir tudo:

```
docker compose up -d --build
```

3. Carregar os dados (gerados com Faker e inseridos **pelo gateway**):

```
docker compose exec gateway python scripts/carga.py
```

4. Abrir http://localhost:8000/docs

Só a porta 8000 (gateway) fica aberta. Os bancos não têm porta publicada.

## Rotas principais

| Rota | O que faz |
|---|---|
| `GET/POST/PUT/DELETE /clientes` | CRUD de cliente; o gateway decide o nó pelo tipo_cliente |
| `GET/POST/PUT/DELETE /produtos` | CRUD de produto; junta/separa os fragmentos verticais |
| `GET/POST/PUT/DELETE /pedidos` | `POST` usa saga: pedido + itens + baixa de estoque (2 nós) |
| `GET/POST/DELETE /avaliacoes` | avaliações no MongoDB |
| `GET /consultas/faturamento` | agregação por mês somando os dois nós |
| `GET /consultas/mais-vendidos` | itens (PostgreSQL + MySQL) + nota média (MongoDB) |
| `GET /stats` | registros de cada fragmento em cada nó |
| `GET /validacao` | prova de completude, disjunção e reconstrução |
| `GET /log` | quais nós cada operação acessou |

Exemplo de otimização de localização: `GET /clientes?tipo_cliente=atacado` acessa só o MySQL. Sem o filtro, acessa os dois.

## Consultar cada nó direto

```
docker compose exec postgres psql -U loja -d loja -c "select tipo_cliente, count(*) from clientes group by tipo_cliente;"
docker compose exec mysql mysql -uroot -psenha123 loja -e "select tipo_cliente, count(*) from clientes group by tipo_cliente;"
docker compose exec mongo mongosh -u loja -p senha123 --quiet --eval "db.getSiblingDB('loja').produtos_detalhe.countDocuments()"
```

## Teste de falha

```
docker compose stop mysql
```

- `GET /clientes` devolve só os clientes de varejo, com aviso de resultado parcial
- `GET /clientes?tipo_cliente=varejo` continua normal (nem passa pelo MySQL)
- `POST /pedidos` de cliente atacado devolve erro 503
- `GET /stats` mostra o MySQL fora do ar

Para voltar: `docker compose start mysql`. O gateway reconecta sozinho.

Para testar a compensação da saga sem derrubar nada: `POST /pedidos?simular_falha=true`.
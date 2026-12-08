-- no postgres: fragmentos de varejo + produto_basico

-- cliente_varejo = σ tipo_cliente = 'varejo' (cliente)
create table clientes (
    id_cliente   integer primary key,
    nome         varchar(100) not null,
    email        varchar(120) not null unique,
    tipo_cliente varchar(10)  not null check (tipo_cliente = 'varejo'),
    cidade       varchar(80),
    uf           char(2),
    cnpj         varchar(18)
);

-- pedido_varejo = pedido ⋉ cliente_varejo (derivada)
create table pedidos (
    id_pedido   integer primary key,
    id_cliente  integer not null references clientes(id_cliente),
    data_pedido date not null,
    status      varchar(20) not null default 'pendente',
    valor_total numeric(12,2) not null default 0
);

-- itempedido_varejo = itempedido ⋉ pedido_varejo (derivada)
create table itens_pedido (
    id_pedido      integer not null references pedidos(id_pedido),
    id_produto     integer not null,
    quantidade     integer not null check (quantidade > 0),
    preco_unitario numeric(10,2) not null,
    primary key (id_pedido, id_produto)
);

-- produto_basico = π id_produto, nome, preco, estoque (produto)
create table produtos (
    id_produto integer primary key,
    nome       varchar(120) not null,
    preco      numeric(10,2) not null check (preco > 0),
    estoque    integer not null check (estoque >= 0)
);

create index idx_pedidos_cliente on pedidos(id_cliente);
create index idx_pedidos_data on pedidos(data_pedido);
create index idx_itens_produto on itens_pedido(id_produto);

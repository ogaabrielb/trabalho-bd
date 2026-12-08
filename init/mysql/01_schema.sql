-- no mysql: fragmentos de atacado

-- cliente_atacado = selecao tipo_cliente = 'atacado' (cliente)
create table clientes (
    id_cliente   int primary key,
    nome         varchar(100) not null,
    email        varchar(120) not null unique,
    tipo_cliente varchar(10)  not null,
    cidade       varchar(80),
    uf           char(2),
    cnpj         varchar(18),
    check (tipo_cliente = 'atacado')
);

-- pedido_atacado = pedido semijuncao cliente_atacado (derivada)
create table pedidos (
    id_pedido   int primary key,
    id_cliente  int not null,
    data_pedido date not null,
    status      varchar(20) not null default 'pendente',
    valor_total decimal(12,2) not null default 0,
    foreign key (id_cliente) references clientes(id_cliente),
    index idx_pedidos_data (data_pedido)
);

-- itempedido_atacado = itempedido semijuncao pedido_atacado (derivada)
-- id_produto aponta pro produto_basico que fica no postgres (o gateway confere)
create table itens_pedido (
    id_pedido      int not null,
    id_produto     int not null,
    quantidade     int not null check (quantidade > 0),
    preco_unitario decimal(10,2) not null,
    primary key (id_pedido, id_produto),
    foreign key (id_pedido) references pedidos(id_pedido),
    index idx_itens_produto (id_produto)
);

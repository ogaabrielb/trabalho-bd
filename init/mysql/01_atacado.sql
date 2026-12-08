-- fragmento atacado (mysql)
-- clientes do tipo atacado e seus pedidos

create table clientes (
    id_cliente   int primary key,
    nome         varchar(100) not null,
    email        varchar(100) not null unique,
    tipo_cliente varchar(10) not null default 'atacado',
    cidade       varchar(60),
    cnpj         varchar(18),
    check (tipo_cliente = 'atacado')
);

create table pedidos (
    id_pedido    int primary key,
    id_cliente   int not null,
    data_pedido  date not null default (current_date),
    status       varchar(20) not null default 'aberto',
    valor_total  decimal(10,2) not null default 0,
    foreign key (id_cliente) references clientes(id_cliente)
);

create table itens_pedido (
    id_pedido      int not null,
    id_produto     int not null, -- produto fica no mongodb
    quantidade     int not null check (quantidade > 0),
    preco_unitario decimal(10,2) not null,
    primary key (id_pedido, id_produto),
    foreign key (id_pedido) references pedidos(id_pedido)
);

-- dados de exemplo (ids pares para atacado)
insert into clientes values
    (2, 'mercadinho bom preco', 'compras@bompreco.com', 'atacado', 'fortaleza', '12.345.678/0001-90'),
    (4, 'distribuidora norte', 'contato@dnorte.com', 'atacado', 'caucaia', '98.765.432/0001-10');

insert into pedidos values
    (102, 2, '2026-12-01', 'pago', 2392.00),
    (104, 4, '2026-12-03', 'aberto', 625.00);

insert into itens_pedido values
    (102, 1, 100, 23.92),
    (104, 2, 50, 12.50);

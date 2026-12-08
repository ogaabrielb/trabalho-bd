-- fragmento varejo (postgresql)
-- clientes do tipo varejo e seus pedidos

create table clientes (
    id_cliente   integer primary key,
    nome         varchar(100) not null,
    email        varchar(100) not null unique,
    tipo_cliente varchar(10) not null default 'varejo' check (tipo_cliente = 'varejo'),
    cidade       varchar(60)
);

create table pedidos (
    id_pedido    integer primary key,
    id_cliente   integer not null references clientes(id_cliente),
    data_pedido  date not null default current_date,
    status       varchar(20) not null default 'aberto',
    valor_total  numeric(10,2) not null default 0
);

create table itens_pedido (
    id_pedido      integer not null references pedidos(id_pedido),
    id_produto     integer not null, -- produto fica no mongodb
    quantidade     integer not null check (quantidade > 0),
    preco_unitario numeric(10,2) not null,
    primary key (id_pedido, id_produto)
);

-- dados de exemplo (ids impares para varejo)
insert into clientes values
    (1, 'ana souza', 'ana@email.com', 'varejo', 'fortaleza'),
    (3, 'bruno lima', 'bruno@email.com', 'varejo', 'sobral'),
    (5, 'carla mendes', 'carla@email.com', 'varejo', 'juazeiro do norte');

insert into pedidos values
    (101, 1, '2026-12-01', 'pago', 59.80),
    (103, 3, '2026-12-02', 'aberto', 12.50);

insert into itens_pedido values
    (101, 1, 2, 29.90),
    (103, 2, 1, 12.50);

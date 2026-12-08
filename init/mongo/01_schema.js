// no mongo: produto_detalhe (fragmento vertical) e avaliacoes
db = db.getSiblingDB("loja");

// produto_detalhe = π id_produto, categoria, descricao, especificacoes (produto)
db.createCollection("produtos_detalhe");
db.produtos_detalhe.createIndex({ id_produto: 1 }, { unique: true });
db.produtos_detalhe.createIndex({ categoria: 1 });

db.createCollection("avaliacoes");
db.avaliacoes.createIndex({ id_avaliacao: 1 }, { unique: true });
db.avaliacoes.createIndex({ id_produto: 1 });

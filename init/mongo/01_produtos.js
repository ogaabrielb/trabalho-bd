// catálogo de produtos (mongodb), compartilhado pelos dois fragmentos
db = db.getSiblingDB("loja");

db.produtos.insertMany([
  {
    _id: 1,
    nome: "camiseta básica",
    categoria: "vestuario",
    preco_varejo: 29.90,
    preco_atacado: 23.92,
    estoque: 500,
    atributos: { tamanhos: ["p", "m", "g"], cor: "branca" }
  },
  {
    _id: 2,
    nome: "caneca personalizada",
    categoria: "utilidades",
    preco_varejo: 12.50,
    preco_atacado: 12.50,
    estoque: 300,
    atributos: { material: "ceramica", capacidade_ml: 350 }
  },
  {
    _id: 3,
    nome: "fone bluetooth",
    categoria: "eletronicos",
    preco_varejo: 149.90,
    preco_atacado: 119.90,
    estoque: 80,
    atributos: { bateria_h: 20, cor: "preto" }
  }
]);

# Edital de TI

Reúne licitações de tecnologia abertas (federais, estaduais e municipais) e avisa todo dia só o que combina com o perfil da empresa.

## O que faz

- Coleta compras no Compras.gov.br e no PNCP e separa as que são de TI.
- Filtra por estado, cidade, categoria e valor, e ordena por preço ou prazo.
- Mostra o objeto e os itens completos, com quantidade e preço.
- Avisa por notificação do navegador e, se configurado, por e-mail.
- Controla conta, teste grátis e assinatura pelo Asaas.

No ar em https://edital.vinco.dev.br

## Como rodar

Precisa de Docker com Compose.

```bash
cp .env.exemplo .env   # troque as senhas
docker compose up -d --build --wait
```

Abra http://localhost:8106. O e-mail do administrador está em `app/banco.py` (`EMAIL_ADMIN`) e a senha é a `ACESSO_SENHA` do `.env`.

## Organização

Python 3.13, FastAPI e PostgreSQL, com HTML gerado no servidor e JavaScript sem framework. Dentro de `app/`:

- `coleta.py` e `pncp.py`: leitura das fontes públicas.
- `objeto.py`: decide o que é TI.
- `consulta.py`: filtros, ordem e texto dos itens.
- `principal.py`: rotas e rotinas. `paginas.py`: HTML das páginas públicas.
- `pagamento.py`: cobrança pelo Asaas. `tela/`: CSS, JavaScript e imagens.

Os avisos internos vão para um n8n opcional (`N8N_URL`). Os testes em `testes/` foram feitos para o servidor de produção e usam os caminhos e nomes de contêiner de lá.

## Avisos

Os dados das licitações são públicos e vêm do Compras.gov.br e do PNCP. Confira sempre o edital oficial.

Código publicado para consulta, sem licença de uso: todos os direitos reservados. As fontes seguem a SIL Open Font License (texto em `app/tela/`), e os ícones são do Lucide, licença ISC.

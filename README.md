# Assistente ANTT · MVP interno

[Plano e andamento](PLAN.md) · Primeira entrega de configuração e diagnóstico.
O chat e a ingestão serão implementados nas próximas etapas.

## Diagnóstico com Python 3.12

Em ambiente virtual ativo, execute `python -m pip install -r requirements.txt pytest` e `python -m pytest -q`. Os testes usam dados fictícios.

Para a verificação real, configure as três variáveis de .env.example em um gerenciador de segredos do ambiente ou em .env local ignorado pelo Git. Use a URL HTTPS do projeto Supabase, a chave publicável sb_publishable_ e a chave do Google AI Studio. Reserve a chave administrativa para a ingestão futura. Nunca cole credenciais no chat ou no repositório.

Execute `python -m src.check` na raiz. O comando consulta Supabase Auth e o catálogo Gemini. Código 0 indica sucesso, 1 indica falha de serviço ou catálogo incompatível e 2 indica configuração inválida. A listagem de modelos não garante cota disponível. O exemplo TOML é para o futuro deploy no Streamlit.

## Persistência

Em projeto Supabase novo, aplicar uma vez `sql/001_storage.sql` no editor SQL. Conferir políticas preexistentes de Storage, pois permissões adicionais podem liberar os objetos. Em ambiente administrativo isolado, configurar SUPABASE_URL e SUPABASE_SECRET_KEY e executar `python -m src.buckets`. Nunca usar a chave administrativa no Streamlit.

A consulta exige sessão Supabase Auth com app_metadata.antt_reader definido como true por um administrador. Só documentos ready são visíveis. O login do Streamlit ainda precisa ser integrado. Até confirmar o modelo Gemini, o vetor aceita dimensões variáveis. Filtrar por embedding_model e embedding_dim antes de calcular distâncias.

Para reproduzir o teste de políticas, executar apenas em PostgreSQL descartável vazio com pgvector disponível e usuário administrador.

```sh
psql -v ON_ERROR_STOP=1 -f tests/mock_supabase.sql -f sql/001_storage.sql -f tests/storage.sql
```

Os testes simulam Auth e Storage. Nunca executar os scripts de teste no projeto real.

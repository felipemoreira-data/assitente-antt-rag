# Assistente ANTT · MVP interno

[Plano e andamento](PLAN.md) · Primeira entrega de configuração e diagnóstico.
O chat e a ingestão serão implementados nas próximas etapas.

## Diagnóstico com Python 3.12

Em ambiente virtual ativo, execute `python -m pip install -r requirements.txt pytest` e `python -m pytest -q`. Os testes usam dados fictícios.

Para a verificação real, configure as três variáveis de .env.example em um gerenciador de segredos do ambiente ou em .env local ignorado pelo Git. Use a URL HTTPS do projeto Supabase, a chave publicável sb_publishable_ e a chave do Google AI Studio. Reserve a chave administrativa para a ingestão futura. Nunca cole credenciais no chat ou no repositório.

Execute `python -m src.check` na raiz. O comando consulta Supabase Auth e o catálogo Gemini. Código 0 indica sucesso, 1 indica falha de serviço ou catálogo incompatível e 2 indica configuração inválida. A listagem de modelos não garante cota disponível. O exemplo TOML é para o futuro deploy no Streamlit.

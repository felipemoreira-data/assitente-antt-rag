# Assistente ANTT · MVP interno

[Plano e andamento](PLAN.md)

## Limite do chat

Aplique `sql/006_chat_budget.sql` e depois `sql/008_chat_remaining.sql` antes de atualizar a interface. O Supabase reserva até 50 pedidos por conta por dia, com renovação à meia-noite de Brasília. Perguntas e publicações dividem a cota. Falhas após a reserva e buscas sem evidência também contam. O contador guarda apenas UUID, data e total. Se a verificação falhar, o chat não chama os provedores. O limite não garante disponibilidade da cota global do provedor.

## Interface Streamlit

Instale as dependências conforme a seção abaixo. Configure .streamlit/secrets.toml a partir do exemplo ou use variáveis de ambiente. Defina GEMINI_GENERATION_MODEL e, para busca híbrida, o mesmo modelo e dimensão do índice. Mantenha a chave administrativa fora do servidor web. Execute `streamlit run app.py`.

O acesso exige e-mail e senha do Supabase Auth e a permissão booleana app_metadata.antt_reader=true concedida por um administrador. Somente relatórios publicados aparecem. A interface guarda até 20 interações na sessão e limpa o histórico ao trocar de atividade, seleção ou sair. Até três trocas recentes com respostas validadas podem seguir para os provedores de geração, limitadas a 400 caracteres da pergunta e 800 da resposta por troca. Em perguntas de continuação detectadas por expressões em português, a busca também recebe contexto. Cada resposta precisa citar trechos recuperados na consulta atual. A aplicação não grava a conversa no banco. A resposta aparece inteira após a validação das citações. O link abre o PDF original no gov.br.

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

## Ingestão manual

Execute `python ingest.py` para baixar os oito PDFs oficiais ou acrescente `--reports 1 3` para selecionar relatórios. Use `--local pasta` para ler PDFs confiáveis numerados de 1.pdf a 8.pdf sem acessar o gov.br. A opção local pressupõe que a numeração corresponde às fontes oficiais.

Cada pasta em data/ usa o SHA-256 do PDF e contém original.pdf, metadados e pages-v1.json com texto, tabelas delimitadas por linhas, coordenadas de imagens e regiões vetoriais candidatas. Páginas com pouco texto são sinalizadas para revisão. Resultados visuais e OCR dependem da etapa 04. Execute apenas uma ingestão por vez.

Com as credenciais administrativas descritas acima, acrescente `--upload` para provisionar buckets privados, gravar PDFs e cadastrar documentos pendentes. O JSON permanece local. A publicação depende da indexação posterior. Repita com os números que falharam se o comando encerrar com código 1.

## Análise visual local

Após a ingestão, substitua HASH pelo identificador impresso para o relatório.
Execute `python -m src.vision data/HASH --limit 1` para renderizar uma página candidata em vision/ sem chamar o Gemini. A página inteira preserva legendas e eixos. O filtro considera imagens, regiões vetoriais, tabelas e páginas com pouco texto. Pode incluir ilustrações decorativas e perder figuras pequenas.

Para ativar a análise opcional, defina ENABLE_VISION=true. Configure GEMINI_API_KEY e GEMINI_VISION_MODEL com um modelo Flash disponível no projeto e acrescente `--gemini` para enviar a imagem pública e gerar JSON por página. Valide uma amostra antes de remover o limite. Sem limite, cada página candidata sem cache pode consumir uma chamada. O limite seleciona as primeiras páginas, inclusive as já processadas. O cache usa imagem, prompt e modelo. Execute uma instância por vez. Confira valores e limitações contra o PNG antes da indexação. Resultados permanecem locais.

## Índice de texto e tabelas

Execute `python -m src.indexing data/HASH` após a ingestão, substituindo HASH pelo identificador do PDF. Aceita várias pastas. Gera chunks.json localmente sem analisar imagens. O tamanho de 600 unidades e a sobreposição textual de 100 usam uma aproximação por caracteres, palavras e pontuação. Tabelas longas repetem o cabeçalho e podem ter linhas divididas. O texto da página pode incluir os mesmos dados.

Com GEMINI_API_KEY, GEMINI_EMBEDDING_MODEL compatível com RETRIEVAL_DOCUMENT e EMBEDDING_DIM (proposta inicial 768), acrescente --embed para usar a API em lotes de até 16. Validar a cota e a dimensão antes do processamento completo. O cache local distingue conteúdo, modelo e dimensão.

Para publicação, aplicar antes sql/002_publish.sql uma vez no Supabase. Após ingestão com --upload, usar --embed --publish com credenciais administrativas isoladas. Executar uma instância por vez, mantendo o mesmo modelo, dimensão e segmentação ao retomar. A função SQL troca a versão disponível após verificar quantidade e consistência dos vetores. Documentos ready são preservados. tests/publish.sql destina-se apenas ao banco descartável com as duas migrações.

## Busca híbrida

Após as duas primeiras migrações, aplicar sql/003_search.sql uma vez. Usar src.retrieval.retrieve com a sessão Supabase autenticada do leitor, pergunta e lista de UUIDs dos documentos. Seleção vazia não consulta o banco. Sem cliente de IA, a busca usa apenas termos em português. Para combinar resultados, passar ai, model e dim compatíveis com a indexação. Falhas do provedor são propagadas ao chamador.

Aplique `sql/010_ranked_context.sql` após as migrações anteriores e antes de atualizar o chat. A RPC ranked_context filtra documentos disponíveis e autorizados, pondera termos pela frequência no conjunto selecionado e combina até 30 candidatos por método com RRF (constante 20). Quando a consulta menciona vários relatórios, o limite de candidatos vale por documento e a busca intercala seus resultados. A RPC reduz repetições, pode incluir até duas continuações de página e retorna até 12 trechos. A pontuação é relativa e pode ser nula em continuações. Para testar em banco descartável vazio com pgvector, execute tests/mock_supabase.sql, sql/001_storage.sql, sql/010_ranked_context.sql e tests/ranked_context.sql nessa ordem.

## Respostas e rascunhos

Use src.generation.ask com a sessão autenticada, cliente Gemini, pergunta e IDs dos relatórios. Passe GEMINI_GENERATION_MODEL como model e, para busca híbrida, GEMINI_EMBEDDING_MODEL como embedding_model e a dimensão do índice como dim. Use mode="answer" para consultas ou mode="post" para redes sociais.

A resposta traz text, sources e status. Exiba o texto após validar o resultado completo. Cada referência inclui título, página, URL de origem e trechos literais. O status insufficient indica ausência de evidências e unverified indica resposta inválida ou citação sem correspondência. Falhas de conexão devem ser tratadas separadamente pela interface. Conferir se a passagem sustenta a conclusão ainda exige avaliação factual.

## Ingestão manual no GitHub Actions

Em Settings → Secrets and variables → Actions, cadastre como Repository secrets SUPABASE_URL, SUPABASE_SECRET_KEY (sb_secret_ exclusiva para ingestão) e GEMINI_API_KEY. Restrinja escrita no repositório a pessoas de confiança e revise alterações nos workflows antes de integrá-las. A chave administrativa ignora RLS. Nunca use essa chave no Streamlit.

Após integrar o workflow na main, abra Actions → Importar relatórios ANTT → Run workflow. Selecione main e confirme no AI Studio a disponibilidade de um modelo compatível com RETRIEVAL_DOCUMENT e 768 dimensões. Use o mesmo identificador no Streamlit. O valor sugerido precisa ser validado no projeto. Comece pelo relatório 7. Verifique o status ready e a contagem de trechos antes de selecionar todos. A ingestão não gera respostas nem processa imagens.

Em caso de falha, verifique a cota e repita a execução com o mesmo modelo. O processo baixa e extrai os PDFs novamente, ignora versões publicadas e retoma os trechos pendentes após verificar os dados do banco. Lotes de até 16 trechos são gravados antes do próximo pedido. Um lote interrompido antes da gravação pode consumir cota novamente. Se o conteúdo parcial divergir, a execução para para revisão. Evite executar ingestão local e remota ao mesmo tempo.

## Carga diária

Aplicar sql/005_ingestion_budget.sql antes de ativar o workflow. O GitHub agenda a execução às 09h UTC (06h de Brasília), sujeita a atrasos. Relatórios publicados são ignorados pelo agendamento. Quando o acervo estiver completo, a verificação diária continuará sem downloads dos PDFs ou chamadas ao Gemini. A execução manual continua disponível para atualizações.

O contador compartilhado das execuções do Actions reserva até 900 trechos por dia do Pacífico. Há 20 segundos entre lotes. Reservas não são devolvidas em caso de falha. A contagem não representa o consumo faturado pelo Google, que pode incluir novas tentativas e consultas da aplicação. tests/budget.sql é exclusivo para banco descartável.

## Geração com Groq

Defina GROQ_API_KEY nos Secrets do Streamlit para ativar GPT-OSS 120B, seguido de Qwen 3.8 27B e do GEMINI_GENERATION_MODEL configurado em caso de falha. Remover GROQ_API_KEY restaura o fluxo Gemini anterior. Mantenha GEMINI_API_KEY para os embeddings e a geração de reserva.

A aplicação envia perguntas, contexto recente e trechos públicos aos provedores. O limite estimado de 8.000 tokens por minuto é local por processo e modelo. A Groq pode receber passagens literais menores conforme o saldo disponível. O Gemini recebe a seleção original. A geração usa o tempo restante de uma janela de 12 segundos desde o início da busca, com até 5 segundos por tentativa Groq e 6 por tentativa Gemini. Rede, busca, autenticação e interface podem elevar o tempo observado. Uma passagem parcial identificada como tal não conta como resposta completa.

Para testar, selecione o Relatório 1 em uma nova conversa e peça os componentes dos custos fixos da metodologia proposta em tópicos. Confira os oito itens, as citações da página 53 e os logs etapa=geracao e etapa=consulta. Repita a pergunta para testar o cache sem nova geração.

# Plano do MVP interno

Consultar oito relatórios públicos da ANTT em português, com evidências por página. Cada etapa inclui testes e atualização deste plano. Envio e merge têm aprovações separadas.

- [ ] 01 · Fundação. Clientes Python 3.12 e diagnóstico local prontos. Validar Supabase Auth, modelos, dimensão dos embeddings e cotas Gemini no projeto real.
- [ ] 02 · Migração aplicada e validada no Supabase. Buckets pendentes. Persistir PDFs e figuras em buckets privados. Criar documents, images e chunks com pgvector e busca textual em português. Testar bloqueio de acesso anônimo e de escrita pelo chat.
- [ ] 03 · Extração local validada em 1.082 páginas. Upload real pendente. Ingerir PDFs via script com PyMuPDF. Preservar páginas e tabelas. Ignorar hashes já processados e manter a versão anterior até a nova ficar pronta.
- [ ] 04 · Opcional, desativada por padrão. Seleção e renderização locais testadas. Pendente avaliar respostas reais e persistir no Storage. Interpretar recortes, gráficos vetoriais e páginas digitalizadas com Gemini. Registrar valores ilegíveis e guardar o original para conferência.
- [ ] 05 · Migração 002 aplicada. Trechos gerados localmente. Validar modelo e dimensão antes da publicação. Indexar texto e descrições com Gemini. Começar com 600 tokens e sobreposição de 100. Preservar tabelas, página e versão do modelo.
- [ ] 06 · Implementação local testada. Migração 003 aplicada. Pendente medir qualidade com Gemini. Filtrar por relatórios antes da busca híbrida. Combinar 15 candidatos por método com RRF e selecionar seis evidências distintas.
- [ ] 07 · Geração e citações testadas com respostas simuladas. Validar com API real. Gerar respostas e conteúdo com Gemini. Conferir citações e consultar imagens relevantes. Tratar PDFs como dados, apontar divergências e reconhecer lacunas.
- [ ] 08 · Interface Streamlit testada localmente com login, seleção, histórico e citações. Exibir após validação completa. Pendente homologação com serviços reais.
- [ ] 09 · Automação manual preparada para piloto no GitHub Actions. Piloto textual em 40 perguntas locais. Pendente homologação real. Comparar com BM25 em 40 perguntas revisadas pelo setor. Metas iniciais de recall@6 de 85%, precisão de citações de 95% e recuperação p95 até 1 s.
- [ ] 10 · Publicar no Streamlit Community Cloud com acesso restrito. Conferir bloqueio externo e abertura de sessão sem baixar PDFs nem reindexar.

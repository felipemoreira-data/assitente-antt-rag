# Avaliação do assistente

O fluxo manual **Avaliar qualidade do RAG** roda apenas na main. O diagnóstico usa os documentos publicados no Supabase e não reserva a cota de chat. O acesso de serviço vem do segredo de ingestão, com privilégios elevados. O script faz somente leituras e não testa o login, as permissões de um leitor ou a interface. Não coloque credenciais em parâmetros.

## Rodadas

- Use lexical e dev para medir a busca textual sem LLM nem embeddings. O campo group vazio executa o conjunto inteiro.
- Use hybrid e dev para repetir com embeddings de consulta. O conjunto completo requer até 47 chamadas de embeddings. Não há reindexação.
- Use full com um grupo por vez, por exemplo C, para executar o pipeline de resposta com histórico. Configure o mesmo modelo Gemini do Streamlit. A rodada usa as cotas dos provedores. O intervalo entre perguntas fica fora da latência. A execução reproduz a conversão local de tabelas e a geração, sem simular cache, avisos de interface ou recuperação da tabela após erro.
- Reserve holdout para a validação final do candidato. Os 20 casos estão versionados para reprodutibilidade e são públicos. A separação é metodológica, sem sigilo. Não ajuste regras a partir dessas perguntas.
- Baixe evaluation.json no GitHub Actions em até sete dias. O relatório inclui perguntas públicas, gabaritos, respostas, citações e evidências. Não use dados internos. Um job verde indica execução técnica, sem garantir respostas corretas.

É possível rodar localmente com as mesmas variáveis do workflow usando python -m diagnostics.evaluate --mode lexical --split dev. O arquivo evaluation.json é sobrescrito a cada rodada.

## Interpretação

Cada linha PSV contém grupo, categoria, referências RT:página, pergunta, síntese esperada e números opcionais. Os números são decimais com ponto no gabarito. Mantenha a ordem e os IDs das perguntas ao comparar versões.

- retrieved exige todas as páginas de referência entre os candidatos iniciais. Não considera expansão posterior, como busca de vizinhos. cited exige as páginas na resposta validada. validation registra os conjuntos usados em cada validação e permite investigar perda de contexto. Uma fonte alternativa pode estar correta.
- As contagens são pares [acertos, avaliados]. Casos sem informação esperada ficam fora da cobertura. Continuação sem histórico fica como skipped ou blocked. Verifique erros e casos bloqueados antes de comparar os denominadores.
- missing_numbers procura valores em formato brasileiro, ignorando referências numéricas entre colchetes. Valores por extenso, unidades, intervalos e números associados ao objeto errado exigem revisão. A presença do número não comprova a afirmação.
- Revise manualmente a fidelidade de cada afirmação às citações, a unidade, a completude, a atribuição por relatório e o formato. Em casos ausentes, aceite uma recusa justificada ou correção da premissa. Falhas técnicas não são recusas corretas.
- p50 e p95 usam tempos das tentativas medidas, inclusive falhas. Só compare execuções do mesmo modo com amostras suficientes.

## Referência inicial

baseline.json contém as páginas na ordem retornada por search_context, por ID de dev, medidas diretamente em SQL sobre os oito relatórios na revisão 7e59f4d. Sem vetor, com filtro pelos relatórios pedidos, 23/42 tiveram cobertura completa. Foram 12/13 em conceitos, 7/9 em métodos, 3/8 em números, 1/5 em tabelas e 0/7 em comparações. Foram excluídas 13 continuações e cinco perguntas de ausência. A ordem pode variar com empates ou uma nova ingestão.

Teste inicial de geração no grupo C em dev. Verifique 12.551 observações de janeiro de 2017 a dezembro de 2018, FRETE em R$/t com pedágio e sem ICMS ou seguro e regressão linear múltipla por MQO. A evidência de controle é o RT 3, página 17. Confira também as citações e registre onde a resposta divergiu.

Aplique a migração 010 antes de usar o fluxo. A verificação inicial testa a busca sem vetor. A primeira exceção técnica interrompe a rodada e o relatório parcial não deve ser usado como medição completa.

### Busca textual da migração 010

Em consulta somente de leitura com o corpo da RPC, sem vetor, houve cobertura completa em 39/42 casos de desenvolvimento, incluindo todos os 23 acertos anteriores. Foram 13/13 em conceitos, 9/9 em métodos, 6/8 em números, 5/5 em tabelas e 6/7 em comparações. Faltaram páginas nos casos 3, 28 e 57. A medição considera as páginas dos primeiros 12 trechos antes da geração. A busca híbrida requer uma rodada própria.

### Teste de estabilidade no Streamlit

Selecione os oito relatórios e inicie uma conversa. Faça as perguntas em sequência.

1. O pedágio entra no cálculo do piso mínimo de frete segundo a metodologia analisada no RT 1?
2. Qual foi a divisão percentual das entrevistas por grupo de agentes no RT 5?
3. Organize esses percentuais em uma tabela com as fontes.

Confira a exclusão do pedágio do piso e o acréscimo ao frete quando aplicável. Verifique os grupos de 60% e 40% na página 13 do RT 5 e a preservação dos dois valores na tabela. Abra as fontes. Registre separadamente falhas de geração, citações e recuperação.

Em caso de limite do Groq e indisponibilidade temporária do Gemini, confira os trechos e a estimativa de espera. Repita a pergunta após a pausa. A janela é local ao processo e o prazo não garante disponibilidade externa. Para simular sem consumir cota, execute `python -m pytest tests/test_generation.py -k groq_recovery`.

### Diagnóstico de geração no Streamlit

Em uma nova conversa, pergunte “O pedágio entra no piso mínimo segundo o RT 1?” e depois “Qual foi a divisão percentual das entrevistas por grupo de agentes no RT 5?”. Em Manage app → Logs, filtre por `consulta=`. Cada pergunta deve ter um identificador diferente, com início, rota e resultado final. Uma resposta local ou em cache dispensa chamadas externas.

Na rota RAG, confira busca, orçamento por modelo Groq, validação e eventual transição para Gemini. `groq_configurado=True` indica uma chave presente, sem testar sua validade. `saldo_local_antes` é uma estimativa por processo antes da reserva. Uma pausa local pode impedir a chamada mesmo com saldo. Confira status e duração em caso de falha. Para simular o caminho de erro sem gastar cota, execute `python -m pytest tests/test_generation.py -k console_fallback_trace`.

### Contexto extrativo e segunda tentativa

Em uma conversa nova pergunte “O pedágio entra no piso mínimo segundo o RT 1?” e “Qual foi a divisão percentual das entrevistas por grupo de agentes no RT 5?”. Verifique a exclusão do pedágio e os percentuais de 60% e 40% nas fontes do RT 5. Compare os registros de etapa=contexto (relatório e página, bytes e cobertura integral dos trechos compactados) com os quatro trechos enviados antes. Confira se o segundo modelo recebeu fontes complementares em caso de insuficiência, e registre tokens e tempo total. Uma tentativa adicional pode aumentar o consumo.

### Aceite do piloto interno

Em uma sessão nova com os oito documentos, sem pausas artificiais, faça as cinco consultas abaixo. Registre o tempo total, o resultado, as páginas e eventuais erros. Confira cada afirmação nos documentos.

1. Qual foi a divisão percentual das entrevistas por grupo de agentes no RT 5? Esperam-se 60% e 40% com os grupos da página 13.
2. Quais são os componentes dos custos fixos na metodologia proposta pelo Relatório Técnico 1? Apresente em tópicos. Confira os oito componentes na página 53.
3. Organize esses componentes em uma tabela, explicando brevemente cada um. Confira oito linhas com explicações distintas e fontes.
4. Explique melhor o último componente. Confira o adicional de cargas perigosas e a adequação às normas na página 57.
5. Compare as metodologias de custos fixos dos Relatórios Técnicos 1 e 2. Confira os oito componentes e as seis classes, os agrupamentos e as duas fontes.

Para liberar o piloto, exigir 5/5 respostas completas e fundamentadas, sem espera de 30 segundos. Uma passagem parcial ou erro bloqueia o aceite. Antes de ampliar o acesso, testar também perguntas inéditas dos demais relatórios.

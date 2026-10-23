# PRD — Lake FastF1

Documento de Requisitos do Produto · versão 1.0 · 23/10/2026

Base de análise: código do repositório no commit `1d7307b`.

Este documento descreve o produto existente e sua evolução proposta. O [SDD](SDD.md) detalha a implementação e a rastreabilidade técnica. **Implementado** significa identificado no código; não comprova disponibilidade de serviços, execução bem-sucedida em produção ou qualidade do dataset instalado. **Parcial** indica uma capacidade com lacunas conhecidas. **Proposto** identifica trabalho futuro.

## 1. Visão e problema

O Lake FastF1 transforma resultados de sessões de Fórmula 1 em um histórico consultável, análises interativas e estimativas de título para pilotos. Reúne ingestão, lakehouse, treinamento e consumo em um projeto de engenharia de dados e machine learning.

O problema atendido é a fragmentação entre resultados brutos, métricas históricas e previsões: o usuário precisa entender de onde vêm os números, comparar temporadas e interpretar o modelo sem executar consultas ou montar uma análise manualmente.

Os objetivos são:

- Organizar resultados Race e Sprint em camadas Raw, Bronze e Silver reutilizáveis.
- Responder perguntas sobre temporadas, corridas, pilotos e eras com regras explícitas.
- Apresentar probabilidades junto de data de referência, avaliação e limitações do modelo.
- Permitir identificar dados ausentes, inconsistências e falhas das dependências.

A próxima evolução prioriza confiabilidade: validar antes de publicar, tornar execuções observáveis e só então reduzir reprocessamentos com atualização incremental.

## 2. Públicos e jornadas

| Público | Jornada | Resultado esperado |
|---|---|---|
| Pessoa interessada em F1 | Escolher uma temporada e explorar classificação e corridas | Entender pontos, resultados e evolução da disputa |
| Analista de dados/BI | Comparar pilotos, temporadas e eras; consultar tabelas do lake ou MySQL | Reutilizar métricas com grãos e regras conhecidos |
| Cientista de dados | Inspecionar ABT, backtests, baseline, probabilidades e explicações | Avaliar o modelo e reconhecer seus limites |
| Desenvolvedor/operador | Executar o pipeline e consultar catálogo, testes e falhas | Manter dados e serviços reproduzíveis e diagnosticar problemas |

### Interfaces atuais

| Interface | Páginas e capacidades |
|---|---|
| Paddock / Streamlit | **Temporada:** classificação, construtores e GPs; **Pilotos:** temporada, companheiros, carreira e janelas do Silver; **Previsão e modelo:** probabilidades, evolução, SHAP e model card; **Dados do lake:** catálogo, linhagem, cobertura e verificações |
| Race Control / Dash | **Temporada:** distância para o líder e composição de pontos; **Corridas:** margem de vitória e detalhe da etapa; **Previsão:** modelo versus pontos no snapshot; **Eras:** tendências e motivos de abandono |

As interfaces são independentes e não têm paridade funcional obrigatória. O Streamlit consome principalmente marts Silver; o Dash calcula suas análises a partir do Bronze e consulta a ABT para previsões. A temporada é compartilhável por URL; filtros adicionais variam por interface.

## 3. Escopo e limites

O escopo atual inclui ingestão FastF1, armazenamento Parquet/Delta, transformações Spark SQL, orquestração Airflow, treinamento com MLflow, API FastAPI e os dois dashboards. MySQL recebe um espelho analítico; S3 é uma integração manual de arquivamento.

Não fazem parte da entrega atual: telemetria, pneus, clima ou voltas nos marts; streaming em tempo real; aplicação integral das regras históricas oficiais de campeonato; autenticação de usuários na API; provisionamento de MLflow/MySQL pelo Compose; publicação incremental coordenada de todas as tabelas.

O suporte a backfill desde 1980 não prova que todas as temporadas estejam completas no lake. A cobertura depende da fonte e das execuções realizadas. Uma demonstração pública e novas fontes de dados ficam fora das três primeiras etapas do roadmap.

## 4. Requisitos funcionais

Os critérios abaixo descrevem comportamentos a verificar; a cobertura existente e suas lacunas estão na [matriz do SDD](SDD.md#10-rastreabilidade-e-testes).

| ID | Requisito | Estado | Critério de aceite |
|---|---|---|---|
| RF-001 | Ingerir resultados Race e Sprint por ano, rodada e sessão | Implementado | Gerar Parquet por sessão; ignorar arquivo existente sem recarga e sessão sem resultados; preservar metadados do evento |
| RF-002 | Consolidar Raw em Bronze e produzir estatísticas e ABT no Silver | Implementado | Produzir janelas de 5, 10, 20, 40 e 50 rodadas e consolidá-las por piloto/data; permitir recomposição completa com a mesma entrada |
| RF-003 | Disponibilizar marts de corrida e classificação | Implementado | Manter o grão piloto/temporada/rodada, somar Race e Sprint na classificação e carregar pontos em rodadas sem participação |
| RF-004 | Oferecer as quatro jornadas do Paddock | Implementado | Navegar por temporada, piloto, previsão e dados; exibir estado compreensível quando o lake ou a previsão estiver indisponível |
| RF-005 | Oferecer as quatro jornadas do Race Control | Implementado | Compartilhar temporada/recorte por URL, consultar etapas e eras e manter a classificação visível quando a previsão falhar |
| RF-006 | Treinar e registrar um modelo com avaliação temporal | Implementado | Excluir o ano corrente do treino; avaliar temporadas com dados anteriores; registrar artefato e model card no MLflow |
| RF-007 | Servir previsões e preservar o contrato legado | Implementado | Retornar probabilidades normalizadas por grupo em `/v1/predict`; respeitar `include_intervals`; manter `/predict` por classe |
| RF-008 | Expor contexto e interpretação do modelo | Implementado | Disponibilizar features/importâncias, model card e contribuições SHAP; identificar simulações históricas e dispersão do ensemble |
| RF-009 | Detectar inconsistências e apresentar qualidade dos dados | Parcial | Verificar chaves e métricas dos marts e exibir verificações no Paddock; reconhecer que a validação atual ocorre após a escrita |
| RF-010 | Disponibilizar integrações MySQL e S3 | Implementado | Substituir tabelas do espelho MySQL; no envio manual ao S3, remover o arquivo local somente após upload bem-sucedido |
| RF-011 | Impedir publicação de um conjunto de dados inválido | Proposto — etapa 1 | Injetar chave duplicada, nula ou domínio inválido e verificar rejeição, diagnóstico e preservação da última publicação válida |
| RF-012 | Rastrear execuções e orientar recuperação | Proposto — etapa 2 | Correlacionar execução, entradas, saídas, duração, volumes e verificações; recuperar uma falha simulada sem declarar dados incompletos como atuais |
| RF-013 | Atualizar apenas dados afetados com equivalência ao processamento completo | Proposto — etapa 3 | Tratar sessão nova, corrigida e removida; comparar todas as saídas afetadas com recomposição completa e não duplicar resultados em reruns |

## 5. Requisitos não funcionais

| ID | Requisito e critério de aceite | Estado / evidência |
|---|---|---|
| RNF-001 | Respeitar tempo de referência: excluir o ano corrente dos rótulos de treino e usar apenas temporadas anteriores em cada fold | Implementado no treino; não certifica a correção de todos os rótulos históricos |
| RNF-002 | Isolar indisponibilidade da API: análises descritivas devem continuar acessíveis quando o lake estiver disponível | Implementado nos dois dashboards; ver testes de páginas e clientes |
| RNF-003 | Evitar leituras repetidas desnecessárias: projetar colunas, aplicar filtros e invalidar cache por versão Delta | Implementado; não há SLA de latência medido ou prometido |
| RNF-004 | Reproduzir verificações de desenvolvimento com ambientes independentes e dependências registradas | Parcial: quatro projetos `uv` e CI; a imagem Airflow instala `requirements.txt` via pip |
| RNF-005 | Preservar consumidores existentes: alterações incompatíveis exigem nova versão de API ou novo contrato de mart | Contratos legados/versionados existentes; regra de evolução registrada no contrato analítico |
| RNF-006 | Manter credenciais fora do versionamento e permitir consumo dos dashboards sem escrita no lake | Implementado por `.env` ignorado e volumes de leitura no Compose; não equivale a controle de acesso da API |

## 6. Regras de negócio e interpretação

1. **Pontos e classificações:** pontos somam Race e Sprint; vitórias e pódios descritivos usam a corrida principal. Empates em pontos compartilham rank no mart de classificação. Trocas de equipe não criam outro piloto; pontos de construtores são atribuídos conforme a sessão.
2. **Resultado oficial versus reconstruído:** a classificação vem dos resultados disponíveis. `champions` escolhe o maior total anual, com desempate por vitórias, segundos e terceiros lugares. Não implementa integralmente descartes ou sanções históricas; seu uso como rótulo é uma limitação do modelo.
3. **Posições e abandonos:** grid zero representa pit lane e não entra na média de grid válido. Os marts distinguem FINISHED, DNF, DNS, DNQ, DSQ e NC. O Dash também interpreta o texto de `Status`; um classificado pode ter abandonado. Não presumir equivalência de todas as métricas entre interfaces.
4. **Eras e cobertura:** comparações de pontos exigem contexto de regulamento. O indicador de temporada parcial usa uma heurística de quantidade de corridas, não certificação contra calendário oficial.
5. **Candidatos e snapshots:** features consideram resultados até `dt_ref`. A ABT restringe candidatos aos participantes já observados na temporada; os clientes aplicam filtros adicionais. Não existe reconciliação independente com uma lista oficial de inscritos.
6. **Probabilidades:** a API normaliza os scores entre candidatos enviados do mesmo grupo. O contrato declara soma 1 com tolerância `1e-9`; conjunto incompleto pode alterar a interpretação. O Dash verifica também participantes e soma; o cliente Streamlit verifica IDs retornados e domínio das probabilidades.
7. **Transparência do modelo:** previsões de temporadas passadas usam o modelo publicado atualmente e são simulações. Faixas p10–p90 são dispersão entre membros do ensemble. SHAP explica o estimador de árvores, sem decompor integralmente a calibração e a normalização final.
8. **Backtests:** métricas e curva de calibração no model card derivam dos scores do estimador base nos folds. Não representam uma avaliação independente de todo o pipeline calibrado final. O status `validated` é uma comparação interna com baseline, não certificação de prontidão operacional.

## 7. Indicadores de sucesso

| Indicador | Como observar | Situação atual |
|---|---|---|
| Integridade de chaves e domínios | Contagens de violações nos marts, ABT e catálogo | Verificações parciais no pipeline e Paddock; meta proposta de zero violações bloqueantes na publicação |
| Atualização e cobertura | Última data de evento, escrita Delta e temporadas disponíveis | Consultáveis; monitoramento consolidado e alerta de atraso são propostos |
| Qualidade preditiva | Acerto por snapshot, baseline, ROC-AUC, Brier e log loss por temporada | Calculadas pelo treino quando existem folds elegíveis; nenhum resultado numérico é afirmado neste documento |
| Custo de leitura sazonal | Linhas, bytes Arrow materializados e duração versus leitura completa | Script de benchmark disponível; limite padrão de razão de bytes é 10%, não uma medição de I/O físico nem SLA |
| Recuperação e equivalência incremental | Falhas recuperadas e comparação das saídas com recomposição completa | Propostos nas etapas 2 e 3 |

Não há metas de adoção, disponibilidade ou latência sustentadas por medições no repositório. Essas metas deverão ser definidas a partir de uma linha de base operacional, sem alterar retroativamente o significado dos indicadores existentes.

## 8. Roadmap proposto

| Etapa | Entrega e dependências | Critério de conclusão |
|---|---|---|
| 1 — Qualidade antes da publicação | Ampliar contratos e testes Spark/SQL; validar um conjunto candidato antes de disponibilizá-lo; reconciliar semântica de candidatos e resultados. Base: contrato analítico e regras atuais | Casos inválidos não substituem a publicação válida; consumidores leem versões coerentes; testes cobrem domínios, chaves e regras temporais |
| 2 — Observabilidade e recuperação | Após a etapa 1, registrar execuções, versões, datas, volumes, duração e resultados das validações; distinguir processo ativo de dados/modelo prontos; documentar recuperação | Uma falha induzida é localizável por execução e pode ser recuperada sem exposição de saída parcial; atualização é verificável por fonte |
| 3 — Processamento incremental | Após as etapas 1 e 2, detectar sessões alteradas e recomputar seus dependentes, mantendo recomposição completa como referência | Sessões novas/corrigidas/removidas, repetição da execução e correções entre temporadas produzem saídas equivalentes à referência |

As etapas são propostas, sem compromisso de calendário ou mudança automática de infraestrutura. O [SDD](SDD.md#11-evolução-técnica-proposta) descreve os impactos e critérios técnicos.

## 9. Riscos e dependências

- **Fonte e histórico:** falhas, mudanças de schema e ausência de sessões podem produzir um histórico incompleto sem evidência de cobertura oficial.
- **Publicação:** overwrite e validação posterior podem deixar dados inválidos ou versões de tabelas distintas visíveis mesmo quando o DAG falha.
- **Escala:** treino e espelho MySQL materializam dados em pandas; memória limita o volume processável.
- **Integrações:** MLflow, MySQL e S3 exigem configuração e disponibilidade externas ao Compose.
- **Arquivamento:** o envio S3 remove o Raw local após sucesso. Uma consolidação posterior baseada apenas nos arquivos restantes pode perder histórico; recuperação é necessária antes de recompor o lake.
- **Modelo:** rótulos reconstruídos, calibração e avaliação parcial limitam a interpretação das probabilidades; o produto não é orientação de aposta.

## 10. Referências

- [SDD — arquitetura, interfaces, operação e testes](SDD.md).
- [Contrato de dados analíticos](analytics-data-contract.md).
- [Visão geral e execução](../README.md), [Paddock](../app/streamlit/README.md) e [Race Control](../app/dash/README.md).
- [Guia de contribuição](../AGENTS.md).

Este PRD não altera APIs, schemas ou comportamento da aplicação. Mudanças futuras devem atualizar os estados dos requisitos e as evidências correspondentes no SDD.

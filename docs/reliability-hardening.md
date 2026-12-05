# Auditoria de confiabilidade do Prompt Compiler

**Decisão do Quality Gate em 5 de dezembro de 2026 · NOT_READY.** O motor 2.1.0 corrigiu os dois falsos negativos históricos. Nos 100 prompts inéditos, o recall foi de 75,00% e a cobertura semântica de 70,26%. Nos 100 prompts públicos, nenhuma das 405 instruções foi formalizada. A avaliação matemática e a avaliação textual medem etapas diferentes do motor. [Resultados completos](../benchmarks/reliability/results.json)

## Baseline e matriz de confusão

O baseline do motor 2.0.0 foi reproduzido no commit `2718635` antes das alterações, com os 60 prompts bilíngues e 132 instruções do benchmark original. Cada linha representa um corpus. Um prompt é positivo quando tem pelo menos um problema anotado ou detectado, conforme a coluna. Os erros de categoria também são medidos por separado no JSON. [Baseline reproduzido](../benchmarks/reliability/baseline-2.0.0.json) · [Corpus histórico](../benchmarks/holdout/pairs.json)

| Motor e corpus | Prompts | TP | FP | TN | FN | Precision | Recall | F1 | FPR | FNR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2.0.0 histórico | 60 | 36 | 0 | 22 | 2 | 100% | 94,74% | 97,30% | 0% | 5,26% |
| 2.1.0 histórico | 60 | 38 | 0 | 22 | 0 | 100% | 100% | 100% | 0% | 0% |
| 2.1.0 inéditos | 100 | 42 | 0 | 44 | 14 | 100% | 75,00% | 85,71% | 0% | 25,00% |
| 2.1.0 públicos | 100 | 0 | 8 | 77 | 15 | 0% | 0% | 0% | 9,41% | 100% |

| Corpus | Precision · IC 95% | Recall · IC 95% | F1 · IC 95% | FPR · IC 95% | FNR · IC 95% |
| --- | --- | --- | --- | --- | --- |
| 2.0.0 histórico | 90,36–100% | 82,71–98,54% | 90,54–99,27% | 0–14,87% | 1,46–17,29% |
| 2.1.0 histórico | 90,82–100% | 90,82–100% | 95,19–100% | 0–14,87% | 0–9,18% |
| 2.1.0 inéditos | 91,62–100% | 62,31–84,48% | 76,78–91,59% | 0–8,03% | 15,52–37,69% |
| 2.1.0 públicos | 0–32,44% | 0–20,39% | 0–25,04% | 4,85–17,49% | 79,61–100% |

Os intervalos bilaterais de 95% usam Wilson para proporções. Para o F1, o intervalo do índice de Jaccard de TP entre TP + FP + FN é transformado por `2J/(1+J)`. As contagens e intervalos são descritivos para estas amostras. Traduções, famílias geradas, instruções dentro de um mesmo prompt e prompts de um mesmo projeto podem ser correlacionados. [Implementação dos intervalos](../benchmarks/metrics.py)

## Cobertura, abstenção e causas

| Motor e corpus | Cobertura formal | Cobertura semântica · IC 95% | Unknown por instrução | Abstenção por prompt · IC 95% | Estabilidade |
| --- | --- | --- | --- | --- | --- |
| 2.0.0 histórico | 105/132 · 79,55% | Sem medição histórica | 27/132 · 20,45% | Sem medição histórica | 60/60 |
| 2.1.0 histórico | 108/132 · 81,82% | 108/132 · 81,82% (74,37–87,47%) | 24/132 · 18,18% | 18/60 · 30% (19,90–42,51%) | 60/60 |
| 2.1.0 inéditos | 137/195 · 70,26% | 137/195 · 70,26% (63,50–76,23%) | 58/195 · 29,74% | 38/100 · 38% (29,10–47,79%) | 100/100 |
| 2.1.0 públicos | 0/405 · 0% | 0/405 · 0% (0–0,94%) | 405/405 · 100% | 100/100 · 100% (96,30–100%) | 100/100 |

**Cobertura semântica** conta instruções com representação tipada e interpretação resolvida. Nestes corpora ela coincide com a cobertura formal. Para verificar o significado da representação, a avaliação finita compara também a tabela de atribuições aceita pela IR com a esperada. A taxa de **abstenção** conta prompts com ao menos uma instrução desconhecida ou uma verificação inconclusiva. Um problema anotado continua contando como falso negativo quando o motor se abstém. **Estabilidade** mede igualdade do JSON canônico em duas execuções completas. Os valores de latência p50 e p95 estão no JSON por corpus e idioma. [Métricas e discrepâncias por corpus](../benchmarks/reliability/results.json)

Os casos históricos `en-21` e `pt-21` limitavam uma lista a dois nomes e exigiam quatro nomes distintos. A gramática 2.0.0 não formalizava a relação. A nova composição liga o total `T` à quantidade de itens distintos `D` nas duas gramáticas, com `0 ≤ D ≤ T` e `T > 0 ⇒ D > 0`. Entidades e tipos de item são parâmetros abertos. O vínculo vale quando escopo, entidade e tipo de item coincidem. Os nomes seguem identidade lexical após normalização. Pronomes, sinônimos e flexões continuam sem resolução de identidade. [Gramática de composição](../prompt_compiler/grammars/composition.lark) · [Testes de cardinalidade](../tests/test_reliability.py)

Das 27 instruções desconhecidas no baseline, 21 estavam fora da gramática, quatro dependiam de prioridades cíclicas e duas admitiam agrupamentos com efeitos diferentes. A ampliação formalizou os dois casos de cardinalidade e uma instrução portuguesa com verbo no infinitivo após um modal. Permanecem 18 instruções fora da gramática, quatro com prioridade indefinida e duas com mais de uma interpretação. [Inventário das 27 instruções](../benchmarks/reliability/baseline-unknown.json)

Entre os inéditos, os 14 falsos negativos foram sete contradições, cinco ambiguidades e dois conflitos semânticos de tom. As lacunas incluem multiplicidade por item ou referência, exclusividade de idioma, proibição semântica de dados e critérios subjetivos expressos em prosa. Os oito falsos positivos públicos foram suspeitas linguísticas de ambiguidade. A amostra pública teve 15 positivos anotados, inclusive uma contradição, 12 ambiguidades e dois conflitos semânticos. [Casos inéditos anotados](../benchmarks/reliability/independent.jsonl) · [Casos públicos anotados](../benchmarks/reliability/public.jsonl)

| Categoria | Inéditos TP / FP / TN / FN | Públicos TP / FP / TN / FN |
| --- | --- | --- |
| Ambiguidade | 9 / 0 / 86 / 5 | 0 / 8 / 80 / 12 |
| Contradição | 27 / 0 / 66 / 7 | 0 / 0 / 99 / 1 |
| Lacuna de cobertura | 2 / 0 / 98 / 0 | 0 / 0 / 100 / 0 |
| Contexto impossível | 2 / 0 / 98 / 0 | 0 / 0 / 100 / 0 |
| Conflito semântico | 0 / 0 / 98 / 2 | 0 / 0 / 98 / 2 |
| Condição inalcançável | 2 / 0 / 98 / 0 | 0 / 0 / 100 / 0 |

Nos inéditos, o recall foi de 71,43% em inglês (20/28) e 78,57% em português (22/28). O JSON inclui métricas, denominadores, intervalos e discrepâncias por categoria e idioma. [Relatório por idioma](../benchmarks/reliability/results.json)

## Validação matemática e qualidade das correções

O oráculo independente enumera o produto cartesiano de valores de contexto e decisão em Python, usando frações exatas nas restrições racionais. Cada cenário é criado primeiro como modelo de referência e convertido em instruções. A avaliação compara o veredito do Z3 e a tabela completa produzida pela IR recompilada com o modelo de referência. Ela também verifica que cada contraexemplo condicional aponta a um contexto admitido e que nenhuma decisão satisfaz as obrigações nesse contexto. [Oráculo e renderização](../benchmarks/reliability/oracle.py) · [Gerador Hypothesis](../benchmarks/reliability/generate.py)

| Suíte | Resultado |
| --- | --- |
| Oráculo finito | 10.000/10.000 vereditos e tabelas de atribuições coincidiram, com IC 95% de 99,96–100%. Cinco famílias de 2.000 modelos cobrem booleanos, inteiros, racionais, dependências e cardinalidade. |
| Pares equivalentes | 500/500 passaram comparações metamórficas de lógica, ordem e formatação. |
| Pares bilíngues | 300/300 coincidiram em português e inglês. IC 95% de 98,74–100%. |
| Adversariais | 300/300 passaram. Houve 0 provas indevidas em 240 casos que não deveriam provar um conflito, 30 conflitos esperados e 30 rejeições no limite de entrada. |
| Negativos | 500/500 casos compatíveis sem apontamentos falsos. IC 95% para FPR de 0–0,76%. |
| Correções | 300/300 propostas entregues, recompiladas e validadas em todos os contextos do modelo. 300/300 preservaram as restrições não afetadas, 300/300 resolveram o conflito e 0/300 introduziram conflitos. |

Na suíte matemática houve 3.882 cenários compatíveis, 3.900 com conflitos condicionais, 2.111 com contradições globais e 107 com contextos impossíveis. O oráculo validou 3.935/3.935 contraexemplos condicionais dessa suíte, 378/378 nos pares equivalentes e 228/228 nos pares bilíngues. Alguns cenários têm mais de um grupo de restrições em conflito. [Validações e contagens por família](../benchmarks/reliability/results.json)

Os cenários gerados combinam guardas aninhadas, exceções, negações, conjuntos finitos e comparações numéricas. Testes de regressão com 8, 24, 64 e 128 instruções verificaram que o núcleo insatisfatível continha a cadeia completa e que `A = true` ativava o conflito. As 300 correções incluíram 100 cadeias de dependência, 100 conflitos inteiros e 100 conflitos reais com valores racionais em domínios finitos. Para preservação e resolução, o IC 95% foi de 98,74–100%. Para novos conflitos, foi de 0–1,26%. [Validações e contagens por família](../benchmarks/reliability/results.json)

O Z3 Optimize prioriza preservar cláusulas, minimizar a quantidade de alterações e reduzir a mudança de valores inteiros. O candidato fica restrito aos trechos elegíveis do núcleo da prova. O motor recompila o texto, compara o significado das restrições mantidas e verifica a existência de uma decisão válida para cada contexto permitido. A busca aceita até oito instruções editáveis no núcleo e revalida até quatro candidatos por solicitação. A correção fica indisponível quando a interpretação está incompleta, quando domínios ou guardas mudam de forma imprevista ou quando o solver excede o orçamento. O oráculo revalida o efeito da correção em separado. [Verificador de correções](../prompt_compiler/repair.py)

## Origem dos dados e separação das suítes

- **Desenvolvimento.** Os 64 prompts do conjunto original e a suíte sintética `--smoke` serviram para validar as mudanças. A rodada rápida lê apenas dados rotulados de desenvolvimento e regressão.
- **Regressão.** Os 60 prompts do baseline passaram a fazer parte da comparação histórica depois da auditoria. Os casos de regressão e os testes automatizados cobrem as mudanças de gramática, Unicode inválido, limite de tamanho, integração e correções.
- **Inéditos.** Cem prompts, 50 em inglês e 50 em português, foram escritos e rotulados para esta auditoria. O primeiro conjunto foi congelado em `4755fa7` antes das mudanças no motor. Uma comparação de textos normalizados encontrou duas duplicatas de desenvolvimento. O commit `283d706` as substituiu por dois casos inéditos da mesma categoria, com rótulos fixados antes da nova medição. Os duplicados contavam como acertos e os substitutos foram dois falsos negativos, reduzindo o recall preliminar de 78,57% para 75,00%. O motor já estava congelado. A autoria e a rotulagem fazem parte do mesmo trabalho. Falta uma segunda revisão cega e independente.
- **Públicos.** Cem textos distintos com origem fixada no commit `4b678f0`. São 80 prompts comunitários de `prompts.chat` sob CC0-1.0 e 20 prompts publicados no tutorial Amazon Bedrock sob MIT-0. Os exemplos são em inglês. A verificação baixou o material nas revisões fixadas e comparou o texto de cada registro, os hashes dos arquivos e as licenças. [Manifesto](../benchmarks/reliability/public-sources.json) · [Verificação](../benchmarks/reliability/source-verification.json) · [CC0-1.0](https://github.com/f/prompts.chat/blob/12468c363fd111361898b0e4a2b02483078f2ce9/LICENSE) · [MIT-0](https://github.com/anthropics/prompt-eng-interactive-tutorial/blob/0d277542e927652da25b0014c9b346723af55881/AmazonBedrock/LICENSE)
- **Sintéticos.** A rodada completa descarta modelos estruturais usados nas rodadas de desenvolvimento e regressão. Pares equivalentes e bilíngues usam conjuntos separados dos 10.000 modelos matemáticos. As variantes superficiais, os negativos e as correções usam faixas de entradas reservadas na rodada completa. As famílias e a gramática de renderização continuam compartilhadas, o que limita a independência semântica das amostras geradas.

As métricas dos inéditos e dos públicos são avaliadas separadamente no gate. A revisão do motor usou o baseline histórico e as suítes de desenvolvimento e regressão. O relatório usa os casos reservados para medir o resultado final.

## Quality Gate

| Critério | Resultado |
| --- | --- |
| Precision ≥ 95% e FPR ≤ 5% | Amostra insuficiente nos inéditos. Os pontos observados foram 100% e 0%, com limites relevantes dos ICs de 91,62% e 8,03%. Ambos os critérios falharam nos públicos. |
| Recall ≥ 90%, F1 ≥ 92% e FNR ≤ 10% | Os três critérios falharam nos dois corpora reservados. |
| Cobertura semântica ≥ 90% | Falhou nos inéditos (70,26%) e nos públicos (0%). |
| Equivalência bilíngue ≥ 95% | Passou nos 300 pares controlados. A equivalência de interpretações em prosa livre exige dados adicionais. |
| Concordância com o oráculo e validade dos contraexemplos de 100% | Passaram nos domínios e contraexemplos testados. |
| Preservação de 100% e 0% de novos conflitos | Passaram nas 300 propostas formalmente verificadas. |
| Defeitos críticos conhecidos | Houve 0 falhas críticas observadas nas verificações finais de matemática, evidência e correção. A avaliação tem o escopo dos casos executados. |

A classificação usa `NOT_READY` quando há uma falha medida. `INSUFFICIENT_EVIDENCE` se aplica quando os valores observados cumprem o alvo, mas o intervalo é insuficiente, ou quando a medição está ausente. Os alvos absolutos de 100% e 0% são avaliados empiricamente nos casos executados. A falta de uma segunda anotação e a concentração em dois projetos restringem a interpretação dos dados públicos e inéditos. A garantia matemática vale para a representação formal e suas premissas. [Decisão auditável por critério](../benchmarks/reliability/results.json)

## Reprodução

Com as dependências de desenvolvimento instaladas, use os comandos abaixo. A rodada completa grava configurações, semente, hashes dos dados e do motor, tempos, contagens, métricas e critérios de aprovação no relatório. `--require-ready` devolve código de saída diferente de zero quando a avaliação não classifica a versão como `READY`.

A rodada final executou os 11.900 casos sintéticos e os 260 prompts rotulados em 361,813 segundos, com quatro processos no Windows 11, Python 3.12.0, Hypothesis 6.170.28 e Z3 4.16.0.0. Os hashes do motor e dos corpora coincidiram com os arquivos da entrega. [Configuração e registros da execução](../benchmarks/reliability/results.json)

```sh
python -m ruff check .
python -m coverage run -m pytest -q
python -m coverage report
python -m benchmarks.evaluate --split regression
python -m benchmarks.reliability.run --smoke
python -m benchmarks.reliability.run --workers 4 --output benchmarks/reliability/results.json
python -m benchmarks.reliability.provenance --output benchmarks/reliability/source-verification.json
```

Os 122 testes passaram no Windows com Python 3.11 e 3.12 e no Linux via WSL com Python 3.12. No Windows 3.12, a cobertura de código do motor e da interface foi de 89%. Os testes incluem unidades, propriedades Hypothesis, transformações metamórficas, pares bilíngues, entradas adversariais e integração com Streamlit AppTest. A auditoria corrigiu uma falha do tokenizador com Unicode inválido e testou a alternativa quando uma edição ultrapassa o limite de caracteres.

No navegador, foi exercitado o fluxo de compilar, verificar a correção, manter o editor original, recompilar a proposta, comparar os relatórios, exportar JSON e abrir uma sessão móvel isolada. Para reproduzir esse fluxo, inicie o Streamlit e execute `python -m benchmarks.reliability.browser_check`. O teste usa Playwright instalado no ambiente de teste e aceita `--browser-path` para um Chromium já instalado. [Teste de navegador](../benchmarks/reliability/browser_check.py)

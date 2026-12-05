# Prompt Compiler

Prompt Compiler is a free, open-source Streamlit app that checks AI prompts in English and Portuguese. It flags ambiguous instructions with linguistic rules and uses Z3 to prove contradictions in the constraints it can formally represent. The analysis runs without LLMs, API keys, token usage, or external services.

## Run locally

Use Python 3.12. Clone the repository and create a virtual environment.

```sh
git clone https://github.com/LeonardoCesca/prompt-compiler.git
cd prompt-compiler
python -m venv .venv
```

Activate it and launch the app. Use `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open `http://localhost:8501`. Paste a prompt or choose an example, select **Analyze Prompt**, and inspect the highlighted clauses, suggestions, and mathematical witnesses. **Download JSON** exports the findings, source offsets, metrics, and formal representation.

## What the engine checks

1. **Lexical analysis** uses spaCy tokenization and phrase rules to identify vague expressions.
2. **Syntactic analysis** checks for unfilled placeholders, missing referents or consequents, and ambiguous conjunctions.
3. **Semantic analysis** checks explicit relationships between directives, such as conflicting tone requests. The linguistic rules live in [rules.json](prompt_compiler/rules.json).
4. **Formalization** parses supported clauses with [a Lark grammar](prompt_compiler/constraints.lark) and records each output requirement, optional input guard, and source span.
5. **Verification** uses Z3 to check the recognized constraints. A conditional conflict includes a reachable input word count and, where available, output values that satisfy the other clauses in the conflicting set and violate the indicated one.

| Status | Meaning |
| --- | --- |
| `PROVEN` | Z3 demonstrated a contradiction or an unreachable condition within the formal representation. |
| `SUSPECTED` | A linguistic rule identified a possible problem. |
| `UNKNOWN` | The grammar or solver could not establish a formal verdict for the clause. |

### Supported formal directives

| Constraint | English example | Portuguese example |
| --- | --- | --- |
| Exact count, bound, or inclusive range | `Write between 2 and 4 sentences.` | `Escreva entre 2 e 4 frases.` |
| Single declared output format | `Output format: JSON.` | `Formato de saída: JSON.` |
| Inclusion or omission | `Omit citations.` | `Não inclua citações.` |
| Conditional requirement | `If the input has more than 100 words, use at most 30 words.` | `Se a entrada tiver mais de 100 palavras, use no máximo 30 palavras.` |

Counts cover words, characters, sentences, paragraphs, and bullet points. Formats cover JSON, CSV, XML, Markdown, and plain text. Inclusion rules cover citations, links, and examples. Put each directive in its own sentence or list item.

**Formal Coverage** is the number of formally parsed clauses divided by the number of analyzed clauses. **Ambiguities** counts lexical and syntactic suspicions. **Proven Contradictions** counts unsatisfiable output requirements, including those activated by reachable conditions. An unreachable condition is a separate proven finding.

The **Prompt Quality Score** is `max(0, round(70 + 30 × coverage) − 25 × proven findings − 8 × suspected findings)`, with coverage expressed as a fraction. The score is a heuristic and does not estimate an LLM’s probability of success. Prompts with zero analyzable clauses receive no score.

### Privacy

The app processes prompts and reports in memory for the active Streamlit session. It has no accounts, database, prompt logs, or public REST API. Streamlit usage telemetry is disabled. The downloaded JSON contains the excerpts used as evidence.

## Tests and benchmark

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m benchmark.run
```

The [hand-labeled benchmark](benchmark/cases.json) contains 64 authored prompts, 32 per language. Prompt-level evaluation checks whether any annotated issue is detected. Category-level evaluation treats each combination of prompt and issue category as a binary decision and pools the counts across categories. `UNKNOWN` findings are abstentions. Formal Coverage aggregates parsed and analyzed clause counts across the corpus.

| Metric | Prompt level | Category level, micro |
| --- | ---: | ---: |
| Precision | 93.33% | 93.75% |
| Recall | 77.78% | 78.95% |
| F1-score | 84.85% | 85.71% |
| False positive rate | 7.14% | 0.92% |
| False negative rate | 22.22% | 21.05% |
| True positives / false positives | 28 / 2 | 30 / 2 |
| True negatives / false negatives | 26 / 8 | 216 / 8 |

**Formal Coverage was 55.24% (58 of 105 clauses).** Both false positives flagged a vague quantity that the rest of the sentence resolved. Missed cases include informal requests, paraphrased constraints, and conditions involving age. The benchmark is a small development corpus. Its results describe these prompts and do not estimate performance on unseen prompts.

## Limitations

- Proofs apply to the supported representation. Counts are nonnegative and modeled independently, and output formats are modeled as a single declared choice. The solver does not construct or validate a complete response.
- Formalization works on standalone directives. Nested conditionals, `else` branches, section-specific requirements, cross-clause references, and prose paraphrases can fall outside the grammar. Quoted examples, block quotes, and fenced code are excluded or masked during analysis.
- Conditions use the input's word count. The solver reports a conflicting subset per checked branch and may omit additional conflicts in a branch that already has a proof. An unconditional conflict takes precedence for the same output attribute.
- Rules can miss issues or flag wording that is clear in context. A report with zero proven contradictions establishes no guarantee about instructions beyond the formal coverage.
- The app accepts up to 12,000 characters and analyzes up to 200 clauses per prompt.

## Deploy on Streamlit Community Cloud

1. Make the GitHub repository public and push the branch containing `app.py` and `requirements.txt`.
2. In Streamlit Community Cloud, create an app from the GitHub repository. Select the branch you pushed and use `app.py` as the entry point.
3. Select Python 3.12 under Advanced settings and deploy. The app requires no secrets or model downloads.

Hosting is subject to the platform's resource and availability limits. [Deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Community Cloud limits](https://docs.streamlit.io/deploy/streamlit-community-cloud/status)

## License

Released under the [MIT License](LICENSE).

Developed by Leonardo Cesca.

# Prompt Compiler 2.0

**Good prompts are engineered.**

Find logical conflicts before your AI executes them. Prompt Compiler is a free, MIT-licensed Streamlit workbench for static analysis of English and Portuguese prompts. It composes supported instructions into constraints and uses Z3 to show which requirements conflict and which context activates them. It uses no LLMs, embeddings, statistical NLP models, API keys, or external analysis services.

Engine 2.1.0 is **NOT_READY** under the reliability gate. The finite-domain checks passed, while recall on the 100 unpublished prompts was 75.00% and formal coverage on the 100 public prompts was 0/405 instructions. [Reliability report](docs/reliability-hardening.md) · [Measured results](benchmarks/reliability/results.json)

![Prompt Compiler desktop showing a four-instruction proof and the logic graph](docs/screenshots/workbench.png)

[Mobile view](docs/screenshots/mobile.png)

## Run locally

Use Python 3.11 or 3.12.

```sh
git clone https://github.com/LeonardoCesca/prompt-compiler.git
cd prompt-compiler
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on Linux or macOS, or `.\.venv\Scripts\Activate.ps1` in PowerShell. Then install the runtime packages and open the Streamlit app.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open `http://localhost:8501`. The interface language and the prompt grammar can be selected independently.

## Demonstration

Load **Transitive conflict (EN)** and choose **Compile Prompt**.

```text
If A, execute B.
If B, execute C.
If C, do not execute D.
If A, execute D.
```

The compiler reports a **conditional conflict** with `A = true` and a four-instruction unsat core. Select the finding to highlight its path in **Logic Explorer**. In **Proof Inspector**, inspect the source, the compiled expressions, or the raw report. **Scenario Explorer** lets you check `A = false` against the same rules. In **Simple explanation**, choose **Verify a correction** to search the supported edits and check a candidate in every modeled context. Copy and compile the candidate to compare both drafts. Markdown and text exports omit source excerpts by default.

## Architecture

```text
Input validation → source segmentation and Unicode normalization
                 → English or Portuguese Lark grammar → source-linked AST
                 → shared semantic IR and scoped symbol table
                 → Z3 constraint compilation → satisfiability and context projection
                 → evidence gate → versioned report and dependency graph
```

| Layer | Implementation |
| --- | --- |
| Segmentation and grammar | [source.py](prompt_compiler/source.py), [syntax.py](prompt_compiler/syntax.py), [English](prompt_compiler/grammars/en.lark), [Portuguese](prompt_compiler/grammars/pt.lark), [composition](prompt_compiler/grammars/composition.lark) |
| Semantics and verification | [semantics.py](prompt_compiler/semantics.py), [constraints.py](prompt_compiler/constraints.py), [reasoning.py](prompt_compiler/reasoning.py) |
| Evidence and JSON contract | [evidence.py](prompt_compiler/evidence.py), [reporting.py](prompt_compiler/reporting.py), [logic_graph.py](prompt_compiler/logic_graph.py) |
| Streamlit interface | [app.py](app.py), [components and locales](ui) |
| Evaluation | [benchmarks](benchmarks), [tests](tests), [GitHub Actions](.github/workflows/ci.yml) |

spaCy uses a blank tokenizer and explicit [linguistic rules](prompt_compiler/rules.json). Lark produces independently parsed bilingual ASTs with source offsets, lines, and columns. The verifier distinguishes context symbols from decisions, tracks each constraint to an instruction, and checks ambiguous groupings for differences under formalized premises. The evidence gate rejects findings without valid provenance or the required solver result.

## Supported language and operators

Prefer one directive per sentence or list item. Explicit `Scope summary:` and `Escopo resumo:` headings name independent scopes. Headings such as `Instructions:` or `Instruções:` return to the default response scope.

| Construct | English example | Portuguese example |
| --- | --- | --- |
| Required count | `The response must contain at least 80 words.` | `A resposta deve conter pelo menos 80 palavras.` |
| Total and distinct items | `The crate holds at most 2 disks and contains 3 distinct disks.` | `O cofre contém até 2 discos e contém 3 discos distintos.` |
| Output format | `Always return JSON.` | `Sempre retorne JSON.` |
| Prohibition | `Do not execute D.` | `Não execute D.` |
| Permission / recommendation | `May execute D.` / `Should execute D.` | `Pode executar D.` / `Deveria executar D.` |
| Compound sufficient condition | `If A and not B, execute D.` | `Se A e não B, execute D.` |
| Necessary condition | `Execute D only if A.` | `Execute D somente se A.` |
| Exception | `Always return JSON, except when an error occurs.` | `Sempre retorne JSON, exceto quando ocorrer um erro.` |
| Definition | `Consider relevant every problem with severity > 7.` | `Considere relevante todo problema com severidade superior a 7.` |
| Context premise and declaration | `Context load is real. Assume load > 0.5.` | `Contexto load é real. Suponha load > 0,5.` |
| Finite set and cardinality | `Execute exactly 2 of [A,B,C].` | `Execute exatamente 2 de [A,B,C].` |
| Explicit priority | `Rule R1: Return JSON. Rule R2: If A, return CSV. R2 overrides R1.` | `Regra R1: retorne JSON. Regra R2: se A, retorne CSV. R2 tem prioridade sobre R1.` |
| Explicit completeness | `Cover every context with [R1,R2].` | `Cubra todo contexto com [R1,R2].` |

- Boolean conjunction requires every operand. Disjunction is inclusive. Negation complements the operand. Implication `P → Q` prohibits `P ∧ ¬Q`. Equivalence requires both implications. Parenthesize mixed conjunctions and disjunctions to select a grouping. Otherwise the supported groupings may be compared symbolically.
- An `if` condition is sufficient for its obligation. `Only if A` makes `A` necessary for the requested action. An exception negates part of the activation guard. A priority edge disables the lower rule when the higher rule's effective guard holds. Priorities apply to explicitly named obligations within their scope.
- Single-letter and snake-case names can denote symbolic predicates or actions. Expressions targeted by obligations identify decision symbols unless explicitly declared otherwise. Guard-only symbols identify context. Use declarations to assign named Boolean, Integer, or Real variables. Named problem properties and report properties remain distinct.
- Numerical constraints support `<`, `≤`, `=`, `≠`, `≥`, `>`, and inclusive intervals. Counts are nonnegative integers. Explicit totals and distinct counts share a domain when the scope, entity, and item names match. Finite sets are explicit lists of Boolean members with cardinality compiled as a sum of membership indicators. The built-in format enum has JSON, CSV, XML, Markdown, and plain text.
- `MUST` contributes a hard constraint. Prohibitions require negation. `MAY` and `SHOULD` remain visible in the IR and scenario view without adding hard constraints. An explicitly required completeness test checks the union of the named rule guards against the declared context.

### Mathematical verification

Let `B(C)` be the formalized premises and context domains, and `F(C,D)` the active obligations and decision domains. The solver checks `B ∧ F` for global satisfiability. For conditional conflicts it projects the decision variables and searches symbolically for `∃C: B(C) ∧ ¬∃D: F(C,D)`. In a candidate context it checks the original constraints again and extracts source-linked evidence. This procedure avoids enumerating all Boolean context assignments. [Z3 tactic reference](https://microsoft.github.io/z3guide/docs/strategies/summary/)

**PROVEN** means Z3 demonstrated the property under the supported interpretation. **SUSPECTED** means there is linguistic evidence or a difference between possible interpretations. **UNKNOWN** records unsupported interpretation or an incomplete check. A satisfiable model describes one assignment. The exported JSON has deterministic IDs, version and grammar hashes, a SHA-256 input hash, and a canonical serialization for a fixed environment and configuration. Operational timings belong to benchmark data.

For a fully formalized contradiction, Z3 Optimize searches supported edits to the selected proof core. The compiler recompiles the edited prompt and checks that untouched statements, effective guards, and surviving symbol types retain their meaning. It supplies a candidate when all modeled contexts remain feasible and the revised report has no new proven findings.

## Reliability

```sh
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m coverage run -m pytest -q
python -m coverage report
python -m benchmarks.evaluate
python -m benchmarks.reliability.run --smoke
python -m benchmarks.reliability.run --workers 4 --output benchmarks/reliability/results.json
```

Development uses the 64 original prompts. Regression fixtures protect known behaviors, including the 60 historical bilingual prompts used for the baseline comparison. The full evaluation includes 100 frozen unpublished prompts and 100 licensed public prompts. Hypothesis generates 10,000 finite models for exhaustive checks against a Python oracle, plus separate metamorphic, bilingual, adversarial, negative, and repair checks. [Development corpus](benchmarks/development/cases.json) · [Historical corpus](benchmarks/holdout/pairs.json) · [Full evaluation](docs/reliability-hardening.md)

| Metric | v1 development (64) | 2.1.0 development (64) | 2.0.0 historical (60) | 2.1.0 historical (60) |
| --- | ---: | ---: | ---: | ---: |
| Precision | 93.33% | 100.00% | 100.00% | 100.00% |
| Recall | 77.78% | 77.78% | 94.74% | 100.00% |
| F1 | 84.85% | 87.50% | 97.30% | 100.00% |
| False positive rate | 7.14% | 0.00% | 0.00% | 0.00% |
| False negative rate | 22.22% | 22.22% | 5.26% | 0.00% |
| TP / FP / TN / FN | 28 / 2 / 26 / 8 | 28 / 0 / 28 / 8 | 36 / 0 / 22 / 2 | 38 / 0 / 22 / 0 |
| Formal coverage | 58/105 · 55.24% | 58/105 · 55.24% | 105/132 · 79.55% | 108/132 · 81.82% |

The headline unit is a prompt with any annotated problem. The evaluator also checks each prompt/category combination and reports interpretation and verification metrics by language. Formal coverage is the fraction of analyzed instructions compiled to the IR. Semantic coverage counts instructions with a resolved typed interpretation. Unknown rate includes partially interpreted clauses. Stability compares canonical reports over two runs and excludes runs with inconclusive solver results. Latency measures one analysis per prompt on the machine recorded in the snapshot. Missed problems still count against recall when the engine abstains.

The reliability report describes the release thresholds, 95% confidence intervals, sample limitations, and correction results. GitHub provenance verification runs separately from the offline benchmark and from the application. [Development and historical results](benchmarks/published.json) · [v1 baseline](benchmarks/baseline.json) · [Reproduced 2.0.0 baseline](benchmarks/reliability/baseline-2.0.0.json) · [Public source manifest](benchmarks/reliability/public-sources.json)

## Privacy, accessibility, and limits

- The hosting server processes the prompt, up to two reports, and a requested correction in session memory. The app has no accounts, database, public REST API, prompt logs, or shared prompt cache. Avoid entering credentials or confidential information. The detailed JSON can contain excerpts.
- The app uses system fonts and a native multiline input with a local line-number and clipboard enhancement. The plain editor and text dependency list are available as alternatives. Plotly supplies pan, zoom, and node selection. The interface targets WCAG 2.2 AA and has keyboard, contrast, and responsive checks. A complete conformance audit remains pending.
- The engine limits prompts to 12,000 characters and 200 instructions. It caps clause and AST size, nesting, and alternative count. Solver calls have resource limits and a shared time budget. Hard process memory isolation depends on the host.
- Proofs cover the formalized instructions and premises. Free prose, undeclared vocabulary, unsupported scope relations, and complex unrestricted quantification can remain unknown. The verifier reports a representative core per connected group and can omit other conflicts in that group. The tool does not predict correctness or behavior of a model.
- Planned extensions include richer typed entity relations, explicit finite-domain quantifiers, broader controlled phrasing, and exploration of additional independent cores within the same component.

## Publish on Streamlit Community Cloud

Push the branch containing `app.py`, `requirements.txt`, and the tracked assets to a public GitHub repository. In Community Cloud, create an app from that branch, set `app.py` as the entry point, and select Python 3.12. The runtime requires no secrets or model downloads. The GitHub Actions workflow checks Python 3.11 and 3.12 on Linux. Hosting is subject to Community Cloud resource and availability limits. [Deployment instructions](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Community Cloud limits](https://docs.streamlit.io/deploy/streamlit-community-cloud/status)

## License

Released under the [MIT License](LICENSE). The terminal glyph is distributed with the [Lucide and Feather notices](ui/LUCIDE-LICENSE.txt).

Developed by Leonardo Cesca.

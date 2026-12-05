EXAMPLES = {
    "Numeric limits (EN)": "Summarize the article.\nWrite at least 120 words.\nUse at most 80 words.",
    "Conditional conflict (EN)": (
        "Use at most 20 words.\nIf the input has more than 100 words, write at least 40 words."
    ),
    "Condições compatíveis (PT)": (
        "Se a entrada tiver no máximo 100 palavras, use 20 palavras.\n"
        "Se a entrada tiver mais de 100 palavras, use 40 palavras."
    ),
    "Ambiguidades (PT)": (
        "Como mencionado anteriormente, explique {{tema}}.\n"
        "Seja breve. Inclua café e chá ou suco.\nUse no máximo 80 palavras."
    ),
}

ATTRIBUTES = {
    "en": {"bullet_points": "bullet points", "format": "output format"},
    "pt": {
        "words": "palavras", "characters": "caracteres", "sentences": "frases",
        "paragraphs": "parágrafos", "bullet_points": "tópicos",
        "format": "formato de saída", "citations": "citações", "examples": "exemplos",
    },
}

COPY = {
    "en": {
        "intro": "Find ambiguous instructions and prove conflicts in English or Portuguese prompts.",
        "examples": "Examples",
        "select": "Choose an example to load",
        "prompt": "Prompt",
        "placeholder": "Write or paste the instructions you want to check…",
        "analyze": "Analyze Prompt",
        "empty": "Enter a prompt to analyze.",
        "limit": "Shorten the prompt to at most {chars} characters and {clauses} clauses.",
        "diagnosis": "Diagnosis",
        "download": "Download JSON",
        "score": "Prompt Quality Score",
        "coverage": "Formal Coverage",
        "ambiguities": "Ambiguities",
        "contradictions": "Proven Contradictions",
        "metrics": (
            "{parsed} of {total} clauses compiled. The score is a rule-based heuristic "
            "and does not estimate LLM performance."
        ),
        "no_clauses": "The prompt contains no analyzable clauses.",
        "none_found": "The rules found no issues in the analyzed clauses.",
        "unknown": "Clauses without a formal verdict",
        "suggestion": "Suggested edit",
        "input_witness": "Counterexample input: {words} words.",
        "output_witness": "Each value satisfies the other highlighted constraints and violates the indicated one.",
        "clause": "Clause",
        "yes": "included",
        "no": "omitted",
        "contradiction": "Incompatible output constraints",
        "conditional_conflict": "Incompatible constraints under a reachable condition",
        "unreachable_condition": "Unreachable condition",
        "vague_language": "Vague expression",
        "unresolved_placeholder": "Unresolved placeholder",
        "undefined_reference": "Undefined reference",
        "incomplete_conditional": "Incomplete condition",
        "ambiguous_coordination": "Ambiguous grouping",
        "tone_conflict": "Potential tone conflict",
        "unsupported_clause": "Unsupported clause",
        "verification_incomplete": "Verification incomplete",
    },
    "pt": {
        "intro": "Encontre instruções ambíguas e comprove conflitos em prompts em português ou inglês.",
        "examples": "Exemplos",
        "select": "Escolha um exemplo para carregar",
        "prompt": "Prompt",
        "placeholder": "Escreva ou cole as instruções que deseja verificar…",
        "analyze": "Analisar prompt",
        "empty": "Digite um prompt para analisar.",
        "limit": "Reduza o prompt para até {chars} caracteres e {clauses} cláusulas.",
        "diagnosis": "Diagnóstico",
        "download": "Baixar JSON",
        "score": "Pontuação de qualidade",
        "coverage": "Cobertura formal",
        "ambiguities": "Ambiguidades",
        "contradictions": "Contradições comprovadas",
        "metrics": (
            "{parsed} de {total} cláusulas compiladas. A pontuação é heurística "
            "e não estima o desempenho de uma LLM."
        ),
        "no_clauses": "O prompt ficou sem cláusulas analisáveis.",
        "none_found": "As regras não encontraram problemas nas cláusulas analisadas.",
        "unknown": "Cláusulas sem veredito formal",
        "suggestion": "Sugestão de correção",
        "input_witness": "Contraexemplo de entrada: {words} palavras.",
        "output_witness": "Cada valor satisfaz as outras restrições destacadas e viola a restrição indicada.",
        "clause": "Cláusula",
        "yes": "incluído",
        "no": "omitido",
        "contradiction": "Restrições de saída incompatíveis",
        "conditional_conflict": "Restrições incompatíveis em uma condição possível",
        "unreachable_condition": "Condição inalcançável",
        "vague_language": "Expressão vaga",
        "unresolved_placeholder": "Marcador sem valor",
        "undefined_reference": "Referência indefinida",
        "incomplete_conditional": "Condição incompleta",
        "ambiguous_coordination": "Agrupamento ambíguo",
        "tone_conflict": "Possível conflito de tom",
        "unsupported_clause": "Cláusula sem suporte formal",
        "verification_incomplete": "Verificação incompleta",
    },
}

from dataclasses import dataclass


@dataclass(frozen=True)
class Example:
    title: str
    language: str
    prompt: str
    expected: tuple[str, ...] = ()


EXAMPLES = {
    "transitive-pt": Example("Conflito encadeado", "pt",
        "Se A, execute B.\nSe B, execute C.\nSe C, não execute D.\nSe A, execute D.", ("CONDITIONAL_CONFLICT",)),
    "transitive-en": Example("Transitive conflict", "en",
        "If A, execute B.\nIf B, execute C.\nIf C, do not execute D.\nIf A, execute D.", ("CONDITIONAL_CONFLICT",)),
    "numeric-en": Example("Conditional word limits", "en",
        "Use at most 20 words.\nIf the input has more than 100 words, write at least 40 words.", ("CONDITIONAL_CONFLICT",)),
    "numeric-pt": Example("Limites numéricos", "pt",
        "A resposta deve possuir pelo menos 500 palavras.\nA resposta deve possuir no máximo 300 palavras.", ("CONTRADICTION",)),
    "exception-pt": Example("Exceção de formato", "pt",
        "Sempre retorne JSON, exceto quando ocorrer um erro.\nQuando ocorrer um erro, retorne texto."),
    "exception-en": Example("Format exception", "en",
        "Always return JSON, except when an error occurs.\nWhen an error occurs, return plain text."),
    "code-en": Example("Code review", "en",
        "Review the submitted changes.\nInclude citations.\nOmit citations.", ("CONTRADICTION",)),
    "code-pt": Example("Revisão de código", "pt",
        "Revise as mudanças propostas.\nReporte problemas relevantes.", ("UNDEFINED_CRITERION",)),
    "security-en": Example("Security report", "en",
        "Never report errors without evidence.\nAlways return JSON."),
    "security-pt": Example("Relatório de segurança", "pt",
        "Nunca reporte erros sem evidências.\nSempre retorne JSON."),
    "support-en": Example("Customer support", "en",
        "Answer the customer's question.\nUse at most 80 words.\nUse at least 20 words."),
    "support-pt": Example("Atendimento ao cliente", "pt",
        "Responda à pergunta do cliente.\nUse no máximo 80 palavras.\nUse pelo menos 20 palavras."),
    "extract-en": Example("Data extraction", "en",
        "Extract names and dates.\nRespond in JSON.\nOutput format: CSV.", ("CONTRADICTION",)),
    "extract-pt": Example("Extração de dados", "pt",
        "Extraia nomes e datas.\nResponda em JSON.\nFormato de saída: CSV.", ("CONTRADICTION",)),
    "document-en": Example("Document analysis", "en",
        "Summarize the document.\nUse 3 paragraphs.\nInclude links."),
    "document-pt": Example("Análise de documentos", "pt",
        "Resuma o documento.\nUse 3 parágrafos.\nInclua links."),
}

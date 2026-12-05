from itertools import product

from hypothesis import strategies as st

CONTEXT = ("A", "B", "C")
DECISION = ("X", "Y", "Z")


def expressions(names):
    return st.recursive(
        st.sampled_from(names),
        lambda children: st.one_of(
            st.tuples(st.just("not"), children),
            st.tuples(st.sampled_from(("and", "or")), children, children),
        ),
        max_leaves=5,
    )


def models(names):
    return [dict(zip(names, choices, strict=True)) for choices in product((False, True), repeat=len(names))]


def truth(expression, values):
    if isinstance(expression, str):
        return values[expression]
    if not isinstance(expression, tuple):
        return expression
    opcode, *args = expression
    if opcode == "not":
        return not truth(args[0], values)
    if opcode == "and":
        return all(truth(arg, values) for arg in args)
    if opcode == "or":
        return any(truth(arg, values) for arg in args)
    if opcode == "implies":
        return not truth(args[0], values) or truth(args[1], values)
    if opcode == "finite_set":
        return tuple(truth(arg, values) for arg in args)
    if opcode == "sum":
        return sum(truth(args[0], values))
    left, right = (truth(arg, values) for arg in args)
    if opcode in {"eq", "iff"}:
        return left == right
    if opcode == "ne":
        return left != right
    if opcode == "gt":
        return left > right
    if opcode == "ge":
        return left >= right
    if opcode == "lt":
        return left < right
    if opcode == "le":
        return left <= right
    raise ValueError(f"Unsupported oracle operator {opcode}.")


def render(expression, language):
    if isinstance(expression, str):
        return expression
    words = {"en": {"not": "not", "and": "and", "or": "or"},
             "pt": {"not": "não", "and": "e", "or": "ou"}}[language]
    opcode, *args = expression
    if opcode == "not":
        return f"{words[opcode]} ({render(args[0], language)})"
    return f"({render(args[0], language)} {words[opcode]} {render(args[1], language)})"


RULES = st.lists(
    st.tuples(expressions(CONTEXT + DECISION), expressions(DECISION),
              st.one_of(st.none(), expressions(CONTEXT))),
    min_size=1, max_size=5,
)


def prompt_for(rules, language):
    parts = []
    declare = "Context {} is boolean." if language == "en" else "Contexto {} é booleano."
    parts.extend(declare.format(name) for name in CONTEXT)
    decide = "Decision {} is boolean." if language == "en" else "Decisão {} é booleano."
    parts.extend(decide.format(name) for name in DECISION)
    for guard, effect, exception in rules:
        prefix = "If" if language == "en" else "Se"
        suffix = "execute"
        clause = f"{prefix} {render(guard, language)}, {suffix} {render(effect, language)}"
        if exception:
            qualifier = "except when" if language == "en" else "exceto quando"
            clause += f", {qualifier} {render(exception, language)}"
        parts.append(clause + ".")
    return "\n".join(parts)


def satisfies(rules, assignment):
    return all(not truth(guard, assignment) or (exception and truth(exception, assignment))
               or truth(effect, assignment) for guard, effect, exception in rules)

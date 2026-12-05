from dataclasses import replace
from fractions import Fraction

from hypothesis import HealthCheck, Phase, assume, given, seed, settings
from hypothesis import strategies as st

from benchmarks.generated.scenarios import expressions

from .oracle import Obligation, Problem, Variable

FAMILIES = ("boolean", "integer", "rational", "dependency", "cardinality")
MEASUREMENT_SEED = 20261205


def _bool(*names):
    return tuple(Variable(name, "boolean", (False, True)) for name in names)


@st.composite
def _problem(draw, family):
    if family == "boolean":
        context, outputs = _bool("a", "b", "c"), _bool("x", "y", "z")
        predicates = expressions(tuple(v.name for v in context + outputs))
        effects = expressions(tuple(v.name for v in outputs))
        rules = tuple(
            Obligation(draw(effects), tuple(draw(st.lists(predicates, max_size=3))),
                       draw(st.one_of(st.none(), expressions(("a", "b", "c")))))
            for _ in range(draw(st.integers(3, 7)))
        )
        facts = tuple(draw(st.lists(expressions(("a", "b", "c")), max_size=2)))
        return Problem(family, context, outputs, rules, facts)
    if family in {"integer", "rational"}:
        start = draw(st.integers(-200, 200))
        width = draw(st.integers(3, 6))
        numbers = tuple(range(start, start + width)) if family == "integer" else tuple(
            Fraction(4 * start + offset, 4) for offset in range(width)
        )
        scalar_type = "integer" if family == "integer" else "real"
        context = (*_bool("a"), Variable("input_size", scalar_type, numbers))
        outputs = (*_bool("x"), Variable("quantity", scalar_type, numbers))
        comparisons = st.sampled_from(("ge", "le", "gt", "lt", "eq", "ne"))
        tests = st.tuples(comparisons, st.just("input_size"), st.sampled_from(numbers))
        predicates = st.one_of(tests, expressions(("a", "x")))
        effects = st.one_of(st.tuples(comparisons, st.just("quantity"), st.sampled_from(numbers)), expressions(("x",)))
        rules = tuple(
            Obligation(draw(effects), tuple(draw(st.lists(predicates, max_size=2))), draw(st.one_of(st.none(), tests)))
            for _ in range(draw(st.integers(4, 8)))
        )
        return Problem(family, context, outputs, rules)
    if family == "dependency":
        chain = draw(st.permutations(("j", "k", "l", "m", "n", "p", "q")))
        names = tuple(chain[:draw(st.integers(3, 7))])
        antecedent = draw(expressions(("a", "b")))
        rules = [Obligation(names[0], (antecedent,))]
        rules.extend(Obligation(next_name, (name,)) for name, next_name in zip(names[:-1], names[1:], strict=True))
        end = draw(st.integers(-9, 9))
        condition = (("ge", "weight", end),) if draw(st.booleans()) else ()
        # A shared contextual gate varies which chains become inconsistent.
        rules.append(Obligation(("not", names[-1]), condition, draw(st.one_of(st.none(), expressions(("a", "b"))))))
        context = (*_bool("a", "b"), Variable("weight", "integer", tuple(range(end - 1, end + 2))))
        return Problem(family, context, _bool(*names), tuple(rules))
    if family != "cardinality":
        raise ValueError(f"Unknown generator family {family}.")
    names = tuple(draw(st.permutations(("p", "q", "r", "s", "t")))[:draw(st.integers(3, 5))])
    context, outputs = _bool("a", "b"), _bool(*names)
    rules = []
    for _ in range(draw(st.integers(3, 7))):
        members = tuple(draw(st.lists(st.sampled_from(names), min_size=2, max_size=len(names), unique=True)))
        operator = draw(st.sampled_from(("ge", "le", "eq")))
        count = draw(st.integers(0, len(members) + 1))
        condition = tuple(draw(st.lists(expressions(("a", "b")), max_size=2)))
        rules.append(Obligation((operator, ("sum", ("finite_set", *members)), count), condition))
    return Problem(family, context, outputs, tuple(rules))


def generate(count, *, seed_value=MEASUREMENT_SEED, families=FAMILIES, excluded=()):
    """Generate structurally distinct finite problems with a recorded Hypothesis seed."""
    seen = set(excluded)
    collected = []
    for index, family in enumerate(families):
        quota = count // len(families) + (index < count % len(families))
        if not quota:
            continue

        @seed(seed_value + index)
        @settings(
            max_examples=quota, deadline=None, database=None, phases=(Phase.generate,),
            suppress_health_check=(HealthCheck.too_slow, HealthCheck.filter_too_much),
        )
        @given(_problem(family))
        def collect(problem):
            assume(problem not in seen)
            seen.add(problem)
            collected.append(problem)

        collect()
    if len(collected) != count:
        raise RuntimeError(f"Hypothesis generated {len(collected)} of {count} distinct problems.")
    return collected


def equivalent(problem: Problem):
    """Change logical structure without changing any truth assignment."""
    rules = []
    for rule in problem.rules:
        effect = rule.consequent
        cardinality = isinstance(effect, tuple) and isinstance(effect[1], tuple) and effect[1][0] == "sum"
        if not cardinality:
            if isinstance(effect, tuple) and effect[0] in {"and", "or"}:
                swapped = "and" if effect[0] == "or" else "or"
                effect = ("not", (swapped, *(("not", item) for item in effect[1:])))
            else:
                effect = ("not", ("not", effect))
        rules.append(replace(rule, consequent=effect, guards=tuple(reversed(rule.guards))))
    return replace(problem, rules=tuple(rules))


def repair_problem(index):
    threshold = index - 120
    untouched = Variable("keep", "boolean", (False, True))
    if index % 3 == 1:
        size = Variable("credit", "integer", tuple(range(threshold, threshold + 3)))
        return Problem("repair_dependency", _bool("a"), (*_bool("p", "q", "r"), size, untouched), (
            Obligation("p", ("a",)), Obligation("q", ("p",)), Obligation(("not", "r"), ("q",)),
            Obligation("r", ("a",)), Obligation(("eq", "credit", threshold + 1)), Obligation("keep"),
        ))
    if index % 3 == 2:
        fractions = tuple(Fraction(4 * threshold + step, 4) for step in range(5))
        return Problem("repair_real", _bool("a"), (Variable("credit", "real", fractions), untouched), (
            Obligation(("ge", "credit", fractions[3]), ("a",)),
            Obligation(("le", "credit", fractions[1]), ("a",)),
            Obligation("keep"),
        ))
    context = () if index % 2 == 0 else _bool("a", "b")
    x_guard = ("a",) if context else ()
    y_guard = ("b",) if context else ()
    return Problem("repair_integer", context, (Variable("credit", "integer", tuple(range(threshold, threshold + 6))), untouched), (
        Obligation(("ge", "credit", threshold + 4), x_guard),
        Obligation(("le", "credit", threshold + 1), y_guard),
        Obligation("keep"),
    ))

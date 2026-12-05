from collections import defaultdict
from dataclasses import dataclass

import z3

from .formal import Instruction, Interval
from .models import Counterexample, OutputExample, Span


@dataclass(frozen=True)
class Verification:
    code: str
    spans: tuple[Span, ...]
    counterexample: Counterexample | None = None


def _bounds(variable, interval):
    expressions = []
    if interval.minimum is not None:
        expressions.append(variable >= interval.minimum)
    if interval.maximum is not None:
        expressions.append(variable <= interval.maximum)
    return expressions


def _solver(context):
    solver = z3.Solver(ctx=context)
    solver.set(rlimit=100_000)
    return solver


def _input_solver(context):
    variable = z3.Int("input_words", ctx=context)
    solver = _solver(context)
    solver.add(variable >= 0)
    return solver, variable


def _branches(rules: list[Instruction]):
    base = tuple(index for index, rule in enumerate(rules) if rule.input_words is None)
    guarded = [(index, rule.input_words) for index, rule in enumerate(rules) if rule.input_words is not None]
    yield None, base

    # Membership is constant between successive endpoints in the nonnegative integer domain.
    starts = {0}
    for _, guard in guarded:
        if guard.minimum is not None and guard.minimum > 0:
            starts.add(guard.minimum)
        if guard.maximum is not None and guard.maximum >= 0:
            starts.add(guard.maximum + 1)
    seen = set()
    for start in sorted(starts):
        active = tuple(index for index, guard in guarded if guard.contains(start))
        if active and active not in seen:
            yield start, tuple(sorted(base + active))
            seen.add(active)


def _output_solver(context, rules):
    solver = _solver(context)
    requirement = rules[0].output.requirement
    if isinstance(requirement, Interval):
        variable = z3.Int("output", ctx=context)
        solver.add(variable >= 0)
        expressions = [z3.And(*_bounds(variable, rule.output.requirement)) for rule in rules]
    elif isinstance(requirement, bool):
        variable = z3.Bool("output", ctx=context)
        expressions = [variable == rule.output.requirement for rule in rules]
    else:
        variable = z3.String("output", ctx=context)
        expressions = [variable == rule.output.requirement for rule in rules]
    tags = [z3.Bool(f"clause_{index}", ctx=context) for index in range(len(rules))]
    solver.add(*(z3.Implies(tag, expression) for tag, expression in zip(tags, expressions, strict=True)))
    return solver, variable, tags, expressions


def _minimal_core(solver, tags, active):
    core_tags = set(solver.unsat_core())
    core = [index for index in active if tags[index] in core_tags]
    for index in tuple(core):
        if solver.check(*(tags[other] for other in core if other != index)) == z3.unsat:
            core.remove(index)
    return tuple(core)


def _examples(solver, output, tags, expressions, rules, core):
    examples = []
    for excluded in core:
        others = [tags[index] for index in core if index != excluded]
        if solver.check(*others, z3.Not(expressions[excluded])) != z3.sat:
            continue
        value = solver.model().eval(output, model_completion=True)
        if z3.is_int_value(value):
            raw = value.as_long()
        elif z3.is_bool(value):
            raw = z3.is_true(value)
        else:
            raw = value.as_string()
        examples.append(OutputExample(raw, rules[excluded].source))
    return tuple(examples)


def _check_attribute(context, rules, attribute):
    solver, output, tags, expressions = _output_solver(context, rules)
    input_solver, input_words = _input_solver(context)
    reported = []
    incomplete = False
    for start, active in _branches(rules):
        if not active or any(set(core).issubset(active) for core in reported):
            continue
        result = solver.check(*(tags[index] for index in active))
        if result == z3.unknown:
            incomplete = True
        if result != z3.unsat:
            continue
        core = _minimal_core(solver, tags, active)
        witness = None
        if start is not None:
            guards = [rules[index].input_words for index in core if rules[index].input_words is not None]
            guard_terms = [term for guard in guards for term in _bounds(input_words, guard)]
            if input_solver.check(input_words == start, *guard_terms) != z3.sat:
                incomplete = True
                continue
            witness = input_solver.model()[input_words].as_long()
        spans = tuple(rules[index].source for index in core)
        counterexample = Counterexample(
            attribute, witness, _examples(solver, output, tags, expressions, rules, core),
        )
        code = "conditional_conflict" if witness is not None else "contradiction"
        yield Verification(code, spans, counterexample)
        reported.append(core)
        if start is None:
            break
    if incomplete:
        yield Verification("verification_incomplete", tuple(rule.source for rule in rules))


def verify(instructions: list[Instruction]) -> list[Verification]:
    if not instructions:
        return []
    # Each Streamlit session may call verify from a different thread.
    context = z3.Context()
    input_solver, input_words = _input_solver(context)
    by_attribute = defaultdict(list)
    results = []
    for instruction in instructions:
        guard = instruction.input_words
        if guard is not None and not guard.contains(max(0, guard.minimum or 0)):
            result = input_solver.check(*_bounds(input_words, guard))
            code = "unreachable_condition" if result == z3.unsat else "verification_incomplete"
            results.append(Verification(code, (instruction.source,)))
            continue
        by_attribute[instruction.output.attribute].append(instruction)
    for attribute, rules in by_attribute.items():
        results.extend(_check_attribute(context, rules, attribute))
    return results

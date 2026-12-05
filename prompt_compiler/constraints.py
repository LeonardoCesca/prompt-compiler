import z3

from .semantics import FORMATS, Scope
from .syntax import Expr


class Constraints:
    """Translate typed semantic expressions into one isolated Z3 context."""

    def __init__(self, scope: Scope):
        self.ctx = z3.Context()
        constructors = {"boolean": z3.Bool, "integer": z3.Int, "real": z3.Real, "enum": z3.Int}
        self.symbols = scope.symbols
        self.variables = {name: constructors[item.sort](name, ctx=self.ctx) for name, item in scope.symbols.items()}
        self.domains = {}
        self.count_relations = {}
        for name, item in scope.symbols.items():
            variable = self.variables[name]
            if item.domain == "nonnegative":
                self.domains[name] = variable >= 0
            if item.domain == "output_format":
                self.domains[name] = z3.And(variable >= 0, variable < len(FORMATS))
            if name.startswith("cardinality.distinct."):
                total_name = name.replace("cardinality.distinct.", "cardinality.total.", 1)
                if total_name in self.variables:
                    total = self.variables[total_name]
                    # A nonempty collection has at least one distinct member.
                    self.count_relations[name, total_name] = z3.And(variable <= total, z3.Implies(total > 0, variable > 0))

    def connected_names(self, names):
        relevant = set(names)
        for pair in self.count_relations:
            if relevant.intersection(pair):
                relevant.update(pair)
        return relevant

    def domain_constraints(self, names=None):
        relevant = set(self.variables) if names is None else self.connected_names(names)
        unary = [constraint for name, constraint in self.domains.items() if name in relevant]
        coupled = [constraint for pair, constraint in self.count_relations.items() if relevant.issuperset(pair)]
        return tuple(unary + coupled)

    def expression(self, node: Expr):
        op = node.op
        if op == "ref":
            return self.variables[node.value]
        if op == "number":
            text = str(node.value)
            return z3.RealVal(text, ctx=self.ctx) if "." in text else z3.IntVal(text, ctx=self.ctx)
        if op == "enum":
            return z3.IntVal(FORMATS.index(node.value), ctx=self.ctx)
        if op == "boolean":
            return z3.BoolVal(node.value, ctx=self.ctx)
        children = [self.expression(child) for child in node.children]
        if op == "and":
            return z3.And(*children)
        if op == "or":
            return z3.Or(*children)
        if op == "not":
            return z3.Not(children[0])
        if op == "implies":
            return z3.Implies(*children)
        if op == "finite_set":
            return tuple(children)
        if op == "sum":
            return z3.Sum(*(z3.If(member, 1, 0) for member in children[0]))
        lhs, rhs = children
        if op in {"eq", "iff"}:
            return lhs == rhs
        if op == "ne":
            return lhs != rhs
        if op == "ge":
            return lhs >= rhs
        if op == "le":
            return lhs <= rhs
        if op == "gt":
            return lhs > rhs
        if op == "lt":
            return lhs < rhs
        raise AssertionError(f"Unsupported semantic operator: {op}")

    def conjunction(self, expressions):
        return z3.And(*expressions) if expressions else z3.BoolVal(True, self.ctx)

    def values(self, model, names):
        return {name: self.value(model.eval(self.variables[name], model_completion=True), name) for name in sorted(names)}

    def value(self, expression, name):
        if self.symbols[name].sort == "enum":
            return FORMATS[expression.as_long()]
        if z3.is_bool(expression):
            return z3.is_true(expression)
        if z3.is_int_value(expression):
            return expression.as_long()
        return str(expression)  # Exact rational string for real values.

    def literal(self, value, name):
        if self.symbols[name].sort == "enum":
            return FORMATS.index(value)
        return value

"""Calculator: safe arithmetic via an AST whitelist (never ``eval``).

Only numeric literals, + - * / // % **, unary +/-, parentheses and a few
pure functions are accepted. Anything else (names, attributes, calls to
other functions, comprehensions, strings) is rejected before evaluation.
Size limits stop "9**9**9"-style resource exhaustion.
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.services.tools.base import Tool, ToolContext, ToolError

MAX_EXPRESSION_LENGTH = 200
MAX_EXPONENT = 100
MAX_MAGNITUDE = 1e15

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {"round": round, "abs": abs, "min": min, "max": max, "sqrt": math.sqrt}


class CalculatorInput(BaseModel):
    expression: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_EXPRESSION_LENGTH)] = Field(
        description="Arithmetic only, e.g. '412.5 * 3' or 'round((96.75 - 38) / 38 * 100, 1)'."
    )


class CalculatorOutput(BaseModel):
    expression: str
    result: float


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ToolError(f"Exponent {right} exceeds the limit of {MAX_EXPONENT}.")
        try:
            value = _BINARY[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ToolError("Division by zero.") from exc
        return _bounded(value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_evaluate(node.operand))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCTIONS
        and not node.keywords
        and 1 <= len(node.args) <= 5
    ):
        args = [_evaluate(arg) for arg in node.args]
        try:
            return _bounded(_FUNCTIONS[node.func.id](*args))
        except (ValueError, TypeError) as exc:
            raise ToolError(f"Invalid arguments for {node.func.id}: {exc}") from exc
    raise ToolError(f"Unsupported element in expression: {type(node).__name__}. Use numbers and + - * / // % ** only.")


def _bounded(value: float) -> float:
    if isinstance(value, complex) or not math.isfinite(value) or abs(value) > MAX_MAGNITUDE:
        raise ToolError("The result is out of range.")
    return value


def calculate(expression: str) -> float:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Not a valid arithmetic expression: {expression!r}") from exc
    return float(_evaluate(tree))


class CalculatorTool(Tool):
    tool_id = "calculator"
    name = "Calculator"
    description = "Evaluates arithmetic expressions exactly (totals, differences, percentages, unit costs)."
    input_model = CalculatorInput
    output_model = CalculatorOutput
    usage_restrictions = [
        "Use only for arithmetic on numbers that appear in retrieved documents or in the user's question.",
        "Never use it to invent figures that are not in the documents.",
    ]

    def execute(self, arguments: CalculatorInput, context: ToolContext) -> CalculatorOutput:  # type: ignore[override]
        result = calculate(arguments.expression)
        return CalculatorOutput(expression=arguments.expression, result=round(result, 10))

import ast
import re
from collections.abc import Iterator, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BULAT = ROOT / "src" / "bulat"
QUOTE_SOURCES = (BULAT / "quoting" / "calc.py", BULAT / "services" / "inquiry_metal.py")
QUOTE_MODEL = BULAT / "quoting" / "model.py"
RU_TS = ROOT / "web" / "src" / "i18n" / "ru.ts"


def _function_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [parameter.arg for parameter in (*node.args.posonlyargs, *node.args.args)]


def _constructor_parameters(node: ast.ClassDef) -> list[str]:
    for member in node.body:
        if isinstance(member, ast.FunctionDef) and member.name == "__init__":
            return _function_parameters(member)[1:]

    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name) and decorator.id == "dataclass":
            return [
                member.target.id for member in node.body
                if isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name)
            ]
    return []


def _string_arguments(call: ast.Call, parameters: Sequence[str]) -> Iterator[tuple[str, str]]:
    for parameter, argument in zip(parameters, call.args):
        if isinstance(argument, ast.Starred):
            break
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            yield parameter, argument.value
    for keyword in call.keywords:
        if keyword.arg is not None and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
            yield keyword.arg, keyword.value.value


def _collect_quote_keys(sources: tuple[ast.Module, ...], model: ast.Module) -> tuple[set[str], set[str]]:
    signatures: dict[str, list[str]] = {}
    for tree in (model, *sources):
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                signatures[node.name] = _function_parameters(node)
            elif isinstance(node, ast.ClassDef):
                signatures[node.name] = _constructor_parameters(node)

    labels: set[str] = set()
    reasons: set[str] = set()
    keys = {"label": labels, "missing": reasons}
    for tree in sources:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                parameters = signatures.get(node.func.id, ()) if isinstance(node.func, ast.Name) else ()
                for parameter, argument in _string_arguments(node, parameters):
                    if parameter in keys:
                        keys[parameter].add(argument)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(target, ast.Name) and target.id == "missing" for target in targets):
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        reasons.add(node.value.value)
    return labels, reasons


def _collect_inquiry_reasons(sources: tuple[ast.Module, ...]) -> set[str]:
    reasons: set[str] = set()
    for tree in sources:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (
                isinstance(node.func, ast.Name) and node.func.id == "inquiry_error"
                or isinstance(node.func, ast.Attribute) and node.func.attr == "error"
            ):
                reasons.update(value for parameter, value in _string_arguments(node, ("field", "reason"))
                               if parameter == "reason")
            elif isinstance(node, ast.FunctionDef) and node.name == "mark_name_reason":
                reasons.update(
                    statement.value.value for statement in ast.walk(node)
                    if isinstance(statement, ast.Return) and isinstance(statement.value, ast.Constant)
                    and isinstance(statement.value.value, str)
                )
    return reasons


def test_collect_quote_keys():
    source = ast.parse('''
def fixed_line(origin, /, label, amount, missing=None, note=None):
    pass

class QuoteLine:
    def __init__(self, label, note):
        pass

fixed_line(
    "other_origin", "multiline_label",
    q2(Decimal("0")) + Decimal("1"), "multiline_reason", "other_note",
)
MetalInput(q2(Decimal("0")), "singleline_reason", "other_fingerprint")
QuoteLine("class_label", "other_description")
line(label="keyword_label", missing="keyword_reason", note="other_keyword")
missing = "assigned_reason"
note = "other_assignment"
''')
    model = ast.parse('''
@dataclass(frozen=True)
class MetalInput:
    amount: Decimal
    missing: str
    fingerprint: str
''')

    labels, reasons = _collect_quote_keys((source,), model)
    assert labels == {"multiline_label", "class_label", "keyword_label"}
    assert reasons == {"multiline_reason", "singleline_reason", "keyword_reason", "assigned_reason"}


def test_every_quote_label_and_missing_reason_has_a_translation():
    sources = tuple(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)) for path in QUOTE_SOURCES)
    model = ast.parse(QUOTE_MODEL.read_text(encoding="utf-8"), filename=str(QUOTE_MODEL))
    labels, reasons = _collect_quote_keys(sources, model)
    assert labels
    assert reasons
    assert {"tonnage", "program", "metal_parts", "metal_manual", "other", "splices"} <= labels
    assert {
        "no_mass", "no_tariff", "no_rate", "no_metal_price", "no_manual_metal", "metal_uncuttable", "metal_not_computed",
    } <= reasons

    translations = set(re.findall(
        r'(?m)^[ \t]*"(inquiry\.(?:line|missing)\.[^"]+)"\s*:',
        RU_TS.read_text(encoding="utf-8"),
    ))
    expected = {f"inquiry.line.{label}" for label in labels} | {f"inquiry.missing.{reason}" for reason in reasons}
    assert expected <= translations, f"Missing translations in ru.ts: {', '.join(sorted(expected - translations))}"


def test_collect_inquiry_reasons():
    source = ast.parse('''
inquiry_error('field', 'positional_reason', position=1)
inquiry_error(reason='keyword_reason', field='field')
location.error(min(extra), 'method_reason')
location.error(field='field', reason='method_keyword_reason')
unrelated('field', 'unrelated_reason')
unrelated(reason='unrelated_keyword')

def mark_name_reason(value):
    if not value:
        return 'mark_reason'
    return None

def unrelated_return():
    return 'unrelated_return'
''')

    assert _collect_inquiry_reasons((source,)) == {
        "positional_reason", "keyword_reason", "method_reason", "method_keyword_reason", "mark_reason",
    }


def test_every_inquiry_validation_reason_has_a_translation():
    paths = (QUOTE_MODEL, BULAT / "services" / "inquiry_metal.py")
    sources = tuple(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)) for path in paths)
    reasons = _collect_inquiry_reasons(sources)
    assert {"mark_reused", "precision", "not_utf8", "parts_present", "customer_metal"} <= reasons
    translations = set(re.findall(r'(?m)^[ \t]*"(inquiry\.reason\.[^"]+)"\s*:', RU_TS.read_text(encoding="utf-8")))
    expected = {f"inquiry.reason.{reason}" for reason in reasons}
    assert expected <= translations, f"Missing translations in ru.ts: {', '.join(sorted(expected - translations))}"


def test_manual_metal_screen_translations():
    translations = dict(re.findall(
        r'(?m)^[ \t]*"(inquiry\.[^"]+)"\s*:\s*"([^"]*)",',
        RU_TS.read_text(encoding="utf-8"),
    ))
    expected = {
        "inquiry.line.metal_manual": "Металл суммой",
        "inquiry.missing.no_manual_metal": "Сумма металла не задана",
        "inquiry.metal.manual.label": "Металл суммой, ₽",
        "inquiry.metal.manual.hint": "Ведомости деталей нет — металл вводится вручную",
        "inquiry.metal.manual.save": "Сохранить сумму",
    }
    assert {key: translations.get(key) for key in expected} == expected
    assert "inquiry.card.price.metal_without_tonnage" not in translations
    assert "inquiry.card.price.total_without_tonnage_metal" not in translations

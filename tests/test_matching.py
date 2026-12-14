from decimal import Decimal
from uuid import uuid4

from bulat.domain import MoneyCategory, MoneyDirection
from bulat.matching import Match, OpenInvoice, OpFacts, UserRule, invoice_number_found, match_operation


IN, OUT = MoneyDirection.IN, MoneyDirection.OUT
CLIENT = "0011111111"
OWN = "0012345673"
STRANGER = "0099999999"
LANDLORD = "0012340000"
OWN_ACCOUNT = "00702810000000000001"


def invoice(number="15", outstanding="1000", tax_id=CLIENT):
    return OpenInvoice(uuid4(), uuid4(), number, tax_id, Decimal(outstanding))


def facts(amount="500", direction=IN, *, tax_id=CLIENT, account=None, purpose=None):
    return OpFacts(direction, Decimal(amount), tax_id, account, purpose)


def rule(category=MoneyCategory.RENT, *, direction=None, tax_id=None, purpose=None, order_id=None):
    return UserRule(uuid4(), direction, tax_id, purpose, category, order_id)


def match(op, *, own_tax_ids=(), own_accounts=(), invoices=(), rules=(), known_numbers=()):
    return match_operation(
        op, own_tax_ids=frozenset(own_tax_ids), own_accounts=frozenset(own_accounts),
        invoices=list(invoices), rules=list(rules), known_numbers=frozenset(known_numbers),
    )


def test_own_transfer():
    transfer = Match("own_transfer", MoneyCategory.TRANSFER)
    for direction in (IN, OUT):
        assert match(facts("1", direction, tax_id=OWN), own_tax_ids={OWN}) == transfer
        # Свой номер счёта при чужом ИНН — тоже свой перевод.
        assert match(facts("1", direction, tax_id=STRANGER, account=OWN_ACCOUNT), own_accounts={OWN_ACCOUNT}) == transfer
    assert match(facts("1", tax_id=None, account=OWN_ACCOUNT), own_accounts={OWN_ACCOUNT}) == transfer
    # Пустые ИНН и номер — не свои, даже если пустое значение попало в контекст.
    empty = dict(own_tax_ids={""}, own_accounts={""})
    assert match(facts("1", tax_id=STRANGER, account=""), **empty) is None
    assert match(facts("1", OUT, tax_id="", account=None), **empty) is None
    assert match(facts("1", tax_id=None, account=None), **empty) is None


def test_invoice_number_boundaries():
    found = invoice("15", "1000")
    receipt = Match("invoice_number", MoneyCategory.CLIENT_RECEIPT, found.order_id, found.id)
    for purpose in ("Оплата по счету № 15 от 01.10.2026", "оплата сч.15, НДС не облагается", "Счёт N15"):
        assert invoice_number_found(purpose, "15")
        assert match(facts("500", purpose=purpose), invoices=[found]) == receipt
    for purpose in (
        "Оплата по счёту №150",
        "Оплата по счету № 1-15",
        "Оплата по договору от 15.10.2026",
        "Сумма 15 000-00, счет 7",
        "INN 15",
    ):
        assert not invoice_number_found(purpose, "15")
        assert match(facts("500", purpose=purpose), invoices=[found]) is None
    assert not invoice_number_found(None, "15")
    assert match(facts("500", purpose=None), invoices=[found]) is None


def test_invoice_number_single_candidate_no_overpayment():
    first, second = invoice("15"), invoice("16")
    assert match(facts("500", purpose="Оплата по счетам № 15, № 16"), invoices=[first, second]) is None
    assert match(facts("1500", purpose="счет 15"), invoices=[first]) is None
    # Оплата ровно в остаток — ещё не переплата.
    assert match(facts("1000", purpose="счет 15"), invoices=[first]).rule == "invoice_number"
    # Кандидаты — только счета того же клиента: счёт 15 другого ИНН не мешает.
    foreign = invoice("15", tax_id=STRANGER)
    assert match(facts("500", purpose="счет 15"), invoices=[first, foreign]).invoice_id == first.id
    # Правила по счетам — только для прихода и только при известном ИНН клиента.
    assert match(facts("500", OUT, purpose="счет 15"), invoices=[first]) is None
    assert match(facts("500", tax_id=None, purpose="счет 15"), invoices=[first]) is None


def test_invoice_amount_rule():
    found = invoice("77", "500")
    assert match(facts("500"), invoices=[found]) == Match(
        "invoice_amount", MoneyCategory.CLIENT_RECEIPT, found.order_id, found.id,
    )
    assert match(facts("500", OUT), invoices=[found]) is None
    assert match(facts("400"), invoices=[found]) is None
    assert match(facts("500"), invoices=[found, invoice("78", "500")]) is None
    assert match(facts("500", tax_id=STRANGER), invoices=[found]) is None
    assert match(facts("500", tax_id=None), invoices=[found]) is None
    # Назначение называет другой открытый счёт клиента — сумма не решает: в очередь (решение контроллера).
    named, same_amount = invoice("15", "400"), invoice("16", "600")
    assert match(facts("600", purpose="Оплата по счету № 15"), invoices=[named, same_amount]) is None


def test_user_rules():
    landlord = rule(tax_id=LANDLORD)
    assert match(facts("1", OUT, tax_id=LANDLORD, purpose="x"), rules=[landlord]) == Match(
        f"user:{landlord.id}", MoneyCategory.RENT,
    )
    assert match(facts("1", OUT, tax_id=STRANGER, purpose="x"), rules=[landlord]) is None
    salary = rule(MoneyCategory.SALARY, purpose="заработн")
    got = match(facts("1", OUT, tax_id=STRANGER, purpose="ПЕРЕЧИСЛЕНИЕ ЗАРАБОТНОЙ ПЛАТЫ"), rules=[salary])
    assert got.category is MoneyCategory.SALARY
    assert match(facts("1", OUT, tax_id=STRANGER, purpose=None), rules=[salary]) is None
    # ИНН и подстрока — нужны оба условия.
    both = rule(tax_id=LANDLORD, purpose="аренд")
    assert match(facts("1", OUT, tax_id=LANDLORD, purpose="Аренда за ноябрь"), rules=[both]).rule == f"user:{both.id}"
    assert match(facts("1", OUT, tax_id=LANDLORD, purpose="Коммунальные услуги"), rules=[both]) is None
    assert match(facts("1", OUT, tax_id=STRANGER, purpose="Аренда за ноябрь"), rules=[both]) is None
    # Направление.
    outgoing = rule(direction=OUT, purpose="аренд")
    assert match(facts("1", OUT, tax_id=STRANGER, purpose="Аренда"), rules=[outgoing]).rule == f"user:{outgoing.id}"
    assert match(facts("1", IN, tax_id=STRANGER, purpose="Аренда"), rules=[outgoing]) is None
    # Статья и заказ берутся из правила.
    order_id = uuid4()
    metal = rule(MoneyCategory.MATERIALS, tax_id=STRANGER, order_id=order_id)
    assert match(facts("1", OUT, tax_id=STRANGER), rules=[metal]) == Match(
        f"user:{metal.id}", MoneyCategory.MATERIALS, order_id,
    )
    # Из двух подходящих выигрывает первое по списку.
    first, second = rule(purpose="аренд"), rule(MoneyCategory.SALARY, purpose="аренд")
    assert match(facts("1", OUT, purpose="Аренда"), rules=[first, second]).rule == f"user:{first.id}"


def test_rule_precedence():
    found = invoice("15", "1000")
    anything = rule(purpose="счет")
    op = facts("500", purpose="счет 15")
    assert match(op, own_tax_ids={CLIENT}, invoices=[found], rules=[anything]).rule == "own_transfer"
    assert match(op, invoices=[found], rules=[anything]).rule == "invoice_number"
    assert match(facts("1000", purpose="счет"), invoices=[found], rules=[anything]).rule == "invoice_amount"
    # Правило номера не сработало (переплата) — правило пользователя ещё может сработать.
    assert match(facts("1500", purpose="счет 15"), invoices=[found], rules=[anything]).rule == f"user:{anything.id}"


def test_named_settled_invoice_goes_to_queue():
    # № 15 погашен или отменён: среди открытых его нет, но номер известен. У № 16 того же клиента остаток равен
    # платежу — правило суммы молчит, правило пользователя тоже: неуверенное — в очередь (спека §7.4).
    open_16 = invoice("16", "1000")
    receipts = rule(MoneyCategory.CLIENT_RECEIPT, tax_id=CLIENT)
    paid_again = facts("1000", purpose="Оплата по счету № 15 от 01.10.2026")
    known = [(CLIENT, "15"), (CLIENT, "16")]
    assert match(paid_again, invoices=[open_16], rules=[receipts], known_numbers=known) is None
    # Без известного номера в назначении — прежний путь: правило суммы.
    assert match(facts("1000", purpose="Оплата по договору"), invoices=[open_16], rules=[receipts],
                 known_numbers=known).rule == "invoice_amount"
    # № 15 известен только у другого клиента — для этого плательщика он ничего не значит.
    assert match(paid_again, invoices=[open_16], rules=[receipts],
                 known_numbers=[(STRANGER, "15")]).rule == "invoice_amount"
    # Названный открытый счёт по-прежнему разносится по номеру.
    assert match(facts("1000", purpose="Оплата по счету № 16"), invoices=[open_16], rules=[receipts],
                 known_numbers=known).rule == "invoice_number"


def test_blank_invoice_number_is_never_found():
    # Пустой номер совпал бы почти с любым назначением: «счету» плюс пустая строка.
    assert invoice_number_found("Оплата по счету № 15", "") is False
    assert invoice_number_found("Оплата n 3", "  ") is False
    assert invoice_number_found("счет", "") is False
    assert match(facts("500", purpose="Оплата по счету № 77"), invoices=[invoice("", "600"), invoice("78", "700")]) is None

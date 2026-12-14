"""Маскировка персональных данных перед моделью (D3). Данные вымышленные, реквизиты начинаются с 00."""

import pytest

from bulat.privacy import MaskContext, MaskingRefused, assert_masked, mask, mask_counterparty

CASES = [
    ("ИНН 001234567890", "ИНН [ИНН-1]"),
    ("ИНН 0012345673", "ИНН [ИНН-1]"),
    ("р/с 00702810000000000099", "р/с [СЧЁТ-1]"),
    ("СНИЛС 001-002-003 04", "СНИЛС [СНИЛС-1]"),
    ("тел. +7 (900) 000-00-01", "тел. [ТЕЛ-1]"),
    ("тел 89000000002", "тел [ТЕЛ-1]"),
    ("почта demo@example.test", "почта [EMAIL-1]"),
    ("паспорт 00 00 000001", "паспорт [ДОК-1]"),
    ("Петрова Анна Сергеевна", "[ЛИЦО-1]"),
    ("от Петровой Анны Сергеевны", "от [ЛИЦО-1]"),
    ("Анна Сергеевна Петрова", "[ЛИЦО-1]"),
    ("ИП Сидоров С. С.", "[ЛИЦО-1]"),
    ("Индивидуальный предприниматель Сидоров Семён", "[ЛИЦО-1]"),
    ("Сидоров С.С. возврат", "[ЛИЦО-1] возврат"),
    ("С. С. Сидоров", "[ЛИЦО-1]"),
    ("Иванову Ивану Петровичу", "[ЛИЦО-1]"),
    ("ИНН 001234567890 р/с 00702810000000000099", "ИНН [ИНН-1] р/с [СЧЁТ-1]"),
    ("от 01.11.2026 800000.00", "от 01.11.2026 800000.00"),
    ("оплата по заказу Д-005", "оплата по заказу Д-005"),
    ("по счёту № 15 от 03.11.2026", "по счёту № 15 от 03.11.2026"),
    ("ООО «Демо-Металл»", "ООО «Демо-Металл»"),
    ("АО «Стальмост Демо»", "АО «Стальмост Демо»"),
    ("в т.ч. НДС 20% 133333.33", "в т.ч. НДС 20% 133333.33"),
    ("электроды МР-3 4 мм, 10 пачек", "электроды МР-3 4 мм, 10 пачек"),
]


@pytest.mark.parametrize("text, expected", CASES)
def test_mask_table(text, expected):
    assert mask(text, MaskContext()) == expected


def test_same_value_same_label():
    ctx = MaskContext()
    masked = mask("ИНН 001234567890, повторно 001234567890, другой 009876543210", ctx)
    assert masked == "ИНН [ИНН-1], повторно [ИНН-1], другой [ИНН-2]"
    # Контекст общий для назначения и контрагента одной операции: одно лицо — одна метка.
    assert mask_counterparty("Мастерская Демо", "001234567890", ctx) == "[ЛИЦО-1]"
    assert mask("оплата Мастерская Демо", ctx) == "оплата Мастерская Демо"
    assert mask_counterparty("Мастерская  демо", "001234567890", ctx) == "[ЛИЦО-1]"


def test_counterparty_with_12_digit_inn_is_person():
    ctx = MaskContext()
    person = mask_counterparty("Мастерская Демо", "001234567890", ctx)
    company = mask_counterparty("ООО «Демо-Металл»", "0012345673", ctx)
    assert person == "[ЛИЦО-1]"
    assert company == "ООО «Демо-Металл»"
    for result in (person, company):
        assert "001234567890" not in result
        assert "0012345673" not in result


def test_assert_masked_refuses_long_digits():
    ctx = MaskContext()
    with pytest.raises(MaskingRefused) as raw:
        assert_masked("тел 9000000003")
    assert str(raw.value) == "digits"
    assert "0000" not in str(raw.value)
    with pytest.raises(MaskingRefused) as unmatched:
        assert_masked(mask("код 00000000001", ctx))
    assert str(unmatched.value) == "digits"
    assert "0000" not in str(unmatched.value)


def test_assert_masked_refuses_name_with_initials():
    with pytest.raises(MaskingRefused) as exc:
        assert_masked("Кузнецов А.Б.")
    assert str(exc.value) == "initials"
    assert "Кузнецов" not in str(exc.value)


def test_assert_masked_passes_masked_text():
    for text, _expected in CASES:
        assert_masked(mask(text, MaskContext()))


@pytest.mark.parametrize("text, expected", [
    ("перевод от ПЕТРОВ П.П.", "перевод от [ЛИЦО-1]"),
    ("ИВАНОВ ИВАН ИВАНОВИЧ", "[ЛИЦО-1]"),
    ("ИВАН ИВАНОВИЧ ИВАНОВ", "[ЛИЦО-1]"),
    ("возврат подотчёта Петровой А.", "возврат подотчёта [ЛИЦО-1]"),
    ("оплата для А. Петровой", "оплата для [ЛИЦО-1]"),
    ("тел 912 345-67-89", "тел [ТЕЛ-1]"),
    ("тел (912) 345-67-89", "тел [ТЕЛ-1]"),
    ("ВОЗВРАТ ПОДОТЧЕТНЫХ СУММ ИВАНОВ И.И.", "ВОЗВРАТ ПОДОТЧЕТНЫХ СУММ [ЛИЦО-1]"),
    ("Петрова Т.Н.", "[ЛИЦО-1]"),
    ("возврат Петров С.Г.", "возврат [ЛИЦО-1]"),
    ("ОПЛАТА ИП ПЕТРОВ ПО СЧЕТУ 15", "ОПЛАТА [ЛИЦО-1] ПО СЧЕТУ 15"),
    ("ИП ПЕТРОВ П.П.", "[ЛИЦО-1]"),
    ("ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ ПЕТРОВ П.П.", "[ЛИЦО-1]"),
], ids=["upper_initials", "upper_fio", "upper_name_patronymic_surname", "surname_one_initial", "one_initial_surname",
        "phone_spaces", "phone_brackets", "upper_surname_initials_tail", "title_initials_tn", "title_initials_sg",
        "upper_ip", "upper_ip_initials", "upper_ip_long"])
def test_mask_person_forms(text, expected):
    assert mask(text, MaskContext()) == expected


@pytest.mark.parametrize("name, tax_id, expected", [
    ("ИВАНОВ ИВАН ИВАНОВИЧ", None, "[ЛИЦО-1]"),
    ("Металлобаза Демо", None, "[ЛИЦО-1]"),
    ("Металлобаза Демо", "001234567", "[ЛИЦО-1]"),
    ("ООО «Ромашка-Демо»", None, "ООО «Ромашка-Демо»"),
    ("Металлобаза Демо", "0012345673", "Металлобаза Демо"),
    (None, None, ""),
], ids=["upper_fio_no_inn", "name_no_inn", "short_inn", "org_form_no_inn", "org_inn", "no_name"])
def test_mask_counterparty_closed_without_org_inn(name, tax_id, expected):
    assert mask_counterparty(name, tax_id, MaskContext()) == expected


def test_assert_masked_sees_upper_and_one_initial():
    with pytest.raises(MaskingRefused):
        assert_masked("перевод от ПЕТРОВ П.П.")
    with pytest.raises(MaskingRefused):
        assert_masked("возврат подотчёта Петровой А.")


@pytest.mark.parametrize("text", [
    "ОПЛАТА ПО СЧЕТУ 15 ОТ 03.11.2026 ЗА МЕТАЛЛОКОНСТРУКЦИИ В Т.Ч. НДС 20% 50000-00",
    "ОПЛАТА ПО ДОГОВОРУ N 12 В Т.Ч. НДС 20 % - 120000.00 РУБ.",
    "АРЕНДА ПОМЕЩЕНИЯ ЗА НОЯБРЬ 2026 Г. НДС НЕ ОБЛАГАЕТСЯ",
    "ДОСТАВКА МЕТАЛЛА ПО Г. ТВЕРЬ",
    "ОПЛАТА ЗА МЕТАЛЛ В Т Ч НДС",
    "УПЛАТА НАЛОГА НА ДОХОДЫ ФИЗ. ЛИЦ ЗА ОКТЯБРЬ",
    "ОПЛАТА ЗА УСЛУГИ СВЯЗИ Т.Е. ИНТЕРНЕТ",
    "ОПЛАТА ЗА КИРПИЧ",
], ids=["vat_in_total", "vat_in_total_contract", "year_abbrev", "city_abbrev", "undotted_letters", "ndfl", "that_is",
        "brick"])
def test_mask_keeps_common_caps_purposes(text):
    assert mask(text, MaskContext()) == text
    assert_masked(text)

"""Маскировка персональных данных перед моделью (D3).

Текст операции и имя контрагента проходят `mask`, затем `assert_masked`: при сомнении запрос к модели
не делается. Модуль чистый — без БД, сети и модели.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Слова имени — «Заглавная+строчные» или целиком заглавными (выписки банков пишут ФИО капсом).
# re.IGNORECASE здесь не ставится: строчные слова не должны становиться именами.
# Капс — часть имени только при сильном признаке: ФИО с отчеством или фамилия с двумя инициалами с точками.
# Иначе обычные назначения капсом («НОЯБРЬ 2026 Г.», «ПО Г. ТВЕРЬ», «В Т Ч») стали бы метками.
_SURNAME_TITLE = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
_SURNAME_UPPER = r"[А-ЯЁ]{2,}(?:-[А-ЯЁ]{2,})?"
_SURNAME = rf"(?:{_SURNAME_TITLE}|{_SURNAME_UPPER})"
_NAME_TITLE = r"[А-ЯЁ][а-яё]+"
_NAME = r"(?:[А-ЯЁ][а-яё]+|[А-ЯЁ]{2,})"
# Инициал начинается с границы слова: перед ним не буква — в «ФИЗ. ЛИЦ» буква «З.» не инициал.
_WORD_START = r"(?<![А-ЯЁа-яё])"
# Пары-сокращения — не инициалы только в капс-форме (фамилия капсом, «И.И. ФАМИЛИЯ»): «Т.Ч.», «Т. Е.»,
# «С.Г.», «Г.Г.» и т. п. При фамилии «Заглавная+строчные» «Петрова Т.Н.» — человек: утечка хуже лишней метки.
_NOT_ABBREV = r"(?!(?:Т\.\s?[ЧЕКДПНГ]|С\.\s?Г|Г\.\s?Г)(?![А-ЯЁа-яё]))"
# Инициалы: «А. С.», «А.С.», «А С»; за ними не буква — иначе «АО», «ООО» стали бы инициалами.
# Только при фамилии «Заглавная+строчные»: в капсе «В Т Ч» — не человек.
_INITIALS = rf"{_WORD_START}(?:[А-ЯЁ]\.\s?[А-ЯЁ]\.?|[А-ЯЁ]\s[А-ЯЁ])(?![А-ЯЁа-яё])"
# Два инициала с точками: «И.И.», «И. И.» — единственная форма инициалов при фамилии капсом.
_INITIALS_DOTTED = rf"{_WORD_START}{_NOT_ABBREV}[А-ЯЁ]\.\s?[А-ЯЁ]\.(?![А-ЯЁа-яё])"
# Один инициал с точкой: «А.»; за ним не буква — тот же приём, что в _INITIALS. Только при фамилии
# «Заглавная+строчные»: в капсе «ПЕТРОВЫМ А.» неотличим от «2026 Г.» и «ПО Г. ТВЕРЬ».
_INITIAL = rf"{_WORD_START}[А-ЯЁ]\.(?![А-ЯЁа-яё])"
# Отчество во всех падежах: -ович/-евич/-ич (+а/у/ем/е), -овна/-евна/-ична/-инична (+а/ы/е/у/ой).
# Капсом — только -ОВИЧ/-ЕВИЧ и -ОВН/-ЕВН: капс на -ИЧ совпадает со словами («ОПЛАТА ЗА КИРПИЧ»).
_PATRONYMIC_UPPER = (r"[А-ЯЁ]{2,}(?:ОВИЧ|ЕВИЧ)(?:А|У|ЕМ|Е)?\b"
                     r"|[А-ЯЁ]{2,}(?:ОВН|ЕВН)(?:А|Ы|Е|У|ОЙ)\b")
_PATRONYMIC = (r"[А-ЯЁ][а-яё]+(?:ович|евич|ич)(?:а|у|ем|е)?\b"
               r"|[А-ЯЁ][а-яё]+(?:овн|евн|ичн|иничн)(?:а|ы|е|у|ой)\b"
               rf"|{_PATRONYMIC_UPPER}")
# Приставка ИП: сокращение, полное название или полное название капсом.
_IP = r"(?:ИП|Индивидуальн\w*\s+предпринимател\w*|ИНДИВИДУАЛЬН[А-ЯЁ]*\s+ПРЕДПРИНИМАТЕЛ[А-ЯЁ]*)"

# Образцы лица — один источник для `mask` (RULES) и второго замка (_RESIDUE).
_PERSON_PATTERNS: list[re.Pattern] = [
    # ИП Фамилия [И. О. | Имя Отчество] — хвост как прежде.
    re.compile(rf"{_IP}\s+{_SURNAME_TITLE}(?:\s+(?:{_INITIALS}|{_NAME_TITLE})){{0,2}}"),
    # ИП ФАМИЛИЯ [И.О. | ИМЯ ОТЧЕСТВО]: прочие слова капсом хвостом не становятся («ИП ПЕТРОВ ПО СЧЕТУ»).
    # Граница слова перед приставкой: в «ТИП ОПЛАТЫ» нет ИП.
    re.compile(rf"{_WORD_START}{_IP}\s+{_SURNAME_UPPER}(?![А-ЯЁа-яё])"
               rf"(?:\s+(?:{_INITIALS_DOTTED}|[А-ЯЁ]{{2,}}\s+(?:{_PATRONYMIC_UPPER})))?"),
    re.compile(rf"\b{_SURNAME}\s+{_NAME}\s+(?:{_PATRONYMIC})"),                # Фамилия Имя Отчество
    re.compile(rf"\b{_NAME}\s+(?:{_PATRONYMIC})\s+{_SURNAME}\b"),              # Имя Отчество Фамилия
    re.compile(rf"\b(?:{_SURNAME_TITLE}\s+{_INITIALS}"                          # Фамилия И. О.
               rf"|{_SURNAME_UPPER}\s+{_INITIALS_DOTTED})"),                    # ФАМИЛИЯ И.О.
    re.compile(rf"(?:{_INITIALS}\s?{_SURNAME_TITLE}"                            # И. О. Фамилия
               rf"|{_INITIALS_DOTTED}\s?{_SURNAME_UPPER})\b"),                  # И.О. ФАМИЛИЯ
    # Один инициал — после правил с двумя: «Петров А. С.» маскируется целиком.
    re.compile(rf"\b{_SURNAME_TITLE}\s+{_INITIAL}"),                             # Фамилия И.
    re.compile(rf"{_INITIAL}\s?{_SURNAME_TITLE}\b"),                             # И. Фамилия
]

RULES: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("ТЕЛ", re.compile(r"(?:\+7|(?<!\d)8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)")),
    # Без +7/8: 3-3-2-2, после первой группы (можно в скобках) — пробел или дефис.
    ("ТЕЛ", re.compile(r"(?<![\d.,])(?:\(\d{3}\)\s?|\d{3}[\s-])\d{3}[\s-]\d{2}[\s-]\d{2}(?![\d.,])")),
    ("СНИЛС", re.compile(r"(?<!\d)\d{3}-\d{3}-\d{3}[\s-]\d{2}(?!\d)")),
    ("ДОК", re.compile(r"(?<![\d.])\d{2}\s?\d{2}\s+(?:№\s*)?\d{6}(?![\d.,])")),   # паспорт «00 00 000000»
    ("СЧЁТ", re.compile(r"(?<!\d)\d{20}(?!\d)")),
    ("ИНН", re.compile(r"(?<!\d)(?:\d{12}|\d{10})(?!\d)")),
    *(("ЛИЦО", pattern) for pattern in _PERSON_PATTERNS),
]

# Второй замок: цифры и те же образцы лица, что в RULES, — без второй, расходящейся копии.
# Чего `mask` не счёл именем, того и замок не считает.
_RESIDUE = [
    ("digits", re.compile(r"\d{10,}")),                                        # любые 10+ цифр подряд
    *(("initials", pattern) for pattern in _PERSON_PATTERNS),
]

# Форма организации в начале имени: аббревиатура отдельным словом (за ней пробел, «, ") или полное
# название формы без учёта регистра. «ИП» — не форма организации: это человек.
_ORG_FORM = re.compile(r"(?:ООО|ОАО|ЗАО|ПАО|НАО|АО|АНО|НКО|ГУП|МУП|ФГУП)(?=[\s«\"])"
                       r"|(?i:общество\s+с\s+ограниченной\s+ответственностью|акционерное\s+общество)")

# Виды, чьё значение — текст, а не цифры: нормализуются casefold и одиночными пробелами.
_TEXT_KINDS = {"ЛИЦО", "EMAIL"}


class MaskingRefused(Exception):
    """Маскировка сомневается — запрос к модели не делается. Текст — только вид находки."""


def _normalize(kind: str, value: str) -> str:
    if kind in _TEXT_KINDS:
        return " ".join(value.split()).casefold()
    return re.sub(r"[\s-]", "", value)


@dataclass
class MaskContext:
    """Метки одной операции: одно значение — одна метка, счётчик — по виду."""

    labels: dict[tuple[str, str], str] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def label(self, kind: str, value: str) -> str:
        key = (kind, _normalize(kind, value))
        found = self.labels.get(key)
        if found is None:
            number = self.counters.get(kind, 0) + 1
            self.counters[kind] = number
            found = f"[{kind}-{number}]"
            self.labels[key] = found
        return found


def mask(text: str, context: MaskContext) -> str:
    """Заменить персональные данные метками; правила — по порядку, от длинных к коротким."""
    for kind, pattern in RULES:
        text = pattern.sub(lambda m, kind=kind: context.label(kind, m.group(0)), text)
    return text


def mask_counterparty(name: str | None, tax_id: str | None, context: MaskContext) -> str:
    """Имя контрагента для модели. Открыто только у организации: ИНН из 10 цифр или форма в начале имени.

    ИНН из 12 цифр — физлицо или ИП: имя целиком становится меткой. Без ИНН организации и без формы
    организации имя тоже становится меткой: по одному имени человека от названия не отличить.
    Сам `tax_id` в результат не попадает никогда.
    """
    digits = re.sub(r"[\s-]", "", tax_id or "")
    if re.fullmatch(r"\d{12}", digits):
        # Ключ — имя, чтобы то же лицо в назначении получило ту же метку; без имени — ИНН.
        return context.label("ЛИЦО", name if name and name.strip() else digits)
    if not name or not name.strip():
        return mask(name or "", context)
    if re.fullmatch(r"\d{10}", digits) or _ORG_FORM.match(name.lstrip()):
        return mask(name, context)
    return context.label("ЛИЦО", name)


def assert_masked(text: str) -> None:
    """Fail-closed: остался хоть один признак ПДн — `MaskingRefused` с видом находки."""
    for kind, pattern in _RESIDUE:
        if pattern.search(text):
            raise MaskingRefused(kind)

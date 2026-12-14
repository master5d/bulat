"""Parser and test-file writer for the 1C Client-Bank exchange format."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Mapping

from bulat.domain import MoneyDirection
from bulat.errors import InvalidStatement
from bulat.services.accounts import OperationInput


@dataclass(frozen=True)
class AccountSection:
    number: str
    opening: Decimal | None = None
    credit_total: Decimal | None = None
    debit_total: Decimal | None = None
    closing: Decimal | None = None


@dataclass(frozen=True)
class ClientBankDocument:
    line: int
    kind: str
    fields: dict[str, str]


@dataclass(frozen=True)
class ClientBankFile:
    period_start: date
    period_end: date
    accounts: list[AccountSection]
    documents: list[ClientBankDocument]


def _fail(code: str, line: int) -> None:
    raise InvalidStatement(code=code, detail={"line": line})


def _date(value: str, line: int) -> date:
    try:
        day, month, year = (int(part) for part in value.split("."))
        return date(year, month, day)
    except (ValueError, TypeError):
        _fail("invalid_date", line)
    raise AssertionError


def _amount(value: str, line: int, *, allow_zero: bool = False) -> Decimal:
    raw = value.replace(" ", "").replace(",", ".")
    if raw.count(".") > 1:
        _fail("invalid_amount", line)
    try:
        result = Decimal(raw)
    except (InvalidOperation, ValueError):
        _fail("invalid_amount", line)
    if not result.is_finite():
        _fail("invalid_amount", line)
    if result.as_tuple().exponent < -2:
        _fail("amount_precision", line)
    if result < 0 or (result == 0 and not allow_zero):
        _fail("invalid_amount", line)
    return result


def _decode(data: bytes) -> list[str]:
    try:
        utf8_lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        utf8_lines = []
    if any(line.strip().startswith("Кодировка=") for line in utf8_lines):
        _fail("unknown_encoding", next(i for i, line in enumerate(utf8_lines, 1) if line.strip().startswith("Кодировка=")))
    candidates: list[list[str]] = []
    for encoding in ("cp1251", "cp866"):
        try:
            lines = data.decode(encoding).splitlines()
        except UnicodeDecodeError:
            continue
        if any(line.strip() == "Кодировка=Windows" or line.strip() == "Кодировка=DOS" for line in lines):
            candidates.append(lines)
    if not candidates:
        try:
            text = data.decode("cp1251")
        except UnicodeDecodeError:
            _fail("unknown_encoding", 1)
        lines = text.splitlines()
        if any(line.strip().startswith("Кодировка=") for line in lines):
            _fail("unknown_encoding", next(i for i, line in enumerate(lines, 1) if line.strip().startswith("Кодировка=")))
        _fail("not_client_bank", next((i for i, line in enumerate(lines, 1) if line.strip()), 1))
    return next(lines for lines in candidates if any(line.strip() == "Кодировка=Windows" for line in lines) or any(line.strip() == "Кодировка=DOS" for line in lines))


def parse_client_bank(data: bytes) -> ClientBankFile:
    lines = _decode(data)
    first = next((line.strip() for line in lines if line.strip()), "")
    if first != "1CClientBankExchange":
        _fail("not_client_bank", next((i for i, line in enumerate(lines, 1) if line.strip()), 1))
    encoding_line = next((i for i, line in enumerate(lines, 1) if line.strip().startswith("Кодировка=")), 0)
    if not encoding_line:
        _fail("unknown_encoding", 1)
    encoding = lines[encoding_line - 1].strip().split("=", 1)[1]
    if encoding not in {"Windows", "DOS"}:
        _fail("unknown_encoding", encoding_line)
    header = {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip() for line in lines if "=" in line and not line.startswith("Секция")}
    period_start = _date(header.get("ДатаНачала", ""), next((i for i, x in enumerate(lines, 1) if x.startswith("ДатаНачала=")), 1))
    period_end = _date(header.get("ДатаКонца", ""), next((i for i, x in enumerate(lines, 1) if x.startswith("ДатаКонца=")), 1))
    accounts: list[AccountSection] = []
    documents: list[ClientBankDocument] = []
    current: dict[str, str] | None = None
    current_line = 0
    current_kind = ""
    section_type = ""
    saw_end = False
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if line == "СекцияРасчСчет":
            if current is not None:
                _fail("truncated", current_line)
            current, current_line, section_type = {}, number, "account"
            continue
        if line.startswith("СекцияДокумент="):
            if current is not None:
                _fail("truncated", current_line)
            current, current_line, section_type = {}, number, "document"
            current_kind = line.split("=", 1)[1].strip()
            continue
        if line in {"КонецРасчСчет", "КонецДокумента"}:
            if current is None or (line == "КонецРасчСчет") != (section_type == "account"):
                _fail("truncated", number)
            if section_type == "account":
                accounts.append(AccountSection(
                    current.get("НомерСчета", ""),
                    _amount(current["НачальныйОстаток"], current_line, allow_zero=True) if "НачальныйОстаток" in current else None,
                    _amount(current["ВсегоПоступило"], current_line, allow_zero=True) if "ВсегоПоступило" in current else None,
                    _amount(current["ВсегоСписано"], current_line, allow_zero=True) if "ВсегоСписано" in current else None,
                    _amount(current["КонечныйОстаток"], current_line, allow_zero=True) if "КонечныйОстаток" in current else None,
                ))
            else:
                if "Сумма" not in current:
                    _fail("invalid_amount", current_line)
                _amount(current["Сумма"], current_line)
                for date_key in ("Дата", "ДатаПоступило", "ДатаСписано"):
                    if date_key in current:
                        _date(current[date_key], current_line)
                documents.append(ClientBankDocument(current_line, current_kind, dict(current)))
            current = None
            continue
        if line == "КонецФайла":
            if current is not None:
                _fail("truncated", current_line)
            saw_end = True
            continue
        if current is not None and "=" in raw:
            key, value = raw.split("=", 1)
            current[key.strip()] = value.strip()
    if not saw_end or current is not None:
        _fail("truncated", current_line or len(lines))
    file_accounts = {account.number for account in accounts if account.number}
    for d in documents:
        payer = _party_account(d.fields, "Плательщик")
        receiver = _party_account(d.fields, "Получатель")
        if payer not in file_accounts and receiver not in file_accounts:
            _fail("document_without_account", d.line)
    for account in accounts:
        incoming = sum(
            (_amount(d.fields["Сумма"], d.line) for d in documents
             if _party_account(d.fields, "Получатель") == account.number
             and _party_account(d.fields, "Плательщик") != account.number),
            Decimal(),
        )
        outgoing = sum(
            (_amount(d.fields["Сумма"], d.line) for d in documents
             if _party_account(d.fields, "Плательщик") == account.number
             and _party_account(d.fields, "Получатель") != account.number),
            Decimal(),
        )
        if (account.credit_total is not None and account.credit_total != incoming) or (account.debit_total is not None and account.debit_total != outgoing):
            relevant_line = next((d.line for d in documents if _party_account(d.fields, "Плательщик") == account.number or _party_account(d.fields, "Получатель") == account.number), 1)
            _fail("totals_mismatch", relevant_line)
        if None not in (account.opening, account.credit_total, account.debit_total, account.closing) and account.opening + account.credit_total - account.debit_total != account.closing:
            _fail("totals_mismatch", 1)
    return ClientBankFile(period_start, period_end, accounts, documents)


def _party_account(fields: Mapping[str, str], prefix: str) -> str | None:
    return fields.get(prefix + "Счет") or fields.get(prefix + "РасчСчет") or None


def _party(fields: Mapping[str, str], prefix: str) -> tuple[str | None, str | None, str | None]:
    name = fields.get(prefix + "1") or re.sub(r"^ИНН\s*\d+\s*", "", fields.get(prefix, "")).strip() or None
    tax = fields.get(prefix + "ИНН", "").strip() or None
    if tax == "0":
        tax = None
    account = _party_account(fields, prefix)
    return name, tax, account


def _purpose(fields: Mapping[str, str]) -> str | None:
    if "НазначениеПлатежа" in fields:
        return fields["НазначениеПлатежа"]
    values = [fields[key] for key in sorted(fields) if re.fullmatch(r"НазначениеПлатежа[1-6]", key)]
    return " ".join(values) if values else None


def _vat(purpose: str | None, amount: Decimal) -> Decimal | None:
    if not purpose:
        return None
    if re.search(r"без\s+ндс|ндс\s+не\s+облагается", purpose, re.I):
        return Decimal("0")
    match = re.search(r"в\s+т\.ч\.\s*ндс[^-:\d]*\d+\s*%?\s*[-:]\s*([0-9][0-9\s]*(?:[.,][0-9]+)?)", purpose, re.I)
    if not match:
        match = re.search(r"ндс\s*\([^)]*\)\s*([0-9][0-9\s]*(?:[.,][0-9]+)?)", purpose, re.I)
    if not match:
        return None
    value = Decimal(match.group(1).replace(" ", "").replace(",", "."))
    return value if value <= amount else None


def to_operations(file: ClientBankFile, account_number: str) -> list[OperationInput]:
    operations: list[OperationInput] = []
    file_accounts = {a.number for a in file.accounts if a.number}
    for document in file.documents:
        fields = document.fields
        payer = _party_account(fields, "Плательщик")
        receiver = _party_account(fields, "Получатель")
        if payer not in file_accounts and receiver not in file_accounts:
            _fail("document_without_account", document.line)
        if payer == account_number and receiver == account_number:
            continue
        if payer == account_number:
            direction, party = MoneyDirection.OUT, "Получатель"
            day_value = fields.get("ДатаСписано") or fields.get("Дата")
        elif receiver == account_number:
            direction, party = MoneyDirection.IN, "Плательщик"
            day_value = fields.get("ДатаПоступило") or fields.get("Дата")
        else:
            continue
        day = _date(day_value or "", document.line)
        amount = _amount(fields.get("Сумма", ""), document.line)
        name, tax, counterparty_account = _party(fields, party)
        purpose = _purpose(fields)
        normalized_amount = f"{amount:.2f}"
        material = "|".join((account_number, direction.value, day.isoformat(), fields.get("Номер", ""), normalized_amount, counterparty_account or "", tax or ""))
        external_id = "kb1:" + hashlib.sha256(material.encode()).hexdigest()[:32]
        operations.append(OperationInput(day, direction, amount, external_id=external_id, vat_amount=_vat(purpose, amount), counterparty_name=name, counterparty_tax_id=tax, counterparty_account=counterparty_account, purpose=purpose))
    return operations


def write_client_bank(accounts, documents, *, period_start: date, period_end: date, encoding="Windows") -> bytes:
    lines = ["1CClientBankExchange", "ВерсияФормата=1.03", f"Кодировка={encoding}", f"ДатаНачала={period_start:%d.%m.%Y}", f"ДатаКонца={period_end:%d.%m.%Y}"]
    for account in accounts:
        values = dict(account)
        lines.append("СекцияРасчСчет")
        for key, value in values.items():
            lines.append(f"{key}={value}")
        lines.append("КонецРасчСчет")
    for document in documents:
        values = dict(document)
        kind = values.pop("ВидДокумента", values.pop("kind", "Платежное поручение"))
        lines.append(f"СекцияДокумент={kind}")
        for key, value in values.items():
            lines.append(f"{key}={value}")
        lines.append("КонецДокумента")
    lines.append("КонецФайла")
    codec = "cp1251" if encoding == "Windows" else "cp866"
    return ("\n".join(lines) + "\n").encode(codec)

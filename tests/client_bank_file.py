from datetime import date

from bulat.country.ru.client_bank import write_client_bank


def client_bank(*, accounts=None, documents=None, period_start=date(2026, 2, 1), period_end=date(2026, 2, 28), encoding="Windows"):
    return write_client_bank(accounts or [], documents or [], period_start=period_start, period_end=period_end, encoding=encoding)

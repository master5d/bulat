import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from bulat.crm_import.importer import ImportOptions, import_backup
from bulat.crm_import.mapping import OwnerMap
from bulat.crm_import.schema import parse_backup
from factories import SYS, make_legal_entity, make_user


def sample():
    return json.loads((Path(__file__).parent / "data/crm_backup_sample.json").read_bytes())


def single_order():
    data = sample()
    data["customers"] = data["customers"][:1]
    data["deals"] = [data["deals"][3]]
    return data


def rounded_plans():
    data = sample()
    cases = [
        ("9400", ["6000"], ["6000.02", "3399.98"], "0.02", "0.04"),
        ("150000", ["50000", "100000"], ["49995", "100005"], "5", "10"),
        ("100.01", ["50", "50.01"], ["50.01", "50.00"], "0.01", "0.02"),
        ("10000", ["9999.99", "0.01"], ["9999", "1"], "0.99", "1.98"),
    ]
    data["deals"] = data["deals"][3:7]
    for deal, (total, amounts, *_) in zip(data["deals"], cases, strict=True):
        deal["amount"] = total
        deal["payments"] = [
            dict(id=f"demo-{deal['number']}-{i}", name=f"Тест-Этап-{i}", amount=amount)
            for i, amount in enumerate(amounts)
        ]
    return data, [case[2:] for case in cases]


def setup_import(session):
    entity = make_legal_entity(session)
    first = make_user(session, "demo-first", "staff")
    second = make_user(session, "demo-second", "technologist")
    mapping = OwnerMap({"Никс Маяков": first.login, "Н. Маяков": first.login, "Вега Кленова": second.login},
                       ("Тест-Запасной", " тест-рама "))
    options = ImportOptions(entity.id, Decimal("0.20"), True, import_day=date(2026, 12, 25))
    return mapping, options


def run_import(session, setup, data, **changes):
    mapping, options = setup
    backup = parse_backup(json.dumps(data))
    return import_backup(session, SYS, backup, mapping, replace(options, **changes))

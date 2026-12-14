from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook

from bulat.cli import main
from bulat.cutting import PartLine, Rule, Rules, plan_cutting
from bulat.cutting.report import plan_to_json, render_report
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.imports.parts_table import parse_parts_table


def _write_demo_parts(directory: Path) -> Path:
    assert main(["demo", "kmd-package", "--out", str(directory)]) == 0
    return directory / FILES["parts"]


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buf = BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


def test_cli_prints_report_for_demo_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parts_path = _write_demo_parts(tmp_path)
    capsys.readouterr()

    rc = main(["cutting", "plan", "--parts", str(parts_path), "--demo-rules", "--budget", "5"])
    captured = capsys.readouterr()

    assert rc == 0
    assert "Сводная ведомость" in captured.out
    assert "Варианты" in captured.out
    assert "Плоская оценка 3 %" in captured.out
    assert "Карта реза" in captured.out
    assert "Швеллер 20П" in captured.out
    assert any("×" in line and "остаток" in line for line in captured.out.splitlines())
    assert "Не раскраивается" not in captured.out


def test_cli_json_matches_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parts_path = _write_demo_parts(tmp_path)
    capsys.readouterr()

    rc = main(
        ["cutting", "plan", "--parts", str(parts_path), "--demo-rules", "--budget", "1", "--json"]
    )
    captured = capsys.readouterr()

    assert rc == 0
    payload = json.loads(captured.out)
    assert len(payload["variants"]) == 2
    assert [variant["key"] for variant in payload["variants"]] == ["no_splice", "splice"]
    assert payload["recommended"] in {"no_splice", "splice", None}

    for item in payload["summary"]:
        assert isinstance(item["net_kg"], str)
        Decimal(item["net_kg"])

    for variant in payload["variants"]:
        for key in ("net_kg", "purchased_kg", "waste_kg", "waste_pct", "plate_kg"):
            assert isinstance(variant[key], str)
            Decimal(variant[key])
        assert isinstance(variant["cost"], str)
        Decimal(variant["cost"])

        for group in variant["groups"]:
            for key in ("net_kg", "purchased_kg", "waste_kg", "cost"):
                assert isinstance(group[key], str)
                Decimal(group[key])
            for bar in group["bars"]:
                assert isinstance(bar["stock_mm"], int)
                assert isinstance(bar["remnant_mm"], int)
                for piece in bar["pieces"]:
                    assert {"position", "length_mm", "part"}.issubset(piece)
                    assert isinstance(piece["position"], int)
                    assert isinstance(piece["length_mm"], int)
                    assert isinstance(piece["part"], int)

    for key in ("rolled_kg", "plate_kg", "cost"):
        assert isinstance(payload["flat"][key], str)
        Decimal(payload["flat"][key])


def test_cli_bad_table_lists_row_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_path = tmp_path / "bad_parts.xlsx"
    bad_path.write_bytes(
        _xlsx_bytes(
            [
                ["Позиция", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во", "Масса детали, кг"],
                [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0],
                [2, "Швеллер 20П", "ГОСТ 8240-97", "С255", 0, 2, 92.0],
            ]
        )
    )

    rc = main(["cutting", "plan", "--parts", str(bad_path)])
    captured = capsys.readouterr()

    assert rc == 2
    assert captured.out == ""
    assert "parts_import_error" in captured.err
    assert "bad_length" in captured.err
    assert "3" in captured.err


def test_cli_missing_file_and_bad_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "no_such_file.xlsx"
    rc_missing = main(["cutting", "plan", "--parts", str(missing)])
    cap_missing = capsys.readouterr()

    assert rc_missing == 2
    assert cap_missing.out == ""
    assert "parts_file_missing" in cap_missing.err

    parts_path = _write_demo_parts(tmp_path)
    capsys.readouterr()
    bad_rules = tmp_path / "bad_rules.json"
    bad_rules.write_text(json.dumps({"default": {"kerf_mm": -1}}), encoding="utf-8")

    rc_rules = main(["cutting", "plan", "--parts", str(parts_path), "--rules", str(bad_rules)])
    cap_rules = capsys.readouterr()

    assert rc_rules == 2
    assert cap_rules.out == ""
    assert "rules_invalid" in cap_rules.err


def test_cli_budget_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    parts_path = _write_demo_parts(tmp_path)
    capsys.readouterr()

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "abc")
    rc = main(["cutting", "plan", "--parts", str(parts_path)])
    captured = capsys.readouterr()

    assert rc == 2
    assert captured.out == ""
    assert "cutting_budget_invalid" in captured.err

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "0")
    rc_zero_env = main(["cutting", "plan", "--parts", str(parts_path)])
    cap_zero_env = capsys.readouterr()

    assert rc_zero_env == 2
    assert cap_zero_env.out == ""
    assert "cutting_budget_invalid" in cap_zero_env.err

    rc_zero_flag = main(["cutting", "plan", "--parts", str(parts_path), "--budget", "0"])
    assert rc_zero_flag == 0


def test_cli_works_without_database_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts_path = _write_demo_parts(tmp_path)
    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)

    assert main(["cutting", "plan", "--parts", str(parts_path), "--budget", "0"]) == 0


def test_report_marks_uncuttable_and_method() -> None:
    parts = parse_parts_table(build_package()[FILES["parts"]], FILES["parts"])
    base = demo_rules()
    no_splice_rules = Rules(
        default=replace(base.default, max_splices=0),
        by_key={key: replace(rule, max_splices=0) for key, rule in base.by_key.items()},
        flat_allowance=base.flat_allowance,
        splice_price=base.splice_price,
    )
    plan = plan_cutting(parts, no_splice_rules, budget_seconds=0)

    report = render_report(plan, no_splice_rules)
    assert "Не раскраивается" in report
    uncut_section = report.split("Не раскраивается", 1)[1].split("Карта реза", 1)[0]
    assert "6" in uncut_section
    assert "быстрая раскладка" in report

    payload = plan_to_json(plan, no_splice_rules)
    assert payload["recommended"] is None
    assert payload["recommended_by"] == "none"


def test_plan_json_requires_rules() -> None:
    from bulat.cutting.layout import Bar, Piece, remnant_mm

    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, Decimal("92.00")),
        PartLine(2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 1, Decimal("25.12")),
    ]
    rules = demo_rules()
    plan = plan_cutting(parts, rules, budget_seconds=0)

    with pytest.raises(TypeError):
        plan_to_json(plan)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        render_report(plan)  # type: ignore[call-arg]

    payload = plan_to_json(plan, rules)
    assert set(payload) == {"summary", "variants", "flat", "recommended", "recommended_by"}
    assert payload["flat"]["cost_complete"] is True
    assert len(payload["variants"]) == 2
    for variant in payload["variants"]:
        assert variant["key"] in {"no_splice", "splice"}
        assert {
            "key",
            "cost",
            "cost_complete",
            "uncuttable",
            "bars",
            "purchased_kg",
            "waste_kg",
            "waste_pct",
            "splices",
            "groups",
        }.issubset(variant)
        assert isinstance(variant["bars"], int)
        assert variant["bars"] == sum(len(grp["bars"]) for grp in variant["groups"])
        for grp in variant["groups"]:
            rule = rules.rule_for(grp["group"], grp["steel"])
            for bar_json in grp["bars"]:
                bar = Bar(
                    stock_mm=bar_json["stock_mm"],
                    pieces=tuple(
                        Piece(p["position"], p["length_mm"], p["part"])
                        for p in bar_json["pieces"]
                    ),
                )
                assert bar_json["remnant_mm"] == remnant_mm(bar, rule)
                assert bar_json["remnant_mm"] == 1994

    # Неполные цены: предупреждение в разделе плоской оценки и cost_complete=False в JSON.
    partial_rules = Rules(
        default=replace(rules.default, price_per_tonne=None),
        by_key={("Лист 20", "С355"): Rule(price_per_tonne=Decimal("98000"), kerf_mm=3)},
        flat_allowance=Decimal("0.03"),
    )
    partial_plan = plan_cutting(parts, partial_rules, budget_seconds=0)
    partial_json = plan_to_json(partial_plan, partial_rules)
    assert partial_json["flat"]["cost_complete"] is False

    report = render_report(partial_plan, partial_rules)
    flat_section = report.split("Плоская оценка", 1)[1].split("Карта реза", 1)[0]
    assert "цены заданы не для всех профилей" in flat_section

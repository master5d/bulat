import io
from decimal import Decimal

from openpyxl import load_workbook

from bulat.cli import main
from bulat.demo.kmd_package import (
    ALLOWANCE,
    ASSEMBLIES,
    FILES,
    ORDER,
    STOCK_LENGTH_MM,
    build_package,
    part_rows,
)


def _rows(data: bytes) -> list[tuple]:
    sheet = load_workbook(io.BytesIO(data), data_only=True).active
    return [row for row in sheet.iter_rows(values_only=True) if any(cell is not None for cell in row)]


def _table(data: bytes) -> tuple[tuple, list[tuple], tuple]:
    """Header row, data rows, total row: the table starts after the title block."""
    rows = _rows(data)
    start = next(index for index, row in enumerate(rows) if row[0] in {"Позиция", "Профиль", "Наименование", "Марка"})
    return rows[start], rows[start + 1 : -1], rows[-1]


def test_package_has_four_tables_marked_as_demo():
    package = build_package()

    assert set(package) == set(FILES.values())
    assert ORDER.startswith("ДЕМО-")
    for data in package.values():
        assert any(ORDER in str(cell) for row in _rows(data)[:4] for cell in row if cell)


def test_parts_weight_matches_metal_selection_and_paint_sheet():
    package = build_package()
    _, parts, parts_total = _table(package[FILES["parts"]])
    _, metal, metal_total = _table(package[FILES["metal"]])
    _, paint, paint_total = _table(package[FILES["paint"]])

    parts_weight = sum(Decimal(str(row[7])) for row in parts)
    net = sum(Decimal(str(row[3])) for row in metal)
    gross = sum(Decimal(str(row[4])) for row in metal)
    marks_weight = sum(Decimal(str(row[4])) for row in paint)

    assert Decimal(str(parts_total[7])) == parts_weight
    assert abs(net - parts_weight) <= Decimal("0.05")
    assert abs(marks_weight - parts_weight) <= Decimal("0.05")
    assert abs(gross - net * (1 + ALLOWANCE)) <= Decimal("0.05")
    assert Decimal(str(metal_total[4])) == gross
    assert Decimal(str(paint_total[4])) == marks_weight
    # Профиль × ГОСТ × марка стали в выборке — без повторов.
    assert len({row[:3] for row in metal}) == len(metal)


def test_every_part_names_its_assemblies_and_counts_add_up():
    rows = part_rows()
    marks = {assembly.mark: assembly for assembly in ASSEMBLIES}

    assert [row.position for row in rows] == list(range(1, len(rows) + 1))
    for row in rows:
        assert row.quantity == sum(count for _, count in row.marks)
        assert all(mark in marks for mark, _ in row.marks)
    assert {mark for row in rows for mark, _ in row.marks} == set(marks)


def test_package_carries_the_cutting_cases():
    lengths = {row.length_mm for row in part_rows() if not row.profile.startswith("-")}

    # Две детали в хлыст не входят; две входят впритык; деталь длиннее хлыста — без стыка не сделать.
    assert any(STOCK_LENGTH_MM / 2 < length < STOCK_LENGTH_MM for length in lengths)
    assert any(STOCK_LENGTH_MM / 2 - 50 <= length <= STOCK_LENGTH_MM / 2 for length in lengths)
    assert any(length > STOCK_LENGTH_MM for length in lengths)


def test_fasteners_reserve_rounds_up():
    _, fasteners, _ = _table(build_package()[FILES["fasteners"]])

    assert fasteners
    for row in fasteners:
        assert row[4] >= row[3]
        assert row[4] - row[3] <= max(1, row[3] // 10)


def test_cli_writes_package(tmp_path):
    out = tmp_path / "kmd"

    assert main(["demo", "kmd-package", "--out", str(out)]) == 0
    assert sorted(path.name for path in out.iterdir()) == sorted(FILES.values())
    assert _rows((out / FILES["parts"]).read_bytes()) == _rows(build_package()[FILES["parts"]])

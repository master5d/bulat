"""Синтетический STEP-файл для заявки-черновика демо-цеха."""

from __future__ import annotations

from datetime import date
from importlib.resources import files
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import Inquiry, ShopSettings
from bulat.demo.materials import _require_demo_shop
from bulat.journal import Actor
from bulat.services import inquiries, inquiry_intake

_ACTOR = Actor("system", "demo-step")
STEP_INQUIRY_NUMBER = "ДЕМО-ЗАЯВКА-STEP"
_STEP_INQUIRY_TITLE = "Рама площадки (STEP, демо)"
_STEP_FILE = "demo-step.step"


def seed_step(s: Session) -> dict[str, int]:
    """Кладёт вымышленный STEP в заявку-черновик демо-цеха; повторно ничего не добавляет."""
    with s.begin_nested():
        s.get(ShopSettings, 1, with_for_update=True, populate_existing=True)
        shop, entity, counterparty = _require_demo_shop(s)

        existing = s.scalar(select(Inquiry).where(Inquiry.number == STEP_INQUIRY_NUMBER))
        if existing is not None:
            return {"parts": 0}

        inquiry = inquiries.create_inquiry(
            s,
            _ACTOR,
            number=STEP_INQUIRY_NUMBER,
            title=_STEP_INQUIRY_TITLE,
            inquiry_date=shop.started_on or date(2026, 11, 1),
            client_name=counterparty.name,
            counterparty_id=counterparty.id,
            legal_entity_id=entity.id,
        )
        step_file = files("bulat.demo").joinpath("data", _STEP_FILE)
        with step_file.open("rb") as stream:
            inquiry_intake.upload_project(
                s,
                _ACTOR,
                inquiry.id,
                stream,
                step_file.name,
                max_bytes=inquiry_intake.MAX_STEP_BYTES,
                replace=False,
            )
        state = inquiry_intake.intake_state(s, inquiry.id)
        parts = sum(len(table["rows"]) for table in state["tables"])
        s.flush()
    return {"parts": parts}


def generate_demo_step(out: Path) -> Path:
    """Генерирует вымышленную STEP-сборку из 6 деталей (требует dev-зависимость cadquery)."""
    import cadquery as cq

    out.parent.mkdir(parents=True, exist_ok=True)
    a1_pts = [(0.0, 0.0), (75.0, 0.0), (75.0, 6.0), (6.0, 6.0), (6.0, 75.0), (0.0, 75.0)]
    a1 = cq.Workplane("XY").polyline(a1_pts).close().extrude(1200.0)
    a2_pts = [(0.0, 0.0), (63.0, 0.0), (63.0, 5.0), (5.0, 5.0), (5.0, 63.0), (0.0, 63.0)]
    a2 = cq.Workplane("XY").polyline(a2_pts).close().extrude(900.0)
    u_pts = [(0.0, 0.0), (120.0, 0.0), (120.0, 52.0), (115.0, 52.0), (115.0, 5.0), (5.0, 5.0), (5.0, 52.0), (0.0, 52.0)]
    u1 = cq.Workplane("XY").polyline(u_pts).close().extrude(1500.0)
    p1 = cq.Workplane("XY").box(300.0, 200.0, 10.0)
    p2 = cq.Workplane("XY").box(250.0, 180.0, 12.0)
    p3 = cq.Workplane("XY").box(400.0, 150.0, 8.0)

    asm = cq.Assembly(name="Рама_площадки_демо")
    asm.add(a1, name="Уголок 75x75x6 С255 ГОСТ 8509-93", loc=cq.Location((0.0, 0.0, 0.0)))
    asm.add(a2, name="Уголок 63x63x5 ГОСТ 8509-93", loc=cq.Location((200.0, 0.0, 0.0)))
    asm.add(u1, name="Швеллер 12П С245", loc=cq.Location((400.0, 0.0, 0.0)))
    asm.add(p1, name="Лист 10 С345", loc=cq.Location((0.0, 300.0, 0.0)))
    asm.add(p2, name="Косынка 12", loc=cq.Location((400.0, 300.0, 0.0)))
    asm.add(p3, name="Пластина 8", loc=cq.Location((800.0, 300.0, 0.0)))
    asm.export(str(out))
    return out


__all__ = ["STEP_INQUIRY_NUMBER", "generate_demo_step", "seed_step"]


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "data" / _STEP_FILE
    generate_demo_step(target)
    print(f"wrote={target} bytes={target.stat().st_size}")

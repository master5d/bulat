"""Лента заказа (D10 п. 2): решения и записи журнала, относящиеся к заказу.

Правило отбора живёт только здесь. Журнал отбирается по order_id, invoice_id и line_id в before/after, а не по живым
строкам: так в ленту попадают и строки, удалённые заменой. Журнал пишет эти идентификаторы строкой UUID
(bulat.journal._json), поэтому сравнение идёт строками. Запись об изменении строки несёт в before/after только
изменённые поля, без order_id и invoice_id, поэтому дочерняя запись берётся по паре (entity, entity_id) строки,
которую журнал хоть раз связал с заказом: так в ленту попадают и правки на месте (выставление счёта, завершение участка).
"""

from uuid import UUID

from sqlalchemy import String, and_, case, cast, func, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from bulat.api.serialize import json_value
from bulat.autonomy.registry import ACTIONS
from bulat.db.models import (
    Decision,
    Invoice,
    JournalEntry,
    MoneyAllocation,
    Order,
    OrderMaterialLine,
    OrderMaterialMovement,
    Outbox,
    PaymentStage,
)
from bulat.domain import DecisionStatus
from bulat.errors import NotFound

# Дочерние таблицы заказа, строки которых несут order_id (у order_cutting_plans он же первичный ключ).
_ORDER_CHILDREN = ("order_sections", "order_cost_lines", "payment_stages", "order_costs", "invoices",
                   "money_allocations", "order_parts", "order_cutting_plans", "order_material_lines")
# Таблица, записи которой лента сводит в одну строку на действие.
_COLLAPSED = "order_parts"
# Таблицы, строки которых несут invoice_id.
_INVOICE_CHILDREN = ("money_allocations", "outbox")
# Таблицы, строки которых несут line_id строки материала заказа.
_MATERIAL_LINE_CHILDREN = ("order_material_movements",)


def _title(action: str) -> str:
    return ACTIONS[action].title if action in ACTIONS else action


def _decision_item(row: Decision) -> dict:
    return {"kind": "decision", "at": json_value(row.created_at), "actor": row.proposed_by, "action": row.action,
            "title": _title(row.action), "status": row.status.value, "decision_id": str(row.id), "entity": None,
            "entity_id": None}


def _journal_item(row) -> dict:
    return {"kind": "journal", "at": json_value(row.at), "actor": row.actor, "action": row.action,
            "title": _title(row.action), "status": None, "decision_id": None, "entity": row.entity,
            "entity_id": row.entity_id}


def order_feed(s: Session, order_id: UUID, *, limit: int) -> list[dict]:
    if s.get(Order, order_id) is None:
        raise NotFound()
    order = str(order_id)
    invoice_ids = s.scalars(select(Invoice.id).where(Invoice.order_id == order_id)).all()
    inv = [str(value) for value in invoice_ids]
    stg = [str(value) for value in s.scalars(select(PaymentStage.id).where(PaymentStage.order_id == order_id)).all()]
    ops = [str(value) for value in s.scalars(select(MoneyAllocation.operation_id).distinct().where(
        or_(MoneyAllocation.order_id == order_id, MoneyAllocation.invoice_id.in_(invoice_ids)))).all()]
    outb = [str(value) for value in s.scalars(select(Outbox.id).where(Outbox.invoice_id.in_(invoice_ids))).all()]
    material_line_ids = s.scalars(select(OrderMaterialLine.id).where(OrderMaterialLine.order_id == order_id)).all()
    mat_lines = [str(value) for value in material_line_ids]
    mat_movs = [
        str(value) for value in s.scalars(
            select(OrderMaterialMovement.id).where(OrderMaterialMovement.line_id.in_(material_line_ids))
        ).all()
    ] if material_line_ids else []

    payload = Decision.payload
    decision_rule = or_(
        payload["order_id"].astext == order,
        payload["invoice_id"].astext.in_(inv),
        payload["payment_stage_id"].astext.in_(stg),
        payload["operation_id"].astext.in_(ops),
        # Предложение разноски несёт заказ и счёт в lines[], а пока оно ждёт (или отклонено), операция не разнесена и
        # в ops не попадает. Payload пишется model_dump(mode="json"), UUID в нём — строка: @> сравнивает со строкой.
        payload.contains({"lines": [{"order_id": order}]}),
        *(payload.contains({"lines": [{"invoice_id": value}]}) for value in inv),
    )
    # Строки, когда-либо принадлежавшие заказу: записи журнала той же строки с order_id, invoice_id или line_id заказа.
    owner = aliased(JournalEntry)
    after, before = owner.after, owner.before
    owned = select(owner.entity, owner.entity_id).where(or_(
        and_(owner.entity.in_(_ORDER_CHILDREN),
             or_(after["order_id"].astext == order, before["order_id"].astext == order)),
        and_(owner.entity.in_(_INVOICE_CHILDREN),
             or_(after["invoice_id"].astext.in_(inv), before["invoice_id"].astext.in_(inv))),
        and_(owner.entity.in_(_MATERIAL_LINE_CHILDREN),
             or_(after["line_id"].astext.in_(mat_lines), before["line_id"].astext.in_(mat_lines))),
    ))
    journal_rule = and_(
        # Решение уже в ленте своим элементом.
        JournalEntry.action.not_like("decision.%"),
        or_(
            and_(JournalEntry.entity == "orders", JournalEntry.entity_id == order),
            tuple_(JournalEntry.entity, JournalEntry.entity_id).in_(owned),
            and_(JournalEntry.entity == "outbox", JournalEntry.entity_id.in_(outb)),
            and_(JournalEntry.entity == "order_material_movements", JournalEntry.entity_id.in_(mat_movs)),
        ),
    )

    # Каждая выборка берёт не больше limit строк в своём итоговом порядке: итог из limit элементов глубже не заходит.
    pending = s.scalars(select(Decision).where(decision_rule, Decision.status == DecisionStatus.PENDING)
                        .order_by(Decision.created_at.desc(), Decision.id).limit(limit)).all()
    decided = s.scalars(select(Decision).where(decision_rule, Decision.status != DecisionStatus.PENDING)
                        .order_by(Decision.created_at.desc(), Decision.id).limit(limit)).all()
    # Замена ведомости пишет в журнал запись на каждую деталь; в ленте это одно событие. Записи order_parts одной
    # транзакции (общий at), одного автора и действия сводятся в одну строку — до limit, иначе большая ведомость
    # вытеснила бы из ленты всё остальное. У сведённой строки entity_id пуст. Остальные записи не сводятся.
    group_key = case((JournalEntry.entity == _COLLAPSED, ""), else_=cast(JournalEntry.id, String))
    first_id = func.min(JournalEntry.id)
    journal = s.execute(
        select(first_id.label("id"), JournalEntry.at, JournalEntry.actor, JournalEntry.action, JournalEntry.entity,
               case((func.count() == 1, func.min(JournalEntry.entity_id)), else_=None).label("entity_id"))
        .where(journal_rule)
        .group_by(JournalEntry.at, JournalEntry.actor, JournalEntry.action, JournalEntry.entity, group_key)
        .order_by(JournalEntry.at.desc(), first_id).limit(limit)).all()

    # Остальное — слиянием по at DESC, затем kind, затем id. Сортировка устойчива: сначала (kind, id) по
    # возрастанию, потом at по убыванию — равные at сохраняют порядок kind и id.
    rest = [(row.created_at, "decision", row.id, _decision_item(row)) for row in decided]
    rest += [(row.at, "journal", row.id, _journal_item(row)) for row in journal]
    rest.sort(key=lambda item: (item[1], item[2]))
    rest.sort(key=lambda item: item[0], reverse=True)
    return ([_decision_item(row) for row in pending] + [item[3] for item in rest])[:limit]


__all__ = ["order_feed"]

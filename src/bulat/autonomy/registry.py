from dataclasses import dataclass
from typing import Literal

from bulat.domain import UserRole


Risk = Literal["low", "medium", "high"]

OWNER = frozenset({UserRole.OWNER})
OFFICE = frozenset({UserRole.OWNER, UserRole.STAFF, UserRole.TECHNOLOGIST})
REVIEWERS = frozenset({UserRole.OWNER, UserRole.TECHNOLOGIST})
FLOOR = frozenset({UserRole.OWNER, UserRole.MASTER})
ANY_HUMAN = frozenset(UserRole)


@dataclass(frozen=True)
class ActionSpec:
    name: str
    title: str
    risk: Risk
    never: int | None
    roles: frozenset[UserRole]
    agent: bool
    # Ступень, с которой действие начинает, пока владелец её не задал: 1 — решение ждёт человека, 2 — исполняется сразу.
    default_stage: int = 1


def _spec(name: str, title: str, roles: frozenset[UserRole], *, risk: Risk = "low", never: int | None = None,
          agent: bool = False, default_stage: int = 1) -> ActionSpec:
    return ActionSpec(name=name, title=title, risk=risk, never=never, roles=roles, agent=agent,
                      default_stage=default_stage)


_SPECS = (
    _spec("demo.reset", "Сброс демо-цеха", OWNER, risk="high"),
    _spec("auth.password", "Смена своего пароля", ANY_HUMAN),
    _spec("user.add", "Добавление пользователя", OWNER),
    _spec("user.passwd", "Смена пароля пользователя", OWNER),
    _spec("user.deactivate", "Отключение пользователя", OWNER),
    _spec("user.unlock", "Снятие замка входа пользователя", OWNER),
    # Настройки цеха и справочники — только владелец (D2).
    _spec("shop.update", "Настройки цеха", OWNER),
    _spec("shop.started_on", "Дата начала работы в Булате", OWNER),
    _spec("shop.decision_ttl", "Срок жизни решений", OWNER),
    _spec("shop.material_rules", "Правила материалов цеха", OWNER),
    _spec("tariff.add", "Тариф за тонну", OWNER),
    _spec("operation.create", "Операция", OWNER),
    _spec("operation_rate.add", "Цена часа операции", OWNER),
    _spec("shop.load_factor", "Коэффициент загрузки по умолчанию", OWNER),
    _spec("shop.metal_markup", "Наценка на металл", OWNER),
    _spec("holiday.add", "Праздничный день", OWNER),
    _spec("coefficients.add", "Коэффициенты затрат", OWNER),
    _spec("legal_entity.create", "Юрлицо цеха", OWNER),
    _spec("legal_entity.requisites", "Реквизиты юрлица", OFFICE),
    _spec("legal_entity.tax_id", "ИНН и КПП юрлица", OFFICE),
    _spec("section.create", "Участок", OWNER),
    _spec("section.update", "Правка участка", OWNER),
    _spec("account.create", "Денежный счёт", OWNER),
    _spec("worker.create", "Работник", OWNER, risk="high", never=4),
    _spec("pay_rate.add", "Ставка работника", OWNER, risk="high", never=4, agent=True),
    _spec("piece_rate.add", "Сдельная расценка участка", OWNER, risk="high", never=4, agent=True),
    _spec("action.set_stage", "Ступень действия", OWNER, risk="high", never=7, agent=True),
    # Контрагенты, заказы, деньги — владелец и офис (D2).
    _spec("counterparty.create", "Контрагент", OFFICE),
    _spec("counterparty.requisites", "Реквизиты контрагента", OFFICE),
    _spec("counterparty.tax_id", "ИНН и КПП контрагента", OFFICE),
    _spec("inquiry.create", "Заявка", OFFICE, agent=True),
    # Правки карточки и режима металла используют версию, прочитанную из заявки.
    _spec("inquiry.update", "Правка заявки", OFFICE, agent=True),
    _spec("inquiry.parts.replace", "Ведомость деталей заявки", OFFICE),
    _spec("inquiry.intake.upload", "Загрузка проекта заявки", OFFICE),
    _spec("inquiry.intake.edit", "Сверка разбора проекта", OFFICE),
    _spec("inquiry.intake.accept", "Приём ведомости из проекта", OFFICE),
    _spec("inquiry.intake.cancel", "Отмена разбора проекта", OFFICE),
    _spec("inquiry.intake.file_delete", "Удаление файла проекта", OFFICE),
    # Ответы модели по разбору проекта: маршрута человека нет, агент приносит их из шага диспетчера. Ступень 2:
    # на ступени 1 человек проверял бы одно и то же дважды (решение, затем сверка разбора).
    _spec("inquiry.intake.model_columns", "Разметка колонок разбора моделью", OFFICE, agent=True, default_stage=2),
    _spec("inquiry.intake.model_page", "Строки страницы-скана от модели", OFFICE, agent=True, default_stage=2),
    _spec("inquiry.metal.set", "Режим и ручная сумма металла заявки", OFFICE, agent=True),
    _spec("inquiry.metal.compute", "Расчёт раскроя заявки", OFFICE, agent=True),
    _spec("inquiry.submit", "Отправка заявки на проверку", OFFICE, agent=True),
    _spec("inquiry.confirm", "Подтверждение предрасчёта", REVIEWERS, risk="high"),
    _spec("inquiry.return", "Возврат предрасчёта", REVIEWERS),
    _spec("inquiry.reopen", "Переоткрытие заявки", OFFICE),
    _spec("inquiry.create_order", "Заказ из заявки", OFFICE, risk="high", never=3),
    _spec("inquiry.close", "Исход заявки", OFFICE),
    _spec("offer.create", "Черновик КП", OFFICE, agent=True),
    _spec("offer.update", "Правка черновика КП", OFFICE, agent=True),
    _spec("offer.issue", "Выпуск КП", OFFICE, risk="high", never=3),
    _spec("offer.send", "Отправка КП", OFFICE, risk="high", never=3),
    _spec("offer.accept", "Принятие КП", OFFICE, risk="high", never=3),
    _spec("offer.decline", "Отказ от КП", OFFICE, risk="high", never=3),
    _spec("order.create", "Заказ", OFFICE, risk="high", never=3, agent=True),
    _spec("order.meta", "Срок, ответственный и тип заказа", OFFICE),
    _spec("order_type.add", "Тип заказа", OFFICE),
    _spec("order_type.rename", "Правка типа заказа", OFFICE),
    _spec("order_type.archive", "Архивация типа заказа", OFFICE),
    _spec("order.status", "Статус заказа", OFFICE),
    _spec("order.sections.replace", "План заказа по участкам", OFFICE),
    _spec("order.section.complete", "Завершение участка в заказе", OFFICE),
    _spec("order.cost_lines.replace", "Смета затрат заказа", OFFICE),
    _spec("order.parts.replace", "Ведомость деталей заказа", OFFICE),
    _spec("order.cutting.compute", "Расчёт раскроя заказа", OFFICE),
    _spec("order.cutting.apply", "Применение варианта раскроя", OFFICE, risk="medium", agent=True),
    _spec("order.payment_stages.replace", "Этапы оплаты заказа", OFFICE, risk="high", never=3, agent=True),
    _spec("order.cost.add", "Фактическая затрата заказа", OFFICE),
    # Учёт материала по заказу (план 51): строки материала и журнал движений, только офис.
    _spec("material_line.add", "Строка материала заказа", OFFICE),
    _spec("material_line.update", "Правка строки материала заказа", OFFICE),
    _spec("material_line.remove", "Удаление строки материала заказа", OFFICE),
    _spec("material.issue", "Выдача материала по заказу", OFFICE),
    _spec("material.use", "Расход материала по заказу", OFFICE),
    _spec("material.return", "Возврат материала по заказу", OFFICE),
    _spec("statement.import", "Импорт выписки", OFFICE, risk="medium"),
    _spec("operation.allocate", "Разнесение операции", OFFICE, risk="medium", agent=True),
    _spec("operation.unallocate", "Снятие разнесения операции", OFFICE, risk="medium", agent=True),
    _spec("allocation.run", "Прогон правил разнесения", OFFICE, risk="medium", agent=True),
    _spec("allocation_rule.create", "Правило разнесения", OFFICE, risk="medium", agent=True),
    _spec("allocation_rule.deactivate", "Отключение правила разнесения", OFFICE, risk="medium", agent=True),
    _spec("allocation_rule.move", "Позиция правила разнесения", OFFICE, risk="medium", agent=True),
    _spec("invoice.create", "Черновик счёта клиенту", OFFICE, risk="medium", agent=True),
    _spec("reminder.send", "Напоминание клиенту об оплате", OFFICE, risk="medium", agent=True),
    _spec("invoice.issue", "Выставление счёта", OFFICE, risk="high", agent=True),
    _spec("invoice.cancel", "Отмена счёта", OFFICE, risk="high", agent=True),
    _spec("invoice.export", "Выгрузка счёта в Эльбу", OFFICE, risk="medium", agent=True),
    _spec("invoice.act.create", "Акт в Эльбе", OFFICE, risk="high", never=2, agent=True),
    _spec("invoice.upd.create", "УПД в Эльбе", OFFICE, risk="high", never=2, agent=True),
    # Отметки времени — владелец и мастер (D2).
    _spec("time_entry.submit", "Отметка времени", FLOOR),
    _spec("time_entry.approve", "Утверждение дня", FLOOR),
    _spec("time_entry.reject", "Отказ в отметке", FLOOR),
    _spec("task.create", "Черновик задания", ANY_HUMAN),
    _spec("task.update", "Правка задания", ANY_HUMAN),
    _spec("task.issue", "Выдача заданий", ANY_HUMAN),
    _spec("task.carry", "Перенос задания", ANY_HUMAN),
    _spec("task.cancel", "Снятие задания", ANY_HUMAN),
    _spec("task.unblock", "Снятие препятствия", ANY_HUMAN),
    _spec("task.accept", "Приёмка задания", ANY_HUMAN),
    _spec("task.return", "Возврат задания", ANY_HUMAN),
    _spec("task.start", "Начало задания", FLOOR),
    _spec("task.submit", "Сдача задания", FLOOR),
    _spec("task.block", "Остановка задания", FLOOR),
    _spec("task.plan_day", "План дня от агента", REVIEWERS, risk="low", agent=True, default_stage=1),
    _spec("block_reason.create", "Добавление причины простоя", OWNER),
    _spec("block_reason.update", "Правка причины простоя", OWNER),
    # Решения: роль проверяется ещё и по действию решения (задача 7).
    _spec("decision.approve", "Одобрение решения", ANY_HUMAN),
    _spec("decision.reject", "Отказ в решении", ANY_HUMAN),
    # Учётные данные рабочего и планшеты участка — владелец и мастер своего участка (W2, W3).
    _spec("worker.badge.issue", "Бейдж рабочего", FLOOR, risk="high"),
    _spec("worker.pin.set", "ПИН рабочего", FLOOR, risk="high"),
    _spec("tablet.enroll", "Планшет участка", FLOOR, risk="high"),
    _spec("tablet.revoke", "Отключение планшета", FLOOR),
    # Отзывы с экранов (план 42): пишет любой человек и устройство цеха, статусы ведёт владелец. Агенту закрыто.
    _spec("feedback.create", "Отзыв", ANY_HUMAN),
    _spec("feedback.submit", "Отзыв с устройства", FLOOR),
    _spec("feedback.status", "Статус отзыва", OWNER),
    # Вложения к отзыву (план 44): только автор своего отзыва в статусе new; агенту закрыто.
    _spec("feedback.file_add", "Вложение к отзыву", ANY_HUMAN),
    _spec("feedback.file_submit", "Вложение к отзыву с устройства", FLOOR),
)

ACTIONS: dict[str, ActionSpec] = {spec.name: spec for spec in _SPECS}

# Пишутся в журнал, но как действие не вызываются: вход, решения изнутри и команды CLI (D4).
JOURNAL_ONLY: frozenset[str] = frozenset({
    "auth.login", "auth.logout", "auth.login_failed", "auth.login_locked",
    "decision.propose", "decision.expire", "decision.fail",
    "agent_token.issue", "agent_token.revoke",
    # Токен лаборатории и забор отзывов (план 42): команды CLI и чтение GET /lab/feedback, не действия маршрутов.
    "lab_token.issue", "lab_token.revoke", "feedback.lab_pull",
    "worker.sign_in", "worker.pin_check",
    "elba.sync", "crm.import",
})

# Что агент может читать (D7); пути без префикса /api/v1. Работники, ставки, отметки и экономика по участкам — нет.
AGENT_READABLE: frozenset[str] = frozenset({
    "/accounts", "/statements/{statement_id}/report", "/operations", "/allocation-rules", "/invoices",
    "/order-types", "/money/profit", "/orders", "/orders/{order_id}", "/orders/{order_id}/payment-stages",
    "/orders/{order_id}/cutting-plan", "/orders/{order_id}/cutting-plan/preview",
    "/settings/tariffs", "/settings/operations", "/settings/load-factor",
    "/settings/offer-readiness",
    "/inquiries", "/inquiries/{inquiry_id}",
    "/intake-work", "/inquiries/{inquiry_id}/intake/pages/{page}/image",
    "/inquiries/{inquiry_id}/parts", "/inquiries/{inquiry_id}/metal", "/settings/metal-markup",
    "/actions", "/decisions", "/decisions/{decision_id}",
    "/reports/morning", "/auth/me",
    "/day-plan/input",
})

# Читает и исполняет агент, но MCP-инструментами не становится: текст PDF не должен попасть в подсказку с инструментами.
MCP_HIDDEN: frozenset[str] = frozenset({
    "/order-types",  # Доступен агенту по HTTP.
    "/day-plan/input",  # Вход шага dayplan: читает шаг по HTTP, инструментом MCP не становится.
    "/intake-work", "/inquiries/{inquiry_id}/intake/pages/{page}/image",
    "inquiry.intake.model_columns", "inquiry.intake.model_page",
})

# Из payload скрытого действия наружу (MCP, журнал) идут только эти ключи: mapping и tables несут текст из PDF.
_HIDDEN_PAYLOAD_KEYS = ("inquiry_id", "revision", "table", "page", "outcome")


def safe_payload(action: str, payload: object) -> object:
    """Безопасный вид payload: у скрытого действия — только ключи-указатели, у остальных — как есть."""
    if action not in MCP_HIDDEN or not isinstance(payload, dict):
        return payload
    return {key: payload[key] for key in _HIDDEN_PAYLOAD_KEYS if key in payload}


# Классы «никогда» без действий в части 1: денег наружу, безопасности и правок задним числом Булат не делает.
UNUSED_NEVER_CLASSES = frozenset({1, 5, 6})


__all__ = [
    "ACTIONS", "AGENT_READABLE", "ANY_HUMAN", "ActionSpec", "FLOOR", "JOURNAL_ONLY", "MCP_HIDDEN", "OFFICE", "OWNER",
    "REVIEWERS", "UNUSED_NEVER_CLASSES", "safe_payload",
]

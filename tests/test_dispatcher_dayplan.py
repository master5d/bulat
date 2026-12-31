import io
import json
from datetime import date
from decimal import Decimal as D

from bulat.dispatcher import dayplan
from bulat.dispatcher.priority import priority
from bulat.dispatcher.runner import DispatcherContext
from bulat.llm import ModelAnswerInvalid, ModelUnavailable


class _Api:
    def __init__(self, data, post_status=201, post_body=None):
        self.data, self.calls = data, []
        self.post_status, self.post_body = post_status, post_body or {}

    def request(self, method, path, *, params=None, body=None):
        self.calls.append((method, path, params, body))
        if method == "GET":
            return 200, self.data
        return self.post_status, self.post_body


class _Model:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.messages = answer, error, []

    def complete_json(self, messages):
        self.messages.append(messages)
        if self.error:
            raise self.error
        return self.answer


def _ctx(api, model=None, plan_date=None):
    return DispatcherContext(api=api, model=model, today=date(2026, 12, 8), stderr=io.StringIO(), plan_date=plan_date)


def _section():
    return {"section_id": "s1", "name": "Сварка", "shift_hours": "8.00",
            "workers": [{"worker_id": "w1", "free_hours": "8.00", "free_slots": 4},
                        {"worker_id": "w2", "free_hours": "8.00", "free_slots": 4}],
            "positions": [
                {"order_id": "o3", "order_title": "Без срока", "ready_by": None, "position": 1,
                 "remaining_hours": "3.00", "parts": []},
                {"order_id": "o2", "order_title": "Поздний", "ready_by": "2026-12-20", "position": 2,
                 "remaining_hours": "10.10", "parts": []},
                {"order_id": "o1", "order_title": "Ранний", "ready_by": "2026-12-10", "position": 3,
                 "remaining_hours": "9.00", "parts": []}]}


def _data(sections=None, pending=None):
    return {"date": "2026-12-09", "fingerprint": "abc", "pending_fingerprint": pending,
            "sections": [_section()] if sections is None else sections}


def test_proposal_prioritizes_route_but_assigns_only_section_hours():
    section = _section()
    section["positions"] = [
        {"order_id": "short", "ready_by": "2026-12-10", "position": 1, "remaining_hours": "4",
         "route_remaining_hours": "4", "working_hours": "16"},
        {"order_id": "long", "ready_by": "2026-12-10", "position": 2, "remaining_hours": "1.5",
         "route_remaining_hours": "12", "working_hours": "16"},
    ]
    api = _Api(_data([section]))
    dayplan.run(_ctx(api))
    first, second = api.calls[1][3]["payload"]["items"]
    assert [first["order_id"], second["order_id"]] == ["long", "short"]
    assert first["norm_hours"] == "1.50"
    assert first["rationale"] == "Жёлтая зона. До 2026-12-10 по календарю 16 ч, по маршруту осталось 12 ч (75 %)"
    assert "При равной доле решает позиция" in api.calls[1][3]["reason"]
    assert "Зелёная зона" in second["rationale"] and "25 %" in second["rationale"]


def test_share_precedes_deadline_and_ties_use_position():
    section = _section()
    section["positions"] = [
        {"order_id": "early", "ready_by": "2026-12-09", "position": 3, "remaining_hours": "2", "working_hours": "8"},
        {"order_id": "later", "ready_by": "2026-12-10", "position": 2, "remaining_hours": "4", "working_hours": "16"},
        {"order_id": "urgent", "ready_by": "2026-12-11", "position": 4, "remaining_hours": "3",
         "route_remaining_hours": "12", "working_hours": "24"},
        {"order_id": "open", "ready_by": None, "position": 1, "remaining_hours": "1"},
    ]
    items = dayplan.allocate(section, date(2026, 12, 9))
    # На первом работнике после двух заданий остаётся час, поэтому «early» делится на двоих.
    assert [i["order_id"] for i in items] == ["urgent", "later", "early", "early", "open"]
    assert [(i["worker_id"], i["norm_hours"]) for i in items] == [
        ("w1", 3), ("w1", 4), ("w1", 1), ("w2", 1), ("w2", 1),
    ]
    assert items[2]["rationale"] == items[3]["rationale"]
    assert "Жёлтая зона" in items[0]["rationale"]
    assert "Срок не задан" in items[-1]["rationale"]


def test_overdue_first_and_shortage_keeps_zone_and_reason():
    section = _section()
    section["workers"] = [{"worker_id": "w", "free_hours": "1", "free_slots": 1}]
    section["positions"] = [
        {"order_id": "today", "ready_by": "2026-12-09", "position": 1, "remaining_hours": "8", "working_hours": "8"},
        {"order_id": "late", "ready_by": "2026-12-08", "position": 2, "remaining_hours": "2", "working_hours": "0"},
    ]
    late, today = dayplan.allocate(section, date(2026, 12, 9))
    assert late["order_id"] == "late" and late["norm_hours"] == 1
    assert "Красная зона" in late["rationale"] and "просрочен" in late["rationale"]
    assert "не хватило часов участка: 1 ч" in late["rationale"]
    assert today["worker_id"] is None and "Красная зона" in today["rationale"] and "100 %" in today["rationale"]


def test_zero_no_norm_no_shift_and_no_deadline_are_distinct():
    day = date(2026, 12, 9)
    assert priority(D(0), D(0), day, day).zone == "green"
    assert priority(None, D(8), day, day).zone == "none"
    assert priority(D(1), None, None, day).zone == "none"
    blocked = priority(D(1), D(0), day, day)
    assert blocked.zone == "red" and "нет рабочих часов" in blocked.reason
    section = _section()
    section["positions"] = [{"position": 1, "remaining_hours": None}, {"position": 2, "remaining_hours": "0"}]
    assert dayplan.allocate(section, day) == []


def test_allocate_orders_by_deadline_and_respects_hours_and_slots():
    items = dayplan.allocate(_section())
    real = [i for i in items if i["worker_id"] is not None]
    assert [i["order_id"] for i in real] == ["o1", "o1", "o2", "o2", "o3"][: len(real)]
    assert real[0]["worker_id"] == "w1" and real[0]["norm_hours"] == D("8.00")
    assert real[1]["worker_id"] == "w2" and real[1]["norm_hours"] == D("1.00")
    assert real[2]["norm_hours"] == D("7.00")
    assert sum(i["norm_hours"] for i in real) <= D("16")
    assert all(i["norm_hours"] % D("0.25") == 0 for i in items)
    # o2: 10.10 → 7.00 нашлось, остальное и o3 не влезло
    assert any("не хватило часов" in i["rationale"] for i in items)
    # лимит заданий на работника
    section = _section()
    for w in section["workers"]:
        w["free_slots"] = 1
    assert len([i for i in dayplan.allocate(section) if i["worker_id"] is not None]) == 2


def test_write_text_falls_back_to_template():
    position = {"worker_id": "w1", "norm_hours": D("2.50"), "order_title": "Балка", "parts": [{"profile": "Уголок"}]}
    template = ("Балка: Сварка, норма 2,5 ч", "template")
    for model in (None, _Model(error=ModelUnavailable()), _Model(error=ModelAnswerInvalid("x")),
                  _Model({"text": ""}), _Model({"text": "я" * 301})):
        assert dayplan.write_text(_ctx(_Api({}), model), position, "Сварка") == template
    good = _Model({"text": "Сварить балку"})
    assert dayplan.write_text(_ctx(_Api({}), good), position, "Сварка") == ("Сварить балку", "model")
    assert "w1" not in str(good.messages)
    assert dayplan.write_text(_ctx(_Api({}), None), {"norm_hours": D("1")}, "Сварка")[0] == "Сварка, норма 1 ч"


def test_run_proposes_once():
    api = _Api(_data())
    result = dayplan.run(_ctx(api, plan_date=date(2026, 12, 9)))
    assert result.outcomes == {"proposed": 1} and result.errors == 0
    assert api.calls[0][2] == {"date": "2026-12-09"}
    post = api.calls[1]
    assert post[1] == "/agent/actions/task.plan_day" and post[3]["propose"] is True
    assert post[3]["source_doc"] == "day_plan:2026-12-09:abc"
    assert result.extra["text_template"] == len(post[3]["payload"]["items"])

    api = _Api(_data(pending="abc"))
    assert dayplan.run(_ctx(api)).outcomes == {"already_proposed": 1}
    assert [c[0] for c in api.calls] == ["GET"] and api.calls[0][2] is None

    api = _Api(_data(sections=[]))
    assert dayplan.run(_ctx(api)).outcomes == {"nothing_to_plan": 1}

    api = _Api(_data(), post_status=403, post_body={"error": "action_disabled"})
    assert dayplan.run(_ctx(api)).outcomes == {"disabled": 1}


def test_write_text_trims_parts_and_drops_empty_fields():
    parts = [{"profile": f"П{i}", "length_mm": 1000, "marks": [], "steel": None} for i in range(8)]
    position = {"worker_id": "w1", "norm_hours": D("2"), "order_title": "Балка", "parts": parts}
    model = _Model({"text": "Сварить"})
    dayplan.write_text(_ctx(_Api({}), model), position, "Сварка")
    sent = json.loads(model.messages[0][1]["content"])
    assert sent["parts_total"] == 8 and len(sent["parts"]) == dayplan.PARTS_SHOWN
    assert sent["parts"][0] == {"profile": "П0", "length_mm": 1000}


def test_write_text_skips_model_without_parts():
    model = _Model({"text": "Сварить"})
    position = {"worker_id": "w1", "norm_hours": D("2"), "order_title": "Балка", "parts": []}
    assert dayplan.write_text(_ctx(_Api({}), model), position, "Сварка") == ("Балка: Сварка, норма 2 ч", "template")
    assert model.messages == []


def test_write_text_stops_calling_model_after_unavailable():
    model = _Model(error=ModelUnavailable())
    ctx = _ctx(_Api({}), model)
    position = {"worker_id": "w1", "norm_hours": D("2"), "order_title": "Балка", "parts": [{"profile": "Уголок"}]}
    assert dayplan.write_text(ctx, position, "Сварка")[1] == "template"
    assert dayplan.write_text(ctx, position, "Сварка")[1] == "template"
    assert len(model.messages) == 1 and ctx.model is None


def test_write_text_rejects_nul_byte():
    model = _Model({"text": "а" + chr(0) + "б"})
    position = {"worker_id": "w1", "norm_hours": D("2"), "order_title": "Балка", "parts": [{"profile": "Уголок"}]}
    assert dayplan.write_text(_ctx(_Api({}), model), position, "Сварка")[1] == "template"


def test_allocate_tie_on_deadline_and_position_is_stable_by_order_id():
    section = _section()
    section["positions"] = [
        {"order_id": "oB", "order_title": "Б", "ready_by": None, "position": 1, "remaining_hours": "1.00", "parts": []},
        {"order_id": "oA", "order_title": "А", "ready_by": None, "position": 1, "remaining_hours": "1.00", "parts": []},
    ]
    assert [i["order_id"] for i in dayplan.allocate(section)] == ["oA", "oB"]


def test_run_reason_has_sections_and_shortage():
    section = _section()
    section["workers"] = [{"worker_id": "w1", "free_hours": "2.00", "free_slots": 4}]
    section["positions"] = [{"order_id": "o1", "order_title": "Балка", "ready_by": None, "position": 1,
                             "remaining_hours": "5.00", "parts": []}]
    api = _Api(_data(sections=[section]))
    assert dayplan.run(_ctx(api)).outcomes == {"proposed": 1}
    reason = api.calls[1][3]["reason"]
    assert "Сварка: 1 заданий, 2 ч" in reason and "не хватило часов: Сварка 3 ч" in reason

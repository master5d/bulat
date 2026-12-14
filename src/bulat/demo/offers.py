"""Выпуск, отправка и принятие синтетического КП на демо-базе."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import Inquiry, Offer, Order, ShopSettings
from bulat.demo.inquiries import _KMD
from bulat.demo.materials import _require_demo_shop
from bulat.domain import OfferStatus
from bulat.errors import DemoRefused
from bulat.journal import Actor
from bulat.money import q2
from bulat.services import offers


_ACTOR = Actor("system", "demo-offers")
_ORDER = "ДЕМО-ЗАКАЗ-КП"
_MISSING = "Нужна демо-заявка КМД с черновиком КП: выполните bulat demo inquiries."


def seed_offers(s: Session) -> dict[str, int]:
    """Принимает демо-черновик один раз; весь сценарий откатывается при ошибке."""
    with s.begin_nested():
        # Общая блокировка с demo inquiries сериализует повторные запуски демо.
        s.get(ShopSettings, 1, with_for_update=True, populate_existing=True)
        _require_demo_shop(s)
        inquiry = s.scalar(select(Inquiry).where(Inquiry.number == _KMD))
        if inquiry is None:
            raise DemoRefused({"message": _MISSING})
        offer = s.scalar(select(Offer).where(Offer.inquiry_id == inquiry.id)
                         .order_by(Offer.version.desc()).limit(1).with_for_update()
                         .execution_options(populate_existing=True))
        if offer is None:
            raise DemoRefused({"message": _MISSING})
        if offer.status is OfferStatus.ACCEPTED:
            order = s.get(Order, offer.order_id)
            if order is not None and order.number == _ORDER:
                return {"offers_accepted": 0, "orders": 0}
        if offer.status is not OfferStatus.DRAFT:
            raise DemoRefused({"message": "Демо-КП уже обработано вне сценария demo offers."})

        quote = offer.snapshot["quote"]
        midpoint = q2((Decimal(quote["total_min"]) + Decimal(quote["total_max"])) / Decimal(2))
        offers.update_offer(s, _ACTOR, offer.id, offers.OfferUpdate(
            revision=offer.revision,
            price_net=midpoint,
            valid_until=offers.shop_today(s) + timedelta(days=45),
            lead_time="20 рабочих дней",
            payment_terms=[{"share": "50", "days": 0}, {"share": "50", "days": 14}],
        ))
        offers.issue_offer(s, _ACTOR, offer.id)
        offers.send_offer(s, _ACTOR, offer.id, note="Демо-отправка; данные вымышленные.")
        offers.accept_offer(s, _ACTOR, offer.id, number=_ORDER)
    return {"offers_accepted": 1, "orders": 1}

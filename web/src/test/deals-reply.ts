import { DEAL_STAGES, type DealCard, type DealStage, type DealsReply } from "../deals/types";

const DEFAULT_ORDER_CARD: DealCard = {
  kind: "order",
  id: "00000000-0000-4000-8000-000000006001",
  number: "ДЕМО-50-1",
  title: "Балки перекрытия",
  counterparty_name: "ООО Демо-Строй",
  amount: "450000.00",
  stage: "work",
  ready_by: "2026-12-15",
  responsible_name: "Иван Диспетчер",
  responsible_user_id: "00000000-0000-4000-8000-000000007001",
  order_type_name: "Комплексная обработка",
  order_type_id: "00000000-0000-4000-8000-000000008001",
  paid_share: "0.3750",
};

const DEFAULT_INQUIRY_CARD: DealCard = {
  kind: "inquiry",
  id: "00000000-0000-4000-8000-000000006002",
  number: "ЗАЯВ-50-2",
  title: "Навес входной группы",
  counterparty_name: "ИП Демо-Заказчик",
  amount: "120000.00",
  stage: "approval",
  ready_by: null,
  responsible_name: null,
  responsible_user_id: null,
  order_type_name: null,
  order_type_id: null,
  paid_share: null,
};

export function dealCard(overrides: Partial<DealCard> = {}): DealCard {
  const base = overrides.kind === "inquiry" ? DEFAULT_INQUIRY_CARD : DEFAULT_ORDER_CARD;
  return { ...base, ...overrides };
}

export function dealsReply(deals: DealCard[] = [], stages: readonly DealStage[] = DEAL_STAGES): DealsReply {
  return { stages: [...stages], deals };
}

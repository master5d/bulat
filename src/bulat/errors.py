class BulatError(Exception):
    code = "bulat_error"
    http_status = 422

    def __init__(self, detail: dict | None = None, *, code: str | None = None):
        self.detail = detail
        if code is not None:
            self.code = code
        super().__init__(detail)


class UnknownCountry(BulatError):
    code = "unknown_country"


class InvalidTaxId(BulatError):
    code = "invalid_tax_id"


class InvalidTaxBranchCode(BulatError):
    code = "invalid_tax_branch_code"


class InvalidVatMode(BulatError):
    code = "invalid_vat_mode"


class InvalidVatRate(BulatError):
    code = "invalid_vat_rate"


class InvalidShare(BulatError):
    code = "invalid_share"


class NoEffectiveRate(BulatError):
    code = "no_effective_rate"


class InvalidInterval(BulatError):
    code = "invalid_interval"


class JournalActorMissing(BulatError):
    code = "journal_actor_missing"
    http_status = 500


class NotFound(BulatError):
    code = "not_found"
    http_status = 404


class InvalidResponsible(BulatError):
    code = "invalid_responsible"


class OrderTypeArchived(BulatError):
    code = "order_type_archived"
    http_status = 409


class OrderTypeExists(BulatError):
    code = "order_type_exists"
    http_status = 409


class InvalidSettings(BulatError):
    code = "invalid_timezone"


class StartedOnInFuture(BulatError):
    code = "started_on_in_future"
    http_status = 422


class SharesMustSumToOne(BulatError):
    code = "shares_must_sum_to_one"


class InvalidPlan(BulatError):
    code = "invalid_plan"


class OrderClosed(BulatError):
    code = "order_closed"


class InvalidState(BulatError):
    code = "invalid_state"


class InvalidInvoice(BulatError):
    code = "invalid_invoice"


class StageAlreadyInvoiced(InvalidInvoice):
    code = "stage_already_invoiced"
    http_status = 409


class InvoiceNotOpen(BulatError):
    # Напоминать можно только по выставленному счёту с остатком к оплате (D7).
    code = "invoice_not_open"
    http_status = 409


class InvoiceNotIssued(InvalidState):
    code = "invoice_not_issued"
    http_status = 409


class StageHasInvoice(BulatError):
    code = "stage_has_invoice"
    http_status = 409


class TimeEntryConflict(BulatError):
    code = "time_entry_conflict"
    http_status = 409


class InvalidEntry(BulatError):
    code = "invalid_entry"


class TimeEntryOrderRequired(InvalidEntry):
    code = "time_entry_order_required"


class TaskTransitionInvalid(BulatError):
    code = "task_transition_invalid"
    http_status = 409


class TaskAlreadyStarted(BulatError):
    code = "task_already_started"
    http_status = 409


class TaskConflict(BulatError):
    code = "task_conflict"
    http_status = 409


class TaskEndRequired(BulatError):
    code = "task_end_required"
    http_status = 422


class BlockNoteRequired(BulatError):
    code = "block_note_required"
    http_status = 422


class TaskOwnAcceptance(BulatError):
    code = "task_own_acceptance"
    http_status = 403


class SectionForbidden(BulatError):
    code = "section_forbidden"
    http_status = 403


class SelfApprovalForbidden(BulatError):
    code = "self_approval_forbidden"
    http_status = 403


class OrderNotActive(BulatError):
    code = "order_not_active"
    http_status = 409


class FileTooLarge(BulatError):
    code = "file_too_large"
    http_status = 413


class ProjectFileInvalid(BulatError):
    code = "project_file_invalid"

    def __init__(self, reason: str):
        super().__init__(detail={"reason": reason})


class IntakeOpen(BulatError):
    code = "intake_open"
    http_status = 409


class IntakeStale(BulatError):
    code = "intake_stale"
    http_status = 409

    def __init__(self, revision: int):
        super().__init__(detail={"revision": revision})


class IntakeNotOpen(BulatError):
    code = "intake_not_open"
    http_status = 409


class IntakeAccepted(BulatError):
    code = "intake_accepted"
    http_status = 409


class EstimateImportError(BulatError):
    code = "estimate_import_error"


class PartsImportError(BulatError):
    code = "parts_import_error"

    def __init__(self, errors=None, *, code: str | None = None):
        if isinstance(errors, list):
            self.errors = list(errors)
            detail = {"rows": [{"row": item.row, "code": item.code} for item in errors]}
        else:
            self.errors = []
            detail = errors
        super().__init__(detail, code=code)


class EmptyEstimate(BulatError):
    code = "empty_estimate"


class EmptyParts(BulatError):
    code = "parts_empty"


class MaterialRulesInvalid(BulatError):
    code = "material_rules_invalid"


class InquiryInvalid(BulatError):
    code = "inquiry_invalid"


class DuplicateInquiryNumber(BulatError):
    code = "duplicate_inquiry_number"
    http_status = 409


class InquiryNotDraft(BulatError):
    code = "inquiry_not_draft"
    http_status = 409


class InquiryStale(BulatError):
    code = "inquiry_stale"
    http_status = 409

    def __init__(self, revision: int):
        super().__init__(detail={"revision": revision})


class InquiryIncomplete(BulatError):
    code = "inquiry_incomplete"


class InquiryNotInReview(BulatError):
    code = "inquiry_not_in_review"
    http_status = 409


class InquiryNotConfirmed(BulatError):
    code = "inquiry_not_confirmed"
    http_status = 409


class InquiryFingerprintMismatch(BulatError):
    code = "inquiry_fingerprint_mismatch"
    http_status = 409


class SelfConfirmForbidden(BulatError):
    code = "self_confirm_forbidden"
    http_status = 403


class InquiryHasNoParts(BulatError):
    code = "inquiry_has_no_parts"


class InquiryClosed(BulatError):
    code = "inquiry_closed"
    http_status = 409


class PriceOutsideQuote(BulatError):
    code = "price_outside_quote"


class DuplicateReference(BulatError):
    code = "duplicate_reference"
    http_status = 409


class OrderHasNoParts(BulatError):
    code = "order_has_no_parts"
    http_status = 409


class CuttingPlanStale(BulatError):
    code = "cutting_plan_stale"
    http_status = 409


class CuttingPlanMissing(BulatError):
    code = "cutting_plan_missing"
    http_status = 409


class CuttingVariantUncuttable(BulatError):
    code = "cutting_variant_uncuttable"
    http_status = 409


class CuttingCostIncomplete(BulatError):
    code = "cutting_cost_incomplete"
    http_status = 409


class CuttingCostChanged(BulatError):
    code = "cutting_cost_changed"
    http_status = 409


class DemoRefused(BulatError):
    code = "demo_refused"
    http_status = 409


class InvalidAccount(BulatError):
    code = "invalid_account"


class InvalidStatement(BulatError):
    code = "invalid_statement"


class OperationConflict(BulatError):
    code = "operation_conflict"
    http_status = 409


class InvalidAllocation(BulatError):
    code = "invalid_allocation"


class InvalidRule(BulatError):
    code = "invalid_rule"


class RulePositionTaken(BulatError):
    code = "rule_position_taken"
    http_status = 409


class RuleInactive(BulatError):
    code = "rule_inactive"
    http_status = 409


class InvalidLogin(BulatError):
    code = "invalid_login"


class LoginTaken(BulatError):
    code = "login_taken"
    http_status = 409


class WorkerTaken(BulatError):
    code = "worker_taken"
    http_status = 409


class InvalidPassword(BulatError):
    code = "invalid_password"


class SamePassword(InvalidPassword):
    def __init__(self):
        super().__init__(detail={"reason": "same_password"})


class InvalidCredentials(BulatError):
    code = "invalid_credentials"
    http_status = 401


class HumansOnly(BulatError):
    code = "humans_only"
    http_status = 403


class InvalidAgentName(BulatError):
    code = "invalid_agent_name"


class InvalidUser(BulatError):
    code = "invalid_user"


class LastOwner(BulatError):
    code = "last_owner"
    http_status = 409


class SelfDeactivate(BulatError):
    code = "self_deactivate"
    http_status = 409


class UserNotFound(BulatError):
    code = "user_not_found"
    http_status = 404


class RoleForbidden(BulatError):
    code = "role_forbidden"
    http_status = 403


class UnknownAction(BulatError):
    code = "unknown_action"
    http_status = 404


class ActionNotForAgents(BulatError):
    # Путь агента отвечает 403, смена ступени — 422: статус задаёт вызывающий.
    code = "action_not_for_agents"
    http_status = 403

    def __init__(self, detail: dict | None = None, *, http_status: int | None = None):
        super().__init__(detail)
        if http_status is not None:
            self.http_status = http_status


class NeverAboveStage1(BulatError):
    code = "never_above_stage_1"


class AgentOnly(BulatError):
    code = "agent_only"
    http_status = 403


class ActionDisabled(BulatError):
    code = "action_disabled"
    http_status = 403


class DecisionNotPending(BulatError):
    code = "decision_not_pending"
    http_status = 409


class DecisionExpired(BulatError):
    code = "decision_expired"
    http_status = 409


class BadgeRejected(BulatError):
    # Неизвестный бейдж, перевыпущенный или бейдж архивного работника — один ответ (W3).
    code = "badge_rejected"
    http_status = 403


class PinRejected(BulatError):
    # Неверный ПИН, неизвестный табельный номер и работник без ПИН неотличимы (W2).
    code = "pin_rejected"
    http_status = 403


class PinLocked(BulatError):
    code = "pin_locked"
    http_status = 429


class InvalidPin(BulatError):
    code = "invalid_pin"


class InvalidLabel(BulatError):
    code = "invalid_label"


class EntryInFuture(BulatError):
    code = "entry_in_future"
    http_status = 422


class TimeEntryOverlap(BulatError):
    code = "time_entry_overlap"
    http_status = 409


class RequisitesInvalid(BulatError):
    code = "requisites_invalid"


class OfferNotFound(BulatError):
    code = "offer_not_found"
    http_status = 404


class OfferNotDraft(BulatError):
    code = "offer_not_draft"
    http_status = 409


class OfferDraftExists(BulatError):
    code = "offer_draft_exists"
    http_status = 409


class OfferStale(BulatError):
    code = "offer_stale"
    http_status = 409


class OfferRevisionConflict(BulatError):
    code = "offer_revision_conflict"
    http_status = 409

    def __init__(self, revision: int):
        super().__init__(detail={"revision": revision})


class OfferIncomplete(BulatError):
    code = "offer_incomplete"


class OfferTermsInvalid(BulatError):
    code = "offer_terms_invalid"


class OfferLegalEntityRequired(BulatError):
    code = "offer_legal_entity_required"


class OfferDocumentUnsupported(BulatError):
    code = "offer_document_unsupported"


class OfferNotIssued(BulatError):
    code = "offer_not_issued"
    http_status = 409


class OfferNotSendable(BulatError):
    code = "offer_not_sendable"
    http_status = 409


class OfferNotAcceptable(BulatError):
    code = "offer_not_acceptable"
    http_status = 409


class OfferAlreadyAccepted(BulatError):
    code = "offer_already_accepted"
    http_status = 409


class OfferExpired(BulatError):
    code = "offer_expired"
    http_status = 409


class OfferNotDeclinable(BulatError):
    code = "offer_not_declinable"
    http_status = 409


class OfferDeclineReasonRequired(BulatError):
    code = "offer_decline_reason_required"


class FeedbackConflict(BulatError):
    # Тот же id отзыва у другого автора: чужой отзыв не возвращаем и не переписываем (план 42).
    code = "feedback_conflict"
    http_status = 409


class InvalidLabCursor(BulatError):
    # Курсор забора отзывов лабораторией: "<ISO-время с поясом>|<uuid>" (план 42).
    code = "invalid_cursor"


class FeedbackFilesLimit(BulatError):
    # Больше вложений к одному отзыву, чем разрешено (план 44).
    code = "feedback_files_limit"


class FeedbackFileType(BulatError):
    # Тип вложения определяется по сигнатуре байтов: PNG, JPEG, WebP, PDF; прочее — отказ (план 44).
    code = "feedback_file_type"


class FeedbackNotNew(BulatError):
    # Вложения принимаются, пока отзыв в статусе new (план 44).
    code = "feedback_not_new"
    http_status = 409


class MaterialUseExceedsOnHand(BulatError):
    code = "material_use_exceeds_on_hand"
    http_status = 409


class MaterialReturnExceedsOnHand(BulatError):
    code = "material_return_exceeds_on_hand"
    http_status = 409


class MaterialLineHasMovements(BulatError):
    code = "material_line_has_movements"
    http_status = 409


class MaterialUnitLocked(BulatError):
    code = "material_unit_locked"
    http_status = 409


class MaterialQtyInvalid(BulatError):
    code = "material_qty_invalid"

"""The orders module's operations are built or still pending: the doctor's reads of lab results
and imaging reports (13 Nov), then the compendium and orders (#400). Results come back through
/hooks/lab (core's receiveLabMessage, a platform operation), and referrals."""

from app.modules.patients.tests.contract_routes import progress_problems

MODULE = "orders"

READS = frozenset({"listLabResults", "listImagingReports"})
ORDERS = frozenset({"listOrderableTests", "listOrders", "createOrder", "getOrder",
                    "signAndSendOrder", "cancelOrder", "markOrderEnteredInError"})
REFERRALS = frozenset({"listReferrals", "createReferral", "updateReferralStatus"})
COMPARISON = frozenset({"getResultsComparison"})  # #635 W5
ORDER_SETS = frozenset({"listOrderSets", "getOrderSet"})  # #635 W2
# #635 W2 (order sets and search) and W3 (nurse communication orders), contract #640.
PENDING: frozenset[str] = frozenset({
    "applyOrderSet", "getOrderBatch", "signAndSendOrderBatch",
    "searchOrderables", "createNurseCommunication", "getNurseCommunication",
    "listPatientNurseCommunications", "completeNurseCommunication", "cancelNurseCommunication",
    "markNurseCommunicationEnteredInError"})


def test_orders_operations_are_built_or_pending() -> None:
    assert progress_problems(MODULE, READS | ORDERS | REFERRALS | COMPARISON | ORDER_SETS
                             | PENDING,
                             PENDING) == []

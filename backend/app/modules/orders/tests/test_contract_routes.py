"""The orders module's operations are built or still pending: the doctor's reads of lab results
and imaging reports (13 Nov), then the compendium and orders (#400). Results come back through
/hooks/lab (core's receiveLabMessage, a platform operation), and referrals."""

from app.modules.patients.tests.contract_routes import progress_problems

MODULE = "orders"

READS = frozenset({"listLabResults", "listImagingReports"})
ORDERS = frozenset({"listOrderableTests", "listOrders", "createOrder", "getOrder",
                    "signAndSendOrder", "cancelOrder", "markOrderEnteredInError"})
REFERRALS = frozenset({"listReferrals", "createReferral", "updateReferralStatus"})
PENDING: frozenset[str] = frozenset()


def test_orders_operations_are_built_or_pending() -> None:
    assert progress_problems(MODULE, READS | ORDERS | REFERRALS, PENDING) == []

"""Shipping address on the delivery order detail.

The delivery order has no address of its own. The detail response takes it from
the sales order, falls back to the customer record, and always says which one it
used so the page can flag an address nobody confirmed for this order.
"""

from __future__ import annotations

from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock, patch

from app.models.partner import Customer
from app.models.sales import DeliveryOrder, SalesOrder
from app.repositories.delivery_order import DeliveryOrderRepository
from app.schemas.delivery_order import DeliveryOrderDetail
from app.services import delivery_order as do_service
from tests.conftest import make_mock_session

ORDER_ADDRESS = "8, Jalan Pesanan 1, 47500 Subang Jaya"
CUSTOMER_FIELDS = {
    "address_line1": "12, Jalan Contoh 3",
    "address_line2": "Taman Contoh",
    "city": "Shah Alam",
    "postcode": "40000",
    "state": "Selangor",
}


def _make_do(shipping_address: str | None, **customer_fields: str | None) -> DeliveryOrder:
    # Real ORM objects: a MagicMock would invent any attribute it is asked for.
    now = datetime(2026, 12, 30, 5, 37, 55)
    return DeliveryOrder(
        id=7,
        organization_id=1,
        document_no="DO-2026-00001",
        sales_order_id=5,
        warehouse_id=21,
        delivery_date=date(2026, 12, 30),
        created_at=now,
        updated_at=now,
        lines=[],
        sales_order=SalesOrder(
            id=5,
            document_no="SO-2026-00001",
            shipping_address=shipping_address,
            customer=Customer(id=3, name="Contoh Sdn Bhd", country="MY", **customer_fields),
        ),
    )


async def _get_detail(do: DeliveryOrder) -> DeliveryOrderDetail:
    repo = MagicMock()
    repo.get_detail = AsyncMock(return_value=do)
    with patch("app.services.delivery_order.DeliveryOrderRepository", return_value=repo):
        return await do_service.get_do(make_mock_session(), do.id, org_id=1)


async def test_uses_the_order_address() -> None:
    detail = await _get_detail(_make_do(ORDER_ADDRESS))
    assert detail.shipping_address == ORDER_ADDRESS
    assert detail.shipping_address_source == "ORDER"


async def test_order_address_wins_over_the_customer_record() -> None:
    detail = await _get_detail(_make_do(ORDER_ADDRESS, **CUSTOMER_FIELDS))
    assert detail.shipping_address == ORDER_ADDRESS
    assert detail.shipping_address_source == "ORDER"


async def test_falls_back_to_the_customer_record_without_touching_the_order() -> None:
    do = _make_do(None, **CUSTOMER_FIELDS)
    detail = await _get_detail(do)
    assert detail.shipping_address == (
        "12, Jalan Contoh 3, Taman Contoh, 40000 Shah Alam, Selangor"
    )
    assert detail.shipping_address_source == "CUSTOMER"
    assert do.sales_order.shipping_address is None


async def test_blank_order_address_falls_back_and_empty_parts_are_skipped() -> None:
    detail = await _get_detail(
        _make_do(
            "  \n ",
            address_line1="12, Jalan Contoh 3",
            address_line2=" ",
            city="Kuala Lumpur",
            postcode=None,
            state="Kuala Lumpur",
        )
    )
    # Federal territories are both city and state; naming them once is enough.
    assert detail.shipping_address == "12, Jalan Contoh 3, Kuala Lumpur"
    assert detail.shipping_address_source == "CUSTOMER"


async def test_no_address_anywhere() -> None:
    detail = await _get_detail(_make_do(None, address_line1="", city=" "))
    assert detail.shipping_address is None
    assert detail.shipping_address_source == "NONE"


async def test_repository_eager_loads_the_customer() -> None:
    """A lazy load in an async session is a MissingGreenlet crash, not an N+1."""
    session = make_mock_session()
    session.execute.return_value = MagicMock()
    await DeliveryOrderRepository(session).get_detail(1, 7)

    stmt = session.execute.await_args.args[0]
    loaded = [str(option.path) for option in stmt._with_options]
    assert any("SalesOrder.customer" in path for path in loaded), loaded

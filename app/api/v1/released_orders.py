from fastapi import APIRouter

from app.api.deps import CurrentSessionDep, ReleasedOrderServiceDep
from app.api.params import OrderNo
from app.schemas.common import ApiResponse, ErrorResponse
from app.schemas.released_order import (
    ReleasedOrder,
    ReleasedOrderCountData,
    ReleasedOrderListData,
)

router = APIRouter(prefix="/released-orders", tags=["Released Orders"])

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Authentication required"},
    502: {"model": ErrorResponse, "description": "Upstream service error"},
    503: {"model": ErrorResponse, "description": "Upstream service unavailable"},
    504: {"model": ErrorResponse, "description": "Upstream service timeout"},
}


@router.get(
    "/count",
    response_model=ApiResponse[ReleasedOrderCountData],
    summary="Get released order count",
    responses=_AUTH_RESPONSES,
)
async def count(
    session: CurrentSessionDep,
    released: ReleasedOrderServiceDep,
) -> ApiResponse[ReleasedOrderCountData]:
    value = await released.get_count(session.credentials)
    return ApiResponse(
        message="Released order count retrieved",
        data=ReleasedOrderCountData(count=value),
    )


@router.get(
    "",
    response_model=ApiResponse[ReleasedOrderListData],
    summary="Get released Purchase Orders waiting for invoice",
    responses=_AUTH_RESPONSES,
)
async def list_orders(
    session: CurrentSessionDep,
    released: ReleasedOrderServiceDep,
) -> ApiResponse[ReleasedOrderListData]:
    orders = await released.get_orders(session.credentials)
    message = (
        "No released Purchase Orders"
        if not orders
        else "Released Purchase Orders retrieved successfully"
    )
    return ApiResponse(
        message=message,
        data=ReleasedOrderListData(total=len(orders), orders=orders),
    )


@router.get(
    "/{order_no}",
    response_model=ApiResponse[ReleasedOrder],
    summary="Get one released Purchase Order with its item lines",
    responses={
        **_AUTH_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "Order not found or not authorized",
        },
    },
)
async def get_order(
    order_no: OrderNo,
    session: CurrentSessionDep,
    released: ReleasedOrderServiceDep,
) -> ApiResponse[ReleasedOrder]:
    order = await released.get_order(session.credentials, order_no)
    return ApiResponse(
        message="Released Purchase Order retrieved successfully",
        data=order,
    )

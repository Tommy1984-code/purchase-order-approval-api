from typing import Annotated

from fastapi import APIRouter, Path

from app.api.deps import ApprovalServiceDep, CurrentSessionDep
from app.schemas.common import ApiResponse, ErrorResponse
from app.schemas.purchase_order import (
    ApprovalData,
    ApprovalHistory,
    ItemPurchaseHistory,
    OrderCountData,
    OrderListData,
    PurchaseOrder,
)

router = APIRouter(prefix="/approvals", tags=["Approvals"])

OrderNo = Annotated[
    str,
    Path(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9._-]+$",
        description="Purchase Order number",
    ),
]

LineIndex = Annotated[
    int,
    Path(
        ge=1,
        le=100000,
        description="1-based index of an item line in the Purchase Order",
    ),
]

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Authentication required"},
    502: {"model": ErrorResponse, "description": "Upstream service error"},
    503: {"model": ErrorResponse, "description": "Upstream service unavailable"},
    504: {"model": ErrorResponse, "description": "Upstream service timeout"},
}


@router.get(
    "/count",
    response_model=ApiResponse[OrderCountData],
    summary="Get pending approval count",
    responses=_AUTH_RESPONSES,
)
async def count(
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[OrderCountData]:
    value = await approvals.get_count(session.credentials)
    return ApiResponse(
        message="Pending approval count retrieved",
        data=OrderCountData(count=value),
    )


@router.get(
    "",
    response_model=ApiResponse[OrderListData],
    summary="Get all pending Purchase Orders",
    responses=_AUTH_RESPONSES,
)
async def list_orders(
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[OrderListData]:
    orders = await approvals.get_pending_orders(session.credentials)
    message = (
        "No pending Purchase Orders"
        if not orders
        else "Purchase Orders retrieved successfully"
    )
    return ApiResponse(
        message=message,
        data=OrderListData(total=len(orders), orders=orders),
    )


@router.get(
    "/{order_no}",
    response_model=ApiResponse[PurchaseOrder],
    summary="Get one pending Purchase Order",
    responses={
        **_AUTH_RESPONSES,
        404: {"model": ErrorResponse, "description": "Order not found or not pending"},
    },
)
async def get_order(
    order_no: OrderNo,
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[PurchaseOrder]:
    order = await approvals.get_order(session.credentials, order_no)
    return ApiResponse(
        message="Purchase Order retrieved successfully",
        data=order,
    )


@router.get(
    "/{order_no}/history",
    response_model=ApiResponse[ApprovalHistory],
    summary="Get the approval workflow of a pending Purchase Order",
    responses={
        **_AUTH_RESPONSES,
        404: {"model": ErrorResponse, "description": "Order not found or not pending"},
    },
)
async def get_history(
    order_no: OrderNo,
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[ApprovalHistory]:
    history = await approvals.get_history(session.credentials, order_no)
    return ApiResponse(
        message="Approval history retrieved",
        data=history,
    )


@router.get(
    "/{order_no}/lines/{line_index}/last-purchase",
    response_model=ApiResponse[ItemPurchaseHistory],
    summary="Get the last purchase history of an item line",
    responses={
        **_AUTH_RESPONSES,
        403: {"model": ErrorResponse, "description": "Not authorized"},
        404: {
            "model": ErrorResponse,
            "description": "Order or line not found, or order not pending",
        },
    },
)
async def get_last_purchase_history(
    order_no: OrderNo,
    line_index: LineIndex,
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[ItemPurchaseHistory]:
    history = await approvals.get_last_purchase_history(
        session.credentials, order_no, line_index
    )
    message = (
        "No previous purchase history"
        if history.previous_purchase is None
        else "Last purchase history retrieved"
    )
    return ApiResponse(message=message, data=history)


@router.post(
    "/{order_no}/approve",
    response_model=ApiResponse[ApprovalData],
    summary="Approve an entire Purchase Order",
    responses={
        **_AUTH_RESPONSES,
        403: {"model": ErrorResponse, "description": "Not authorized"},
        404: {"model": ErrorResponse, "description": "Order not found or not pending"},
        409: {"model": ErrorResponse, "description": "Approval rejected by the service"},
    },
)
async def approve_order(
    order_no: OrderNo,
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[ApprovalData]:
    data = await approvals.approve(session.credentials, order_no)
    return ApiResponse(message=data.result.message, data=data)


@router.post(
    "/{order_no}/reject",
    response_model=ApiResponse[ApprovalData],
    summary="Reject an entire Purchase Order",
    responses={
        **_AUTH_RESPONSES,
        403: {"model": ErrorResponse, "description": "Not authorized"},
        404: {"model": ErrorResponse, "description": "Order not found or not pending"},
        409: {"model": ErrorResponse, "description": "Rejection rejected by the service"},
    },
)
async def reject_order(
    order_no: OrderNo,
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[ApprovalData]:
    data = await approvals.reject(session.credentials, order_no)
    return ApiResponse(message=data.result.message, data=data)

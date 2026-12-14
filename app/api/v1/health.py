from fastapi import APIRouter

from app.api.deps import ApprovalServiceDep, CurrentSessionDep, SettingsDep
from app.schemas.common import ApiResponse, ConnectionHealthData, HealthData

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "",
    response_model=ApiResponse[HealthData],
    summary="Liveness check",
)
async def health(settings: SettingsDep) -> ApiResponse[HealthData]:
    return ApiResponse(
        message="Service is running",
        data=HealthData(status="ok", version=settings.app_version),
    )


@router.get(
    "/connection",
    response_model=ApiResponse[ConnectionHealthData],
    summary="Check the caller's connection",
)
async def connection_health(
    session: CurrentSessionDep,
    approvals: ApprovalServiceDep,
) -> ApiResponse[ConnectionHealthData]:
    count = await approvals.get_count(session.credentials)
    return ApiResponse(
        message="Connection OK",
        data=ConnectionHealthData(
            connected=True,
            pending_count=count,
            identity=session.credentials.nav_identity,
            company=session.company.title,
        ),
    )

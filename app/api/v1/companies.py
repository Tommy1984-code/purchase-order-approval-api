from fastapi import APIRouter

from app.api.deps import CompaniesDep
from app.schemas.common import ApiResponse
from app.schemas.company import CompanyInfo, CompanyListData

router = APIRouter(prefix="/companies", tags=["Companies"])


@router.get(
    "",
    response_model=ApiResponse[CompanyListData],
    summary="List the companies served by this API",
)
async def list_companies(companies: CompaniesDep) -> ApiResponse[CompanyListData]:
    items = [
        CompanyInfo(id=company.id, title=company.title)
        for company in companies.companies
    ]
    return ApiResponse(
        message="Companies retrieved successfully",
        data=CompanyListData(total=len(items), companies=items),
    )

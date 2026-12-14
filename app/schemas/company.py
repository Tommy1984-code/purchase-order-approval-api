from pydantic import BaseModel


class CompanyInfo(BaseModel):
    id: str
    title: str


class CompanyListData(BaseModel):
    total: int
    companies: list[CompanyInfo]

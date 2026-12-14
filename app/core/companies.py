"""Company registry.

Each company points at its own NAV web service. The default company is built
from the existing ``NAV_*`` settings so a single-company deployment keeps
working unchanged; additional companies are configured with
``EXTRA_COMPANIES``.
"""

from dataclasses import dataclass

from app.core.config import Settings
from app.core.exceptions import UnknownCompanyError

DEFAULT_COMPANY_ID = "asku"


@dataclass(frozen=True, slots=True)
class Company:
    id: str
    title: str
    soap_url: str
    soap_namespace: str
    default_domain: str | None = None

    @property
    def header_value(self) -> str:
        return self.title


class CompanyRegistry:
    def __init__(self, companies: list[Company], default_id: str) -> None:
        if not companies:
            raise ValueError("At least one company must be configured")

        self._companies = {company.id: company for company in companies}
        if default_id not in self._companies:
            raise ValueError(f"Default company {default_id!r} is not configured")
        self._default_id = default_id
        self._titles = [company.title for company in companies]
        self._by_title = {
            company.title.casefold(): company for company in companies
        }

    @classmethod
    def from_settings(cls, settings: Settings) -> "CompanyRegistry":
        companies = [
            Company(
                id=DEFAULT_COMPANY_ID,
                title=settings.default_company_title,
                soap_url=settings.nav_service_url,
                soap_namespace=settings.nav_soap_namespace,
                default_domain=settings.auth_default_domain,
            )
        ]
        companies.extend(
            Company(
                id=extra.id,
                title=extra.title,
                soap_url=extra.nav_url,
                soap_namespace=extra.namespace,
                default_domain=extra.default_domain or settings.auth_default_domain,
            )
            for extra in settings.extra_companies
        )
        return cls(companies, DEFAULT_COMPANY_ID)

    @property
    def default(self) -> Company:
        return self._companies[self._default_id]

    @property
    def companies(self) -> list[Company]:
        return list(self._companies.values())

    def get(self, company_id: str) -> Company:
        company = self._companies.get(company_id.strip().lower())
        if company is None:
            raise UnknownCompanyError()
        return company

    def find(self, value: str) -> Company | None:
        """Resolve a company by header value: title first, then id."""
        cleaned = " ".join(value.split())
        if not cleaned:
            return None
        company = self._by_title.get(cleaned.casefold())
        if company is not None:
            return company
        return self._companies.get(cleaned.casefold())

    def resolve(self, value: str | None) -> Company:
        """Resolve an optional header value; missing means the default company."""
        if value is None or not value.strip():
            return self.default
        company = self.find(value)
        if company is None:
            raise UnknownCompanyError(
                details={"company": value.strip(), "available": self._titles}
            )
        return company

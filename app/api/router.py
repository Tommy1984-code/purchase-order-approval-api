from fastapi import APIRouter

from app.api.v1 import approvals, auth, companies, health, released_orders

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(companies.router)
api_router.include_router(auth.router)
api_router.include_router(approvals.router)
api_router.include_router(released_orders.router)

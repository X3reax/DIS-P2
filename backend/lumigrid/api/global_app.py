"""Global Entry Layer FastAPI service: Auth, RBAC, Audit Logging, Routing, and Frontend SPA."""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from lumigrid.auth import (
    TokenPayload,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    require_participant,
    verify_password,
)
from lumigrid.config import get_settings
from lumigrid.database import get_global_db
from lumigrid.models import (
    ActionPerformed,
    Administrator,
    AdministratorAction,
    User,
    UserRole,
)
from lumigrid.schemas import (
    AdminActionCreateRequest,
    AdminActionSchema,
    AdminActionUpdateRequest,
    AdminLevelUpdateRequest,
    AdminOverviewSchema,
    AdminUserCreateRequest,
    AdminUserViewSchema,
    AuditLogSchema,
    DeviceCreateRequest,
    DeviceUpdateRequest,
    LoginRequest,
    PermissionUpdateRequest,
    RegisterRequest,
    RegionMetricsSchema,
    TokenResponse,
    UpdateProfileRequest,
    UserProfileSchema,
)

logger = logging.getLogger("global_api")

VALID_REGIONS = {"SOUTH_WEST_FINLAND", "NORTH_FINLAND", "SOUTH_EAST_FINLAND"}

app = FastAPI(
    title="LumiGrid Global Entry API",
    description="Single entry point for authentication, RBAC, audit logging, regional routing, and LumiGrid Web UI.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class BackendRouter:
    """Async HTTP client routing requests to Regional APIs and the Analysis Layer API."""

    def __init__(
        self,
        region_urls: Optional[Dict[str, str]] = None,
        analysis_url: Optional[str] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        region_transports: Optional[Dict[str, httpx.AsyncBaseTransport]] = None,
        analysis_transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        settings = get_settings()
        self.region_urls = region_urls if region_urls is not None else settings.parsed_region_api_urls
        self.analysis_url = (analysis_url if analysis_url is not None else settings.analysis_api_url)
        if self.analysis_url:
            self.analysis_url = self.analysis_url.rstrip("/")
        self.transport = transport
        self.region_transports = region_transports or {}
        self.analysis_transport = analysis_transport

    def _client_for_region(self, region_id: str) -> tuple[str, httpx.AsyncClient]:
        base_url = self.region_urls.get(region_id)
        if not base_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Region '{region_id}' is not configured or unavailable",
            )
        tr = self.region_transports.get(region_id, self.transport)
        kwargs: Dict[str, Any] = {"base_url": base_url, "timeout": 5.0}
        if tr is not None:
            kwargs["transport"] = tr
        return base_url, httpx.AsyncClient(**kwargs)

    def _client_for_analysis(self) -> Optional[httpx.AsyncClient]:
        if not self.analysis_url:
            return None
        tr = self.analysis_transport or self.transport
        kwargs: Dict[str, Any] = {"base_url": self.analysis_url, "timeout": 10.0}
        if tr is not None:
            kwargs["transport"] = tr
        return httpx.AsyncClient(**kwargs)

    async def request_region(
        self,
        region_id: str,
        method: str,
        path: str,
        json_body: Any = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Any:
        _, client = self._client_for_region(region_id)
        try:
            async with client:
                resp = await client.request(method, path, json=json_body, params=params)
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Region '{region_id}' unreachable: {exc}",
            )
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise HTTPException(status_code=resp.status_code, detail=detail)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    async def request_analysis(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Any:
        client = self._client_for_analysis()
        if client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Analysis Layer API is not configured",
            )
        try:
            async with client:
                resp = await client.request(method, path, params=params)
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Analysis Layer unreachable: {exc}",
            )
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise HTTPException(status_code=resp.status_code, detail=detail)
        return resp.json()


_default_router = BackendRouter()


def get_backend_router() -> BackendRouter:
    return _default_router


def _user_profile(user: User) -> UserProfileSchema:
    return UserProfileSchema(
        id=user.id,
        legal_full_name=user.legal_full_name,
        email=user.email,
        role=user.role,
        region_id=user.region_id,
        admin_level=user.administrator.admin_level if user.administrator else None,
        version=user.version,
        created_at=user.created_at,
    )


def _check_admin_action_permission(
    db: Session,
    actor: TokenPayload,
    action_name: str,
) -> AdministratorAction:
    """Verify the Administrator has sufficient level for the requested action."""
    action_def = db.scalar(
        select(AdministratorAction).where(AdministratorAction.action == action_name)
    )
    if not action_def:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Administrator action '{action_name}' is not configured in catalog",
        )
    if actor.admin_level is None or actor.admin_level < action_def.minimum_required_level:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Action '{action_name}' requires admin level {action_def.minimum_required_level} "
                f"(your level: {actor.admin_level})"
            ),
        )
    return action_def


def _record_audit_log(
    db: Session,
    admin_id: uuid.UUID,
    action_def: AdministratorAction,
    reason: str,
    target_user_id: Optional[uuid.UUID] = None,
    target_region_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Write an immutable ActionPerformed record to the Global database."""
    entry = ActionPerformed(
        admin_id=admin_id,
        action_id=action_def.id,
        ts=datetime.now(timezone.utc),
        target_user_id=target_user_id,
        target_region_id=target_region_id,
        reason=reason,
        details=json.dumps(details) if details is not None else None,
    )
    db.add(entry)
    db.commit()


# ============================================================================
# Health & Auth / Self-Service
# ============================================================================


@app.get("/api/health")
def global_health(db: Session = Depends(get_global_db)):
    """Check Global Entry Layer connectivity."""
    try:
        db.execute(select(1)).scalar()
        return {
            "status": "healthy",
            "service": "global-api",
            "regions_configured": list(get_settings().parsed_region_api_urls.keys()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Global DB error: {exc}")


@app.post("/api/v1/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_global_db)):
    """Authenticate user by email & password and return signed JWT."""
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    admin_level = user.administrator.admin_level if user.administrator else None
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        legal_full_name=user.legal_full_name,
        role=user.role,
        region_id=user.region_id,
        admin_level=admin_level,
    )
    settings = get_settings()
    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        user=_user_profile(user),
    )


@app.post("/api/v1/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Register a new Market Participant across Global DB and their Regional DB."""
    if payload.region_id not in VALID_REGIONS:
        raise HTTPException(status_code=400, detail=f"Invalid region_id. Must be one of {sorted(VALID_REGIONS)}")

    email_norm = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email_norm)):
        raise HTTPException(status_code=409, detail="Email is already registered")

    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        legal_full_name=payload.legal_full_name.strip(),
        email=email_norm,
        password_hash=hash_password(payload.password),
        role=UserRole.MARKET_PARTICIPANT,
        region_id=payload.region_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Coordinate creation in Regional DB; roll back Global user if regional fails
    try:
        await router.request_region(
            payload.region_id,
            "POST",
            "/v1/participants",
            json_body={
                "id": str(user_id),
                "name": user.legal_full_name,
                "email": user.email,
                "region_id": payload.region_id,
                "initial_balance_eur": "0.000000",
            },
        )
    except HTTPException:
        db.delete(user)
        db.commit()
        raise

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        legal_full_name=user.legal_full_name,
        role=user.role,
        region_id=user.region_id,
    )
    return TokenResponse(
        access_token=token,
        expires_in=get_settings().jwt_expire_minutes * 60,
        user=_user_profile(user),
    )


@app.get("/api/v1/auth/me", response_model=UserProfileSchema)
def get_me(
    current: TokenPayload = Depends(get_current_user),
    db: Session = Depends(get_global_db),
):
    """Return the authenticated user's profile."""
    user = db.get(User, current.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return _user_profile(user)


@app.patch("/api/v1/auth/me", response_model=UserProfileSchema)
async def update_me(
    payload: UpdateProfileRequest,
    current: TokenPayload = Depends(get_current_user),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Update own profile (name, email, password) with optimistic concurrency control."""
    user = db.get(User, current.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.version != payload.version:
        raise HTTPException(
            status_code=409,
            detail=f"Version conflict: expected {user.version}, got {payload.version}. Please reload.",
        )

    if payload.email is not None:
        email_norm = payload.email.strip().lower()
        existing = db.scalar(select(User).where(User.email == email_norm, User.id != user.id))
        if existing:
            raise HTTPException(status_code=409, detail="Email is already in use")
        user.email = email_norm

    if payload.legal_full_name is not None:
        user.legal_full_name = payload.legal_full_name.strip()

    if payload.password is not None:
        user.password_hash = hash_password(payload.password)

    user.version += 1
    db.commit()
    db.refresh(user)

    if user.role == UserRole.MARKET_PARTICIPANT and user.region_id:
        try:
            await router.request_region(
                user.region_id,
                "PATCH",
                f"/v1/participants/{user.id}",
                json_body={
                    "name": user.legal_full_name,
                    "email": user.email,
                },
            )
        except HTTPException as exc:
            logger.warning("Failed to sync profile update to region %s: %s", user.region_id, exc.detail)

    return _user_profile(user)


@app.delete("/api/v1/auth/me")
async def delete_me(
    current: TokenPayload = Depends(get_current_user),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """GDPR self-deletion: removes/anonymizes regional data then removes Global account."""
    user = db.get(User, current.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.role == UserRole.MARKET_PARTICIPANT and user.region_id:
        await router.request_region(
            user.region_id,
            "DELETE",
            f"/v1/participants/{user.id}",
        )

    db.delete(user)
    db.commit()
    return {"status": "deleted", "user_id": str(current.user_id)}


# ============================================================================
# Market Participant Routes (Identity & Region strictly derived from JWT)
# ============================================================================


@app.get("/api/v1/participant/dashboard")
async def participant_dashboard(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/dashboard",
    )


@app.get("/api/v1/participant/summary")
async def participant_summary(
    period: str = Query("7d", pattern="^(24h|7d|30d|all)$"),
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    """Serve participant historical summary from read-only Analysis Layer (with Regional fallback)."""
    if router.analysis_url:
        try:
            return await router.request_analysis(
                "GET",
                f"/v1/analysis/participant/{user.region_id}/{user.user_id}/summary",
                params={"period": period},
            )
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/summary",
        params={"period": period},
    )


@app.get("/api/v1/participant/wallet")
async def participant_wallet(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/wallet",
    )


@app.get("/api/v1/participant/wallet/ledger")
async def participant_wallet_ledger(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/wallet/ledger",
    )


@app.get("/api/v1/participant/wallet/resets")
async def participant_wallet_resets(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/wallet/resets",
    )


@app.get("/api/v1/participant/devices")
async def participant_devices(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/devices",
    )


@app.post("/api/v1/participant/devices", status_code=status.HTTP_201_CREATED)
async def participant_create_device(
    payload: DeviceCreateRequest,
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "POST",
        f"/v1/participants/{user.user_id}/devices",
        json_body=payload.model_dump(mode="json"),
    )


@app.patch("/api/v1/participant/devices/{device_id}")
async def participant_update_device(
    device_id: uuid.UUID,
    payload: DeviceUpdateRequest,
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "PATCH",
        f"/v1/participants/{user.user_id}/devices/{device_id}",
        json_body=payload.model_dump(mode="json", exclude_none=True),
    )


@app.delete("/api/v1/participant/devices/{device_id}")
async def participant_delete_device(
    device_id: uuid.UUID,
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "DELETE",
        f"/v1/participants/{user.user_id}/devices/{device_id}",
    )


@app.get("/api/v1/participant/trades")
async def participant_trades(
    limit: int = Query(50, ge=1, le=200),
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        f"/v1/participants/{user.user_id}/trades",
        params={"limit": limit},
    )


@app.get("/api/v1/participant/orders")
async def participant_orders(
    user: TokenPayload = Depends(require_participant),
    router: BackendRouter = Depends(get_backend_router),
):
    return await router.request_region(
        user.region_id,
        "GET",
        "/v1/orders",
        params={"participant_id": str(user.user_id)},
    )


# ============================================================================
# Administrator Routes (RBAC + Immutable Audit Log)
# ============================================================================


@app.get("/api/v1/admin/overview", response_model=AdminOverviewSchema)
async def admin_overview(
    actor: TokenPayload = Depends(require_admin(1)),
    router: BackendRouter = Depends(get_backend_router),
):
    """Aggregate live status across all configured regions (tolerates offline regions)."""
    regions_out: List[RegionMetricsSchema] = []
    systems_online = 0
    total_cons_kw = Decimal("0.0000")
    total_prod_kw = Decimal("0.0000")
    agg_spark_cons: List[float] = []
    agg_spark_prod: List[float] = []

    for region_id in router.region_urls:
        try:
            summary = await router.request_region(
                region_id,
                "GET",
                f"/v1/regions/{region_id}/summary",
            )
            systems_online += 1
            rm = RegionMetricsSchema(
                region_id=region_id,
                online=True,
                latest_processed_interval=summary.get("latest_processed_interval"),
                total_production_kwh=Decimal(str(summary.get("total_production_kwh", "0"))),
                total_consumption_kwh=Decimal(str(summary.get("total_consumption_kwh", "0"))),
                total_energy_traded_kwh=Decimal(str(summary.get("total_energy_traded_kwh", "0"))),
                trade_count=int(summary.get("trade_count", 0)),
                total_monetary_volume_eur=Decimal(str(summary.get("total_monetary_volume_eur", "0"))),
                average_execution_price_eur_kwh=(
                    Decimal(str(summary["average_execution_price_eur_kwh"]))
                    if summary.get("average_execution_price_eur_kwh") is not None
                    else None
                ),
                unmatched_energy_kwh=Decimal(str(summary.get("unmatched_energy_kwh", "0"))),
                active_devices=int(summary.get("active_devices", 0)),
                total_devices=int(summary.get("total_devices", 0)),
                participant_count=int(summary.get("participant_count", 0)),
                latest_production_kw=Decimal(str(summary.get("latest_production_kw", "0"))),
                latest_consumption_kw=Decimal(str(summary.get("latest_consumption_kw", "0"))),
                surplus_deficit_kw=Decimal(str(summary.get("surplus_deficit_kw", "0"))),
                sparkline_production_kw=summary.get("sparkline_production_kw", []),
                sparkline_consumption_kw=summary.get("sparkline_consumption_kw", []),
            )
            regions_out.append(rm)
            total_cons_kw += rm.latest_consumption_kw
            total_prod_kw += rm.latest_production_kw

            for idx, val in enumerate(rm.sparkline_consumption_kw):
                if idx >= len(agg_spark_cons):
                    agg_spark_cons.append(val)
                else:
                    agg_spark_cons[idx] += val
            for idx, val in enumerate(rm.sparkline_production_kw):
                if idx >= len(agg_spark_prod):
                    agg_spark_prod.append(val)
                else:
                    agg_spark_prod[idx] += val
        except HTTPException:
            regions_out.append(RegionMetricsSchema(region_id=region_id, online=False))

    return AdminOverviewSchema(
        systems_online=systems_online,
        total_systems=len(router.region_urls),
        total_consumption_kw=total_cons_kw,
        total_production_kw=total_prod_kw,
        sparkline_consumption_kw=[round(x, 4) for x in agg_spark_cons],
        sparkline_production_kw=[round(x, 4) for x in agg_spark_prod],
        regions=regions_out,
    )


@app.get("/api/v1/admin/users", response_model=List[AdminUserViewSchema])
async def admin_list_users(
    q: Optional[str] = Query(None),
    region_id: Optional[str] = Query(None),
    role: Optional[UserRole] = Query(None),
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """List all users (merging Global credentials metadata with Regional participant state)."""
    stmt = select(User).order_by(User.created_at.desc())
    if region_id:
        stmt = stmt.where(User.region_id == region_id)
    if role:
        stmt = stmt.where(User.role == role)
    users = list(db.scalars(stmt).all())

    # Fetch regional participants per configured region
    regional_map: Dict[str, dict] = {}
    for reg in router.region_urls:
        if region_id and reg != region_id:
            continue
        try:
            plist = await router.request_region(reg, "GET", "/v1/participants", params={"region_id": reg})
            for p in plist:
                regional_map[str(p["id"])] = p
        except HTTPException:
            pass

    result: List[AdminUserViewSchema] = []
    q_low = q.strip().lower() if q else None

    for u in users:
        p_data = regional_map.get(str(u.id))
        dev_count = 0
        if p_data:
            for inst in p_data.get("installations", []):
                dev_count += len(inst.get("devices", []))

        item = AdminUserViewSchema(
            id=u.id,
            legal_full_name=u.legal_full_name,
            email=u.email,
            role=u.role,
            region_id=u.region_id,
            admin_level=u.administrator.admin_level if u.administrator else None,
            buy_enabled=p_data.get("buy_enabled") if p_data else None,
            sell_enabled=p_data.get("sell_enabled") if p_data else None,
            device_count=dev_count,
            participant_version=p_data.get("version") if p_data else None,
            user_version=u.version,
            created_at=u.created_at,
        )
        if q_low:
            haystack = f"{item.id} {item.legal_full_name} {item.email} {item.region_id or ''}".lower()
            if q_low not in haystack:
                continue
        result.append(item)
    return result


@app.post("/api/v1/admin/users", response_model=AdminUserViewSchema, status_code=status.HTTP_201_CREATED)
async def admin_create_user(
    payload: AdminUserCreateRequest,
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Create a Market Participant or Administrator (requires CREATE_USER privilege)."""
    action_def = _check_admin_action_permission(db, actor, "CREATE_USER")

    email_norm = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email_norm)):
        raise HTTPException(status_code=409, detail="Email already registered")

    if payload.role == UserRole.MARKET_PARTICIPANT:
        if not payload.region_id or payload.region_id not in VALID_REGIONS:
            raise HTTPException(status_code=400, detail="Valid region_id is required for MARKET_PARTICIPANT")
    else:
        if payload.admin_level is None:
            raise HTTPException(status_code=400, detail="admin_level is required for ADMINISTRATOR")
        if actor.admin_level is not None and actor.admin_level < 5 and payload.admin_level >= actor.admin_level:
            raise HTTPException(status_code=403, detail="Cannot create an Administrator at or above your own level")

    uid = uuid.uuid4()
    user = User(
        id=uid,
        legal_full_name=payload.legal_full_name.strip(),
        email=email_norm,
        password_hash=hash_password(payload.password),
        role=payload.role,
        region_id=payload.region_id if payload.role == UserRole.MARKET_PARTICIPANT else None,
    )
    if payload.role == UserRole.ADMINISTRATOR:
        user.administrator = Administrator(id=uid, admin_level=payload.admin_level)

    db.add(user)
    db.commit()
    db.refresh(user)

    if payload.role == UserRole.MARKET_PARTICIPANT and payload.region_id:
        try:
            await router.request_region(
                payload.region_id,
                "POST",
                "/v1/participants",
                json_body={
                    "id": str(uid),
                    "name": user.legal_full_name,
                    "email": user.email,
                    "region_id": payload.region_id,
                    "initial_balance_eur": str(payload.initial_balance_eur),
                },
            )
        except HTTPException:
            db.delete(user)
            db.commit()
            raise

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=action_def,
        reason=f"Created {payload.role.value} account for {user.email}",
        target_user_id=uid,
        target_region_id=user.region_id,
        details={"role": payload.role.value, "admin_level": payload.admin_level},
    )

    return AdminUserViewSchema(
        id=user.id,
        legal_full_name=user.legal_full_name,
        email=user.email,
        role=user.role,
        region_id=user.region_id,
        admin_level=payload.admin_level if payload.role == UserRole.ADMINISTRATOR else None,
        buy_enabled=True if payload.role == UserRole.MARKET_PARTICIPANT else None,
        sell_enabled=True if payload.role == UserRole.MARKET_PARTICIPANT else None,
        device_count=1 if payload.role == UserRole.MARKET_PARTICIPANT else 0,
        participant_version=1 if payload.role == UserRole.MARKET_PARTICIPANT else None,
        user_version=user.version,
        created_at=user.created_at,
    )


@app.patch("/api/v1/admin/participants/{participant_id}/permissions")
async def admin_update_participant_permissions(
    participant_id: uuid.UUID,
    payload: PermissionUpdateRequest,
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Toggle buy_enabled / sell_enabled on a participant, then log ActionPerformed."""
    if payload.sell_enabled is None and payload.buy_enabled is None:
        raise HTTPException(status_code=400, detail="Must specify buy_enabled and/or sell_enabled")

    action_name = "TOGGLE_SELL_ENABLED" if payload.sell_enabled is not None else "TOGGLE_BUY_ENABLED"
    action_def = _check_admin_action_permission(db, actor, action_name)

    target_user = db.get(User, participant_id)
    if not target_user or target_user.role != UserRole.MARKET_PARTICIPANT or not target_user.region_id:
        raise HTTPException(status_code=404, detail="Market Participant not found")

    # Apply regional change first; if 409 Conflict or error, do NOT log audit entry
    updated = await router.request_region(
        target_user.region_id,
        "PATCH",
        f"/v1/participants/{participant_id}",
        json_body={
            "buy_enabled": payload.buy_enabled,
            "sell_enabled": payload.sell_enabled,
            "version": payload.version,
        },
    )

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=action_def,
        reason=payload.reason,
        target_user_id=participant_id,
        target_region_id=target_user.region_id,
        details={
            "buy_enabled": updated.get("buy_enabled"),
            "sell_enabled": updated.get("sell_enabled"),
            "version": updated.get("version"),
        },
    )
    return updated


@app.delete("/api/v1/admin/users/{user_id}")
async def admin_delete_user(
    user_id: uuid.UUID,
    reason: str = Query("Administrative removal", min_length=3),
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Remove/anonymize a user (requires DELETE_USER privilege)."""
    action_def = _check_admin_action_permission(db, actor, "DELETE_USER")
    if user_id == actor.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own active administrator account")

    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if target.role == UserRole.ADMINISTRATOR and target.administrator:
        if actor.admin_level is not None and target.administrator.admin_level >= actor.admin_level and actor.admin_level < 5:
            raise HTTPException(status_code=403, detail="Cannot delete an Administrator at or above your level")

    target_region = target.region_id
    target_email = target.email

    if target.role == UserRole.MARKET_PARTICIPANT and target.region_id:
        await router.request_region(target.region_id, "DELETE", f"/v1/participants/{user_id}")

    db.delete(target)
    db.commit()

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=action_def,
        reason=reason,
        target_user_id=user_id,
        target_region_id=target_region,
        details={"deleted_email": target_email},
    )
    return {"status": "deleted", "user_id": str(user_id)}


@app.patch("/api/v1/admin/administrators/{admin_id}/level")
def admin_update_level(
    admin_id: uuid.UUID,
    payload: AdminLevelUpdateRequest,
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
):
    """Update an Administrator's privilege level (requires UPDATE_ADMIN_LEVEL and higher rank)."""
    action_def = _check_admin_action_permission(db, actor, "UPDATE_ADMIN_LEVEL")
    target_admin = db.get(Administrator, admin_id)
    if not target_admin:
        raise HTTPException(status_code=404, detail="Administrator not found")

    if actor.admin_level is None:
        raise HTTPException(status_code=403, detail="Missing admin level")

    if actor.admin_level < 5:
        if target_admin.admin_level >= actor.admin_level:
            raise HTTPException(status_code=403, detail="Cannot modify an Administrator at or above your level")
        if payload.admin_level >= actor.admin_level:
            raise HTTPException(status_code=403, detail="Cannot promote an Administrator to or above your level")

    old_level = target_admin.admin_level
    target_admin.admin_level = payload.admin_level
    db.commit()

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=action_def,
        reason=payload.reason,
        target_user_id=admin_id,
        details={"old_level": old_level, "new_level": payload.admin_level},
    )
    return {"id": str(admin_id), "admin_level": payload.admin_level}


@app.get("/api/v1/admin/trades")
async def admin_list_trades(
    region_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    actor: TokenPayload = Depends(require_admin(1)),
    router: BackendRouter = Depends(get_backend_router),
):
    """List trades across one or all regions with buyer/seller details."""
    target_regions = [region_id] if region_id else list(router.region_urls.keys())
    all_trades: List[dict] = []
    for reg in target_regions:
        try:
            rows = await router.request_region(
                reg,
                "GET",
                "/v1/trades",
                params={"region_id": reg, "include_participants": "true", "limit": 200},
            )
            all_trades.extend(rows)
        except HTTPException:
            pass

    if q:
        q_low = q.strip().lower()
        all_trades = [
            t for t in all_trades
            if q_low in f"{t.get('id','')} {t.get('buyer_name','')} {t.get('seller_name','')} {t.get('region_id','')}".lower()
        ]
    all_trades.sort(key=lambda x: x.get("executed_at", ""), reverse=True)
    return all_trades[:200]


@app.get("/api/v1/admin/orders")
async def admin_list_orders(
    region_id: Optional[str] = Query(None),
    actor: TokenPayload = Depends(require_admin(1)),
    router: BackendRouter = Depends(get_backend_router),
):
    """List orders across one or all regions."""
    target_regions = [region_id] if region_id else list(router.region_urls.keys())
    all_orders: List[dict] = []
    for reg in target_regions:
        try:
            rows = await router.request_region(
                reg,
                "GET",
                "/v1/orders",
                params={"region_id": reg, "limit": 200},
            )
            all_orders.extend(rows)
        except HTTPException:
            pass

    all_orders.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return all_orders[:200]


@app.get("/api/v1/admin/analysis")
async def admin_analysis(
    period: str = Query("7d", pattern="^(24h|7d|30d|all)$"),
    actor: TokenPayload = Depends(require_admin(1)),
    router: BackendRouter = Depends(get_backend_router),
):
    """Forward cross-region analytical queries to the read-only Analysis Layer."""
    return await router.request_analysis("GET", "/v1/analysis/overview", params={"period": period})


@app.get("/api/v1/admin/actions", response_model=List[AdminActionSchema])
def admin_list_actions(
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
):
    """List all configured AdministratorAction definitions."""
    return list(
        db.scalars(select(AdministratorAction).order_by(AdministratorAction.minimum_required_level.asc())).all()
    )


@app.post("/api/v1/admin/actions", response_model=AdminActionSchema, status_code=status.HTTP_201_CREATED)
def admin_create_action(
    payload: AdminActionCreateRequest,
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
):
    """Create a new AdministratorAction definition (requires MANAGE_ADMIN_ACTION)."""
    mgr_def = _check_admin_action_permission(db, actor, "MANAGE_ADMIN_ACTION")
    if db.scalar(select(AdministratorAction).where(AdministratorAction.action == payload.action)):
        raise HTTPException(status_code=409, detail="Action already exists")

    act = AdministratorAction(
        id=uuid.uuid4(),
        action=payload.action.upper(),
        reason=payload.reason,
        minimum_required_level=payload.minimum_required_level,
    )
    db.add(act)
    db.commit()
    db.refresh(act)

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=mgr_def,
        reason=f"Created action {act.action} (min level {act.minimum_required_level})",
        details={"action": act.action, "minimum_required_level": act.minimum_required_level},
    )
    return act


@app.patch("/api/v1/admin/actions/{action_id}", response_model=AdminActionSchema)
def admin_update_action(
    action_id: uuid.UUID,
    payload: AdminActionUpdateRequest,
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
):
    """Update an AdministratorAction definition (requires MANAGE_ADMIN_ACTION)."""
    mgr_def = _check_admin_action_permission(db, actor, "MANAGE_ADMIN_ACTION")
    act = db.get(AdministratorAction, action_id)
    if not act:
        raise HTTPException(status_code=404, detail="AdministratorAction not found")

    if payload.reason is not None:
        act.reason = payload.reason
    if payload.minimum_required_level is not None:
        act.minimum_required_level = payload.minimum_required_level
    db.commit()
    db.refresh(act)

    _record_audit_log(
        db,
        admin_id=actor.user_id,
        action_def=mgr_def,
        reason=f"Updated action {act.action}",
        details={"action": act.action, "minimum_required_level": act.minimum_required_level},
    )
    return act


@app.get("/api/v1/admin/audit-logs", response_model=List[AuditLogSchema])
def admin_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
):
    """Read the immutable ActionPerformed audit log."""
    rows = db.execute(
        select(ActionPerformed, User, Administrator, AdministratorAction)
        .join(Administrator, ActionPerformed.admin_id == Administrator.id)
        .join(User, Administrator.id == User.id)
        .join(AdministratorAction, ActionPerformed.action_id == AdministratorAction.id)
        .order_by(ActionPerformed.ts.desc())
        .limit(limit)
    ).all()

    return [
        AuditLogSchema(
            admin_id=log.admin_id,
            admin_name=user.legal_full_name,
            admin_email=user.email,
            admin_level=admin.admin_level,
            action_id=log.action_id,
            action_name=act.action,
            ts=log.ts,
            target_user_id=log.target_user_id,
            target_region_id=log.target_region_id,
            reason=log.reason,
            details=log.details,
        )
        for log, user, admin, act in rows
    ]


@app.get("/api/v1/admin/search")
async def admin_search(
    q: str = Query(..., min_length=1),
    actor: TokenPayload = Depends(require_admin(1)),
    db: Session = Depends(get_global_db),
    router: BackendRouter = Depends(get_backend_router),
):
    """Search across users, trades, and orders for the Admin Control Center search bar."""
    q_low = q.strip().lower()
    users = [
        _user_profile(u).model_dump(mode="json")
        for u in db.scalars(select(User)).all()
        if q_low in f"{u.id} {u.legal_full_name} {u.email} {u.region_id or ''}".lower()
    ][:10]

    trades = await admin_list_trades(region_id=None, q=q, actor=actor, router=router)
    return {"users": users, "trades": trades[:10]}


# ============================================================================
# Frontend SPA Static File Serving
# ============================================================================

FRONTEND_DIR = Path(__file__).resolve().parents[3] / "frontend"

if FRONTEND_DIR.is_dir():
    css_dir = FRONTEND_DIR / "css"
    js_dir = FRONTEND_DIR / "js"
    if css_dir.is_dir():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")
    if js_dir.is_dir():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")

    @app.get("/", include_in_schema=False)
    def serve_index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("v1/"):
            raise HTTPException(status_code=404, detail="API route not found")
        index_file = FRONTEND_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Frontend not found")

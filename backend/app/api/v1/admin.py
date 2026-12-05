"""Admin console (Module 21): the operations side of the platform.

Everything here is `require_roles("admin")` — the only path to that role is a
direct DB promotion (Module 3 refuses self-registering as admin), which is
exactly what an MCA demo wants: no hidden privilege escalation route.

- GET  /admin/stats            dashboard cards (derived metrics via services/moderation)
- GET  /admin/users            search + filter the user base
- POST /admin/users/{id}/suspend      account lock (live JWTs die immediately:
                                      core.deps re-checks status every request)
- POST /admin/users/{id}/reactivate   undo a suspension
- POST /admin/users/{id}/roles        add/remove driver|passenger|admin
- GET  /admin/trips            cross-driver trip board
- GET  /admin/alerts           moderation queue (open + critical first)
- POST /admin/alerts/{id}/resolve     close an alert (Module 18 left this open)

Vehicle verification lives in Module 5 (`/vehicles/admin/*`) and is linked from
the console rather than duplicated.
"""
from datetime import datetime, timezone
from typing import Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import require_roles
from app.services.hub import hub
from app.services.moderation import (
    ASSIGNABLE_ROLES,
    action_guard,
    dashboard,
    sort_alerts,
)

router = APIRouter(prefix="/admin", tags=["admin"])
_admin = require_roles("admin")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _oid(v: str, label: str) -> ObjectId:
    if not ObjectId.is_valid(str(v)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, label)
    return ObjectId(str(v))


def _user_row(doc: Dict) -> Dict:
    return {
        "id": str(doc["_id"]),
        "phone": doc.get("phone"),
        "full_name": doc.get("full_name"),
        "roles": doc.get("roles", []),
        "phone_verified": bool(doc.get("phone_verified", False)),
        "status": doc.get("status", "active"),
        "rating_avg": doc.get("rating_avg"),
        "rating_count": int(doc.get("rating_count", 0)),
        "created_at": doc.get("created_at"),
    }


def _alert_row(doc: Dict) -> Dict:
    return {
        "id": str(doc["_id"]),
        "trip_id": str(doc["trip_id"]),
        "type": doc.get("type"),
        "severity": doc.get("severity"),
        "status": doc.get("status"),
        "point": doc.get("point"),
        "details": doc.get("details"),
        "created_at": doc.get("created_at"),
        "resolved_at": doc.get("resolved_at"),
    }


def _trip_request_row(doc: Dict, driver: Optional[Dict] = None,
                      vehicle: Optional[Dict] = None) -> Dict:
    """Approval-queue representation: keep driver/private data server-side."""
    policy = doc.get("price_policy") or {}
    return {
        "id": str(doc["_id"]),
        "status": doc.get("status"),
        "trip_type": doc.get("trip_type", "live"),
        "source_name": (doc.get("source") or {}).get("name"),
        "destination_name": (doc.get("destination") or {}).get("name"),
        "depart_at": doc.get("depart_at"),
        "seats_offered": int(doc.get("seats_offered", 0)),
        "distance_km": doc.get("distance_km"),
        "total_cost": doc.get("total_cost") or policy.get("total_cost"),
        "cost_per_seat": doc.get("cost_per_seat") or policy.get("cost_per_seat"),
        "driver": {
            "id": str(doc.get("driver_id")),
            "full_name": (driver or {}).get("full_name") or "Driver",
            "phone": (driver or {}).get("phone"),
        },
        "vehicle": {
            "make": (vehicle or {}).get("make"),
            "model": (vehicle or {}).get("model"),
            "plate_no": (vehicle or {}).get("plate_no"),
        },
        "approval_note": doc.get("approval_note"),
        "approved_at": doc.get("approved_at"),
        "created_at": doc.get("created_at"),
    }


class RoleChangeIn(BaseModel):
    role: str
    action: str = Field(default="add")

    @field_validator("role")
    @classmethod
    def role_known(cls, v: str) -> str:
        if v not in ASSIGNABLE_ROLES:
            raise ValueError("role must be " + "|".join(ASSIGNABLE_ROLES))
        return v

    @field_validator("action")
    @classmethod
    def action_known(cls, v: str) -> str:
        if v not in ("add", "remove"):
            raise ValueError("action must be add|remove")
        return v


async def _target_user(db, user_id: str) -> Dict:
    doc = await db.users.find_one({"_id": _oid(user_id, "user not found")})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    return doc


async def _admin_count(db) -> int:
    return await db.users.count_documents({"roles": "admin",
                                           "status": "active"})


@router.get("/stats")
async def admin_stats(user: Dict = Depends(_admin)):
    """Dashboard cards. Counts are cheap; derived metrics come from the pure
    `dashboard()` helper so the console and the report never disagree."""
    _ = user
    db = get_db()
    users_total = await db.users.count_documents({})
    users = {
        "total": users_total,
        "active": await db.users.count_documents({"status": "active"}),
        "suspended": await db.users.count_documents({"status": "suspended"}),
        "drivers": await db.users.count_documents({"roles": "driver"}),
        "passengers": await db.users.count_documents({"roles": "passenger"}),
        "admins": await db.users.count_documents({"roles": "admin"}),
        "phone_verified": await db.users.count_documents({"phone_verified": True}),
    }
    trips_by_status = {}
    for st in ("draft", "pending_approval", "published", "ongoing",
               "completed", "rejected", "cancelled"):
        trips_by_status[st] = await db.trips.count_documents({"status": st})
    trips = {"total": await db.trips.count_documents({}),
             "by_status": trips_by_status}
    bookings_by_status = {}
    for st in ("requested", "accepted", "confirmed", "rejected", "cancelled",
               "completed"):
        bookings_by_status[st] = await db.bookings.count_documents({"status": st})
    bookings = {"total": await db.bookings.count_documents({}),
                "by_status": bookings_by_status}
    alerts_by_severity = {}
    for sev in ("critical", "high", "medium", "low"):
        alerts_by_severity[sev] = await db.safety_alerts.count_documents(
            {"severity": sev, "status": "open"})
    alerts = {"total": await db.safety_alerts.count_documents({}),
              "open": await db.safety_alerts.count_documents({"status": "open"}),
              "by_severity": alerts_by_severity}
    vehicles = {
        "total": await db.vehicles.count_documents({}),
        "pending": await db.vehicles.count_documents(
            {"verification_status": "pending", "is_active": True}),
        "verified": await db.vehicles.count_documents(
            {"verification_status": "verified"}),
        "rejected": await db.vehicles.count_documents(
            {"verification_status": "rejected"}),
    }
    out = dashboard(users, trips, bookings, alerts,
                    locations=await db.locations.count_documents({}),
                    vehicles=vehicles)
    out["stream"] = hub.stats()
    out["generated_at"] = _utcnow()
    return out


@router.get("/users")
async def admin_users(
    q: str = Query(default="", max_length=80),
    status_: str = Query(default="", alias="status"),
    role: str = Query(default=""),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: Dict = Depends(_admin),
):
    """User base browser: substring search on name/phone, plus filters."""
    _ = user
    db = get_db()
    query: Dict = {}
    if q:
        query["$or"] = [{"full_name": {"$regex": q, "$options": "i"}},
                        {"phone": {"$regex": q}}]
    if status_:
        if status_ not in ("active", "suspended", "deleted"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad status filter")
        query["status"] = status_
    if role:
        if role not in ASSIGNABLE_ROLES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad role filter")
        query["roles"] = role
    total = await db.users.count_documents(query)
    cur = (db.users.find(query).sort("created_at", -1)
           .skip(offset).limit(limit))
    rows = [_user_row(d) async for d in cur]
    return {"total": total, "count": len(rows), "offset": offset,
            "limit": limit, "users": rows}


@router.post("/users/{user_id}/suspend")
async def suspend_user(user_id: str, user: Dict = Depends(_admin)):
    """Account lock. Live JWTs stop working immediately because
    core.deps.get_current_user re-reads status on every request."""
    db = get_db()
    target = await _target_user(db, user_id)
    guard = action_guard(user, target, "suspend",
                        admin_count=await _admin_count(db))
    if not guard["allowed"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, guard["reason"])
    updated = await db.users.find_one_and_update(
        {"_id": target["_id"], "status": "active"},
        {"$set": {"status": "suspended", "suspended_at": _utcnow(),
                  "updated_at": _utcnow()}}, return_document=True)
    if updated is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "account changed state")
    return {"suspended": True, "user": _user_row(updated)}


@router.post("/users/{user_id}/reactivate")
async def reactivate_user(user_id: str, user: Dict = Depends(_admin)):
    db = get_db()
    target = await _target_user(db, user_id)
    guard = action_guard(user, target, "reactivate")
    if not guard["allowed"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, guard["reason"])
    updated = await db.users.find_one_and_update(
        {"_id": target["_id"], "status": "suspended"},
        {"$set": {"status": "active", "updated_at": _utcnow()}},
        return_document=True)
    if updated is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "account changed state")
    return {"reactivated": True, "user": _user_row(updated)}


@router.post("/users/{user_id}/roles")
async def change_user_roles(user_id: str, body: RoleChangeIn,
                            user: Dict = Depends(_admin)):
    """Role add/remove — the admin-only path Modules 4/5 deferred here."""
    db = get_db()
    target = await _target_user(db, user_id)
    action = "role_add" if body.action == "add" else "role_remove"
    guard = action_guard(user, target, action, role=body.role,
                        admin_count=await _admin_count(db))
    if not guard["allowed"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, guard["reason"])
    op = ("$addToSet" if body.action == "add" else "$pull")
    updated = await db.users.find_one_and_update(
        {"_id": target["_id"]},
        {op: {"roles": body.role}, "$set": {"updated_at": _utcnow()}},
        return_document=True)
    return {"changed": True, "action": body.action, "role": body.role,
            "user": _user_row(updated)}


@router.get("/trips")
async def admin_trips(
    status_: str = Query(default="", alias="status"),
    live_only: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    user: Dict = Depends(_admin),
):
    """Cross-driver trip board: what is live, what sold, who is driving."""
    _ = user
    db = get_db()
    query: Dict = {}
    if live_only:
        query["status"] = "ongoing"
    elif status_:
        if status_ not in ("draft", "pending_approval", "published", "ongoing",
                           "completed", "rejected", "cancelled"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad status filter")
        query["status"] = status_
    cur = db.trips.find(query).sort("depart_at", -1).limit(limit)
    rows: List[Dict] = []
    async for doc in cur:
        driver = await db.users.find_one({"_id": doc["driver_id"]},
                                         {"full_name": 1, "phone": 1})
        latest = await db.locations.find_one({"trip_id": doc["_id"]},
                                             sort=[("recorded_at", -1)])
        rows.append({
            "id": str(doc["_id"]),
            "source_name": doc["source"]["name"],
            "destination_name": doc["destination"]["name"],
            "depart_at": doc.get("depart_at"),
            "status": doc.get("status"),
            "seats_offered": doc.get("seats_offered"),
            "seats_booked": doc.get("seats_booked", 0),
            "driver_name": (driver or {}).get("full_name"),
            "driver_id": str(doc["driver_id"]),
            "tracked": latest is not None,
            "open_alerts": await db.safety_alerts.count_documents(
                {"trip_id": doc["_id"], "status": "open"}),
            "recurring": doc.get("recurring_group_id") is not None,
        })
    return {"count": len(rows), "trips": rows}


@router.get("/alerts")
async def admin_alerts(
    status_: str = Query(default="open", alias="status"),
    severity: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    user: Dict = Depends(_admin),
):
    """Moderation queue: open + critical first (services/moderation.sort_alerts)."""
    _ = user
    db = get_db()
    query: Dict = {}
    if status_:
        if status_ not in ("open", "acknowledged", "resolved", "all"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad status filter")
        if status_ != "all":
            query["status"] = status_
    if severity:
        if severity not in ("low", "medium", "high", "critical"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad severity filter")
        query["severity"] = severity
    docs = await db.safety_alerts.find(query).limit(limit).to_list(limit)
    ordered = sort_alerts(docs)
    rows = []
    for a in ordered:
        row = _alert_row(a)
        trip = await db.trips.find_one({"_id": a["trip_id"]},
                                       {"source.name": 1, "destination.name": 1,
                                        "driver_id": 1})
        if trip:
            row["source_name"] = trip["source"]["name"]
            row["destination_name"] = trip["destination"]["name"]
            driver = await db.users.find_one({"_id": trip["driver_id"]},
                                             {"full_name": 1})
            row["driver_name"] = (driver or {}).get("full_name")
        rows.append(row)
    return {"count": len(rows), "alerts": rows}


@router.post("/alerts/{alert_id}/resolve")
async def resolve_alert(alert_id: str, user: Dict = Depends(_admin)):
    """Close an alert. Module 18 owned create/acknowledge; resolution is the
    admin's call, and it is recorded with who did it."""
    db = get_db()
    alert = await db.safety_alerts.find_one(
        {"_id": _oid(alert_id, "alert not found")})
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "alert not found")
    if alert.get("status") == "resolved":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "alert is already resolved")
    updated = await db.safety_alerts.find_one_and_update(
        {"_id": alert["_id"], "status": {"$ne": "resolved"}},
        {"$set": {"status": "resolved", "resolved_at": _utcnow(),
                  "resolved_by": user["id"]}}, return_document=True)
    if updated is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "alert changed state")
    return {"resolved": True, "alert": _alert_row(updated)}


# ---------------------------------------------------------------------------
# Driver approval (admin gates whether a driver may publish trips/plans)
# ---------------------------------------------------------------------------

class TripDecisionIn(BaseModel):
    decision: str  # approved | rejected
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("decision")
    @classmethod
    def decision_known(cls, value: str) -> str:
        if value not in ("approved", "rejected"):
            raise ValueError("decision must be approved|rejected")
        return value


@router.get("/trip-requests")
async def admin_trip_requests(
    status_: str = Query(default="pending_approval", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    user: Dict = Depends(_admin),
):
    """Live trips awaiting an administrator's publish decision."""
    _ = user
    if status_ not in ("pending_approval", "approved", "rejected", "all"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "bad trip request status")
    db = get_db()
    query: Dict = {}
    if status_ == "pending_approval":
        query["status"] = "pending_approval"
    elif status_ == "approved":
        query["status"] = "published"
    elif status_ == "rejected":
        query["status"] = "rejected"
    rows: List[Dict] = []
    async for trip in db.trips.find(query).sort("created_at", -1).limit(limit):
        driver = await db.users.find_one({"_id": trip["driver_id"]},
                                         {"full_name": 1, "phone": 1})
        vehicle = await db.vehicles.find_one({"_id": trip["vehicle_id"]},
                                              {"make": 1, "model": 1, "plate_no": 1})
        rows.append(_trip_request_row(trip, driver, vehicle))
    return {"count": len(rows), "trips": rows}


@router.post("/trip-requests/{trip_id}/review")
async def review_trip_request(trip_id: str, body: TripDecisionIn,
                              user: Dict = Depends(_admin)):
    """Approve a pending live trip (publish it) or reject it with an optional note."""
    db = get_db()
    trip = await db.trips.find_one({"_id": _oid(trip_id, "trip not found")})
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "trip not found")
    if trip.get("status") != "pending_approval":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "only pending trip requests can be reviewed")
    now = _utcnow()
    next_status = "published" if body.decision == "approved" else "rejected"
    updated = await db.trips.find_one_and_update(
        {"_id": trip["_id"], "status": "pending_approval"},
        {"$set": {"status": next_status, "approval_note": body.note,
                  "approved_at": now, "approved_by": ObjectId(user["id"]),
                  "updated_at": now}},
        return_document=True)
    if updated is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "trip changed state while reviewing")
    try:
        from app.api.v1.notifications import emit
        route = "{} → {}".format(trip["source"]["name"], trip["destination"]["name"])
        await emit(db, "trip_approved" if body.decision == "approved" else "trip_rejected",
                   actor_id=user["id"], trip_id=str(trip["_id"]), route=route,
                   detail=body.note or "No additional note was provided.", _trip=updated)
    except Exception:
        pass
    driver = await db.users.find_one({"_id": updated["driver_id"]},
                                     {"full_name": 1, "phone": 1})
    vehicle = await db.vehicles.find_one({"_id": updated["vehicle_id"]},
                                          {"make": 1, "model": 1, "plate_no": 1})
    return {"changed": True, "decision": body.decision,
            "trip": _trip_request_row(updated, driver, vehicle)}

def _driver_row(doc: Dict) -> Dict:
    """One driver account with their latest vehicle + approval state."""
    return {
        "id": str(doc["_id"]),
        "full_name": doc.get("full_name", ""),
        "phone": doc.get("phone"),
        "roles": doc.get("roles", []),
        "phone_verified": bool(doc.get("phone_verified", False)),
        "driver_approval": doc.get("driver_approval"),
        "driver_approval_note": doc.get("driver_approval_note"),
        "driver_approval_at": doc.get("driver_approval_at"),
        "driver_approval_by": doc.get("driver_approval_by"),
        "status": doc.get("status", "active"),
        "rating_avg": doc.get("rating_avg"),
        "rating_count": int(doc.get("rating_count", 0)),
        "created_at": doc.get("created_at"),
    }


@router.get("/drivers")
async def admin_drivers(
    status_: str = Query(default="", alias="status"),
    approval: str = Query(default="", description="pending|approved|rejected"),
    limit: int = Query(default=50, ge=1, le=200),
    user: Dict = Depends(_admin),
):
    """All driver accounts with approval state — admin decides who may plan."""
    _ = user
    db = get_db()
    query: Dict = {"roles": "driver"}
    if status_:
        if status_ not in ("active", "suspended"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad status filter")
        query["status"] = status_
    if approval:
        if approval not in ("pending", "approved", "rejected"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "bad approval filter")
        query["driver_approval"] = approval
    cur = db.users.find(query).sort("created_at", -1).limit(limit)
    rows: List[Dict] = []
    async for doc in cur:
        row = _driver_row(doc)
        vehicle = await db.vehicles.find_one(
            {"owner_id": doc["_id"], "is_active": True},
            sort=[("created_at", -1)])
        row["vehicle"] = None
        if vehicle:
            row["vehicle"] = {
                "id": str(vehicle["_id"]),
                "make": vehicle.get("make"),
                "model": vehicle.get("model"),
                "year": vehicle.get("year"),
                "plate_no": vehicle.get("plate_no"),
                "seats_total": vehicle.get("seats_total"),
                "fuel_type": vehicle.get("fuel_type"),
                "mileage_kmpl": vehicle.get("mileage_kmpl"),
                "image_url": vehicle.get("image_url"),
                "verification_status": vehicle.get("verification_status"),
            }
        rows.append(row)
    return {"count": len(rows), "drivers": rows}


class DriverDecisionIn(BaseModel):
    decision: str  # approved | rejected
    note: Optional[str] = None


@router.post("/drivers/{user_id}/approve")
async def approve_driver(user_id: str, body: DriverDecisionIn,
                         user: Dict = Depends(_admin)):
    """Admin accepts/rejects a driver — only approved drivers may plan trips."""
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "decision must be approved|rejected")
    db = get_db()
    target = await _target_user(db, user_id)
    if "driver" not in (target.get("roles") or []):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "account is not a driver")
    now = _utcnow()
    patch = {
        "driver_approval": body.decision,
        "driver_approval_note": body.note,
        "driver_approval_at": now,
        "driver_approval_by": user["id"],
        "updated_at": now,
    }
    if body.decision == "approved":
        patch["status"] = "active"
    await db.users.update_one({"_id": target["_id"]}, {"$set": patch})
    if body.decision == "approved":
        await db.users.update_one({"_id": target["_id"]},
                                  {"$addToSet": {"roles": "driver"}})
    updated = await db.users.find_one({"_id": target["_id"]})
    await db.admin_notifications.insert_one({
        "type": "driver_approved" if body.decision == "approved" else "driver_rejected",
        "title": ("Driver approved — can now publish trips"
                  if body.decision == "approved"
                  else "Driver application rejected"),
        "body": (f"{target.get('full_name')} ({target.get('phone')}) "
                 f"{'is approved' if body.decision == 'approved' else 'was rejected'}"
                 + (f" — {body.note}" if body.note else "")),
        "user_id": target["_id"],
        "actor_id": user["id"],
        "read_at": None,
        "created_at": now,
    })
    return {"changed": True, "decision": body.decision,
            "user": _driver_row(updated)}


@router.get("/notifications")
async def admin_notifications_feed(
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = False,
    user: Dict = Depends(_admin),
):
    """Admin notification feed: accounts created, trips accepted, SOS raised."""
    _ = user
    db = get_db()
    query: Dict = {}
    if unread_only:
        query["read_at"] = None
    docs = await db.admin_notifications.find(query).sort(
        "created_at", -1).limit(limit).to_list(limit)
    out = []
    for d in docs:
        actor = await db.users.find_one(
            {"_id": d.get("actor_id")}, {"full_name": 1, "phone": 1})
        out.append({
            "id": str(d["_id"]),
            "type": d.get("type"),
            "title": d.get("title"),
            "body": d.get("body"),
            "actor_name": (actor or {}).get("full_name") or (actor or {}).get("phone") or "—",
            "user_id": str(d["user_id"]) if d.get("user_id") else None,
            "read_at": d.get("read_at"),
            "created_at": d.get("created_at"),
        })
    unread = sum(1 for d in docs if d.get("read_at") is None)
    return {"count": len(out), "unread": unread, "items": out}


@router.post("/notifications/{notification_id}/read")
async def admin_notification_read(notification_id: str,
                                  user: Dict = Depends(_admin)):
    db = get_db()
    doc = await db.admin_notifications.find_one_and_update(
        {"_id": _oid(notification_id, "notification not found"),
         "read_at": None},
        {"$set": {"read_at": _utcnow()}}, return_document=True)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "notification not found or already read")
    return {"read": True}


# ---------------------------------------------------------------------------
# Fuel price management (admin only) — admin sets petrol/diesel/CNG prices
# ---------------------------------------------------------------------------

from pydantic import BaseModel, Field

class FuelPriceUpdateIn(BaseModel):
    petrol: Optional[float] = Field(default=None, gt=0)
    diesel: Optional[float] = Field(default=None, gt=0)
    cng: Optional[float] = Field(default=None, gt=0)
    ev: Optional[float] = Field(default=None, gt=0)
    hybrid: Optional[float] = Field(default=None, gt=0)


@router.get("/fuel-prices")
async def admin_get_fuel_prices(user: Dict = Depends(_admin)):
    """Get current fuel prices (admin view)."""
    _ = user
    db = get_db()
    settings = get_settings()
    stored = await db.settings.find_one({"_id": "fuel_prices"}) or {}
    return {
        "petrol": float(stored.get("FUEL_PRICE_PETROL", settings.FUEL_PRICE_PETROL)),
        "diesel": float(stored.get("FUEL_PRICE_DIESEL", settings.FUEL_PRICE_DIESEL)),
        "cng": float(stored.get("FUEL_PRICE_CNG", settings.FUEL_PRICE_CNG)),
        "ev": float(stored.get("FUEL_PRICE_EV", settings.FUEL_PRICE_EV)),
        "hybrid": float(stored.get("FUEL_PRICE_HYBRID", settings.FUEL_PRICE_HYBRID)),
        "updated_at": (stored.get("updated_at") or _utcnow()).isoformat() if hasattr(stored.get("updated_at") or _utcnow(), "isoformat") else str(stored.get("updated_at") or _utcnow().isoformat()),
    }


@router.post("/fuel-prices")
async def admin_update_fuel_prices(
    body: FuelPriceUpdateIn,
    user: Dict = Depends(_admin),
):
    """Update fuel prices (admin only). Prices are stored in MongoDB settings
    collection and take effect immediately for all cost calculations."""
    _ = user
    db = get_db()
    settings = get_settings()
    updates = {}
    if body.petrol is not None:
        updates["FUEL_PRICE_PETROL"] = body.petrol
        settings.FUEL_PRICE_PETROL = body.petrol
    if body.diesel is not None:
        updates["FUEL_PRICE_DIESEL"] = body.diesel
        settings.FUEL_PRICE_DIESEL = body.diesel
    if body.cng is not None:
        updates["FUEL_PRICE_CNG"] = body.cng
        settings.FUEL_PRICE_CNG = body.cng
    if body.ev is not None:
        updates["FUEL_PRICE_EV"] = body.ev
        settings.FUEL_PRICE_EV = body.ev
    if body.hybrid is not None:
        updates["FUEL_PRICE_HYBRID"] = body.hybrid
        settings.FUEL_PRICE_HYBRID = body.hybrid

    if not updates:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no prices to update")

    # Store in MongoDB settings collection for persistence
    await db.settings.update_one(
        {"_id": "fuel_prices"},
        {"$set": {**updates, "updated_at": _utcnow(), "updated_by": user["id"]}},
        upsert=True,
    )

    return {
        "updated": updates,
        "petrol": settings.FUEL_PRICE_PETROL,
        "diesel": settings.FUEL_PRICE_DIESEL,
        "cng": settings.FUEL_PRICE_CNG,
        "ev": settings.FUEL_PRICE_EV,
        "hybrid": settings.FUEL_PRICE_HYBRID,
        "updated_at": _utcnow().isoformat(),
        "note": "Fuel prices updated. Restart not required — MongoDB settings override env defaults.",
    }

@router.get("/charts")
async def admin_charts(
    days: int = Query(default=7, ge=1, le=90),
    user: Dict = Depends(_admin),
):
    """Time-series counts for dashboard graphs: signups, trips, bookings,
    SOS alerts — one row per day over the last `days`."""
    _ = user
    from datetime import datetime, timezone, timedelta
    db = get_db()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days - 1)
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)

    def bucket(docs, date_field):
        counts = {}
        for d in docs:
            v = d.get(date_field)
            if v is None:
                continue
            day = (v if hasattr(v, "date") else
                   datetime.fromisoformat(str(v).replace("Z", "+00:00")))
            key = day.strftime("%Y-%m-%d")
            counts[key] = counts.get(key, 0) + 1
        return counts

    users_docs = await db.users.find({"created_at": {"$gte": start}},
                                     {"created_at": 1}).to_list(None)
    trips_docs = await db.trips.find({"created_at": {"$gte": start}},
                                     {"created_at": 1}).to_list(None)
    bookings_docs = await db.bookings.find({"created_at": {"$gte": start}},
                                           {"created_at": 1}).to_list(None)
    alerts_docs = await db.safety_alerts.find({"created_at": {"$gte": start}},
                                              {"created_at": 1}).to_list(None)

    labels = []
    series = {"signups": [], "trips": [], "bookings": [], "alerts": []}
    for i in range(days):
        day = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        labels.append(day)
        u = bucket(users_docs, "created_at").get(day, 0)
        t = bucket(trips_docs, "created_at").get(day, 0)
        b = bucket(bookings_docs, "created_at").get(day, 0)
        a = bucket(alerts_docs, "created_at").get(day, 0)
        series["signups"].append(u)
        series["trips"].append(t)
        series["bookings"].append(b)
        series["alerts"].append(a)

    return {"labels": labels, "days": days, "series": series,
            "generated_at": _utcnow()}


# ---------------------------------------------------------------------------
# Expanded dashboard charts (additional series for admin console graphs)
# ---------------------------------------------------------------------------

def _day_of(v) -> str:
    """Return YYYY-MM-DD from a datetime or ISO string."""
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v)[:10]


@router.get("/charts/expanded")
async def admin_charts_expanded(
    days: int = Query(default=7, ge=1, le=90),
    user: Dict = Depends(_admin),
):
    """Expanded time-series for dashboard graphs: occupancy, fuel price trends,
    completed trips, revenue, seat utilization — one row per day."""
    _ = user
    from datetime import datetime, timezone, timedelta
    db = get_db()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days - 1)
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)

    def bucket(docs, date_field):
        counts = {}
        for d in docs:
            v = d.get(date_field)
            if v is None:
                continue
            day = (v if hasattr(v, "date") else
                   datetime.fromisoformat(str(v).replace("Z", "+00:00")))
            key = day.strftime("%Y-%m-%d")
            counts[key] = counts.get(key, 0) + 1
        return counts

    # Basic counts
    users_docs = await db.users.find({"created_at": {"$gte": start}}, {"created_at": 1}).to_list(None)
    trips_docs = await db.trips.find({"created_at": {"$gte": start}}, {"created_at": 1, "seats_offered": 1, "seats_booked": 1, "status": 1, "total_cost": 1}).to_list(None)
    bookings_docs = await db.bookings.find({"created_at": {"$gte": start}}, {"created_at": 1, "seats": 1, "cost_per_seat": 1, "status": 1}).to_list(None)

    labels = []
    series = {
        "signups": [], "trips": [], "bookings": [],
        "completed_trips": [], "revenue_inr": [],
        "occupancy_pct": [], "seats_utilized": [],
    }
    for i in range(days):
        day = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        labels.append(day)
        u = bucket(users_docs, "created_at").get(day, 0)
        t = bucket(trips_docs, "created_at").get(day, 0)
        b = bucket(bookings_docs, "created_at").get(day, 0)
        series["signups"].append(u)
        series["trips"].append(t)
        series["bookings"].append(b)

        # Completed trips that day
        completed = sum(
            1 for d in trips_docs
            if d.get("status") == "completed"
            and _day_of(d.get("created_at")) == day
        )
        series["completed_trips"].append(completed)

        # Revenue from bookings that day
        day_revenue = sum(
            float(d.get("cost_per_seat") or 0) * int(d.get("seats") or 1)
            for d in bookings_docs
            if d.get("status") in ("accepted", "confirmed", "completed")
            and _day_of(d.get("created_at")) == day
        )
        series["revenue_inr"].append(round(day_revenue, 2))

        # Occupancy: seats utilized / seats offered for trips that day
        day_trips = [d for d in trips_docs if _day_of(d.get("created_at")) == day]
        total_offered = sum(int(d.get("seats_offered") or 0) for d in day_trips)
        total_booked = sum(int(d.get("seats_booked") or 0) for d in day_trips)
        occ = round((total_booked / total_offered * 100) if total_offered > 0 else 0, 1)
        series["occupancy_pct"].append(occ)
        series["seats_utilized"].append(total_booked)

    return {"labels": labels, "days": days, "series": series,
            "generated_at": _utcnow()}


@router.get("/tracking/active")
async def active_tracking_fleet(user: Dict = Depends(_admin)):
    """Fleet-wide live vehicle tracking for active rides (Admin only)."""
    db = get_db()
    from app.services.hub import hub
    from app.services.tracking import is_stale, progress_frac

    trips_cur = db.trips.find({"status": "ongoing"}).sort("started_at", -1)
    items = []
    now = _utcnow()
    async for trip in trips_cur:
        fix = await db.locations.find_one({"trip_id": trip["_id"]}, sort=[("recorded_at", -1)])
        driver = await db.users.find_one({"_id": trip["driver_id"]})
        vehicle = await db.vehicles.find_one({"_id": trip["vehicle_id"]})
        bookings_cur = db.bookings.find({
            "trip_id": trip["_id"],
            "status": {"$in": ["accepted", "confirmed", "requested"]}
        })
        passengers = []
        async for b in bookings_cur:
            p_user = await db.users.find_one({"_id": b["passenger_id"]})
            passengers.append({
                "booking_id": str(b["_id"]),
                "passenger_id": str(b["passenger_id"]),
                "name": (p_user or {}).get("full_name", "Passenger"),
                "phone": (p_user or {}).get("phone", ""),
                "seats": b.get("seats", 1),
                "status": b.get("status"),
                "pickup": b.get("pickup", {}),
                "dropoff": b.get("dropoff", {}),
            })

        alerts_cur = db.safety_alerts.find({"trip_id": trip["_id"], "status": "open"})
        open_alerts = [{
            "id": str(a["_id"]),
            "type": a.get("type"),
            "severity": a.get("severity"),
            "status": a.get("status"),
            "details": a.get("details"),
            "created_at": a.get("created_at"),
        } async for a in alerts_cur]

        lng = fix["point"]["coordinates"][0] if fix else None
        lat = fix["point"]["coordinates"][1] if fix else None
        prog = None
        if lng is not None and lat is not None:
            geom = (trip.get("route_geometry") or {}).get("coordinates")
            if geom and len(geom) >= 2:
                prog = progress_frac(geom, lng, lat)
                rem = prog.get("remaining_km")
                spd = fix.get("speed_kmph")
                spd_val = spd if (spd and spd > 5.0) else 25.0
                prog["eta_min"] = round((rem / spd_val) * 60, 1) if rem is not None else None

        stale = is_stale(fix.get("recorded_at"), now) if fix else True

        items.append({
            "trip_id": str(trip["_id"]),
            "status": trip.get("status"),
            "trip_type": trip.get("trip_type", "live"),
            "source_name": trip.get("source", {}).get("name"),
            "destination_name": trip.get("destination", {}).get("name"),
            "source": trip.get("source"),
            "destination": trip.get("destination"),
            "route_geometry": trip.get("route_geometry"),
            "depart_at": trip.get("depart_at"),
            "started_at": trip.get("started_at"),
            "driver": {
                "id": str(driver["_id"]) if driver else str(trip["driver_id"]),
                "name": (driver or {}).get("full_name", "Driver"),
                "phone": (driver or {}).get("phone", ""),
                "rating_avg": (driver or {}).get("rating_avg"),
            },
            "vehicle": {
                "make": (vehicle or {}).get("make"),
                "model": (vehicle or {}).get("model"),
                "plate_no": (vehicle or {}).get("plate_no"),
                "color": (vehicle or {}).get("color"),
            },
            "passengers": passengers,
            "passengers_count": len(passengers),
            "latest_fix": {
                "lng": lng,
                "lat": lat,
                "speed_kmph": fix.get("speed_kmph") if fix else None,
                "accuracy_m": fix.get("accuracy_m") if fix else None,
                "heading_deg": fix.get("heading_deg") if fix else None,
                "recorded_at": fix.get("recorded_at") if fix else None,
            } if fix else None,
            "progress": prog,
            "stale": stale,
            "open_alerts": open_alerts,
            "watchers": hub.subscriber_count(str(trip["_id"])),
        })
    return {"count": len(items), "trips": items}





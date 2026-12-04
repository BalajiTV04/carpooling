"""AI Chatbot API (Module 27) — Voltride Assistant.
Endpoints:
- POST /chat/message       — send message, get AI reply (route/fare context)
- GET  /chat/route-details — route details for a trip (context for chatbot)
- GET  /chat/fare-breakdown — fare breakdown for a booking (context for chatbot)
- GET  /chat/info           — chatbot name, model, capabilities
"""
from datetime import datetime, timezone
from typing import Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user

router = APIRouter(prefix="/chat", tags=["chatbot"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _oid(v: str, label: str = "not found") -> ObjectId:
    if not ObjectId.is_valid(str(v)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, label)
    return ObjectId(str(v))


class ChatMessageIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    trip_id: Optional[str] = None
    booking_id: Optional[str] = None


class ChatMessageOut(BaseModel):
    reply: str
    model: str
    generated_at: str


@router.get("/info")
async def chatbot_info():
    settings = get_settings()
    return {
        "name": settings.AI_CHATBOT_NAME,
        "provider": settings.AI_PROVIDER,
        "model": settings.AI_MODEL,
        "capabilities": [
            "route_details",
            "fare_breakdown",
            "petrol_diesel_price_info",
            "trip_duration_and_distance",
            "seat_availability",
        ],
        "has_api_key": bool(settings.OPENAI_API_KEY),
        "generated_at": _utcnow().isoformat(),
    }


@router.get("/route-details")
async def chatbot_route_details(
    trip_id: str = Query(..., description="Trip ID"),
    user: Dict = Depends(get_current_user),
):
    _ = user
    db = get_db()
    trip = await db.trips.find_one({"_id": _oid(trip_id)})
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "trip not found")
    driver = await db.users.find_one({"_id": trip["driver_id"]}, {"full_name": 1, "phone": 1})
    vehicle = await db.vehicles.find_one({"_id": trip["vehicle_id"]}, {"make": 1, "model": 1, "plate_no": 1, "fuel_type": 1, "mileage_kmpl": 1})
    return {
        "trip_id": str(trip["_id"]),
        "source": trip["source"]["name"],
        "destination": trip["destination"]["name"],
        "depart_at": trip.get("depart_at"),
        "distance_km": trip.get("distance_km"),
        "duration_min": trip.get("duration_min"),
        "seats_offered": trip.get("seats_offered"),
        "seats_booked": trip.get("seats_booked", 0),
        "seats_left": trip.get("seats_offered", 0) - trip.get("seats_booked", 0),
        "status": trip.get("status"),
        "fuel_type": trip.get("fuel_type", vehicle.get("fuel_type") if vehicle else "petrol"),
        "mileage_kmpl": trip.get("mileage_kmpl") or vehicle.get("mileage_kmpl") if vehicle else None,
        "fuel_price_per_unit": trip.get("fuel_price_per_unit") or trip.get("fuel_price"),
        "cost_per_seat": trip.get("cost_per_seat"),
        "driver_name": (driver or {}).get("full_name"),
        "vehicle": {
            "make": (vehicle or {}).get("make"),
            "model": (vehicle or {}).get("model"),
            "plate_no": (vehicle or {}).get("plate_no"),
        },
    }


@router.get("/fare-breakdown")
async def chatbot_fare_breakdown(
    booking_id: str = Query(..., description="Booking ID"),
    user: Dict = Depends(get_current_user),
):
    _ = user
    db = get_db()
    booking = await db.bookings.find_one({"_id": _oid(booking_id)})
    if booking is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "booking not found")
    trip = await db.trips.find_one({"_id": booking["trip_id"]})
    return {
        "booking_id": str(booking["_id"]),
        "trip_id": str(booking["trip_id"]),
        "seats": booking.get("seats", 1),
        "cost_per_seat": booking.get("cost_per_seat") or trip.get("cost_per_seat") if trip else None,
        "total_amount": booking.get("total_amount") or booking.get("amount"),
        "status": booking.get("status"),
        "pickup": booking.get("pickup"),
        "dropoff": booking.get("dropoff"),
        "created_at": booking.get("created_at"),
    }


@router.post("/message", response_model=ChatMessageOut)
async def chatbot_message(body: ChatMessageIn):
    settings = get_settings()

    context_parts: List[str] = []
    db = get_db()
    if body.trip_id:
        try:
            trip = await db.trips.find_one({"_id": _oid(body.trip_id)})
            if trip:
                context_parts.append(
                    f"Trip: {trip['source']['name']} -> {trip['destination']['name']}, "
                    f"distance: {trip.get('distance_km')} km, "
                    f"departure: {trip.get('depart_at')}, "
                    f"seats: {trip.get('seats_offered')} offered, "
                    f"{trip.get('seats_booked', 0)} booked, "
                    f"fuel price: ₹{trip.get('fuel_price_per_unit') or trip.get('fuel_price') or 'N/A'}/unit"
                )
        except Exception:
            pass
    if body.booking_id:
        try:
            booking = await db.bookings.find_one({"_id": _oid(body.booking_id)})
            if booking:
                context_parts.append(
                    f"Booking: {booking.get('seats', 1)} seat(s), "
                    f"status: {booking.get('status')}, "
                    f"cost per seat: ₹{booking.get('cost_per_seat') or 'N/A'}"
                )
        except Exception:
            pass

    context = "\n".join(context_parts) if context_parts else "No specific trip or booking context."

    if not settings.OPENAI_API_KEY or settings.OPENAI_API_KEY == "sk-your-openai-key-here":
        reply = _rule_based_reply(body.message, context)
        return ChatMessageOut(reply=reply, model="rule-based", generated_at=_utcnow().isoformat())

    try:
        import httpx
        headers = {
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
            "Content-Type": "application/json",
        }
        system_prompt = (
            f"You are {settings.AI_CHATBOT_NAME}, an AI assistant for a carpooling ride-sharing app. "
            f"Help users with route details, fare calculations, petrol/diesel prices, "
            f"seat availability, trip duration, and general ride questions. "
            f"Be concise, friendly, and helpful. Use Indian Rupee (₹) for prices. "
            f"If you don't know something, say so honestly.\n\nContext:\n{context}"
        )
        payload = {
            "model": settings.AI_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": body.message},
            ],
            "max_tokens": settings.AI_MAX_TOKENS,
            "temperature": settings.AI_TEMPERATURE,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            if resp.status_code == 200:
                data = resp.json()
                reply = data["choices"][0]["message"]["content"]
                return ChatMessageOut(
                    reply=reply,
                    model=settings.AI_MODEL,
                    generated_at=_utcnow().isoformat(),
                )
    except Exception:
        pass

    reply = _rule_based_reply(body.message, context)
    return ChatMessageOut(reply=reply, model="rule-based-fallback", generated_at=_utcnow().isoformat())


def _rule_based_reply(message: str, context: str) -> str:
    msg_lower = message.lower().strip()
    greetings = ("hi", "hello", "hey", "good morning", "good evening", "namaste")
    if any(g in msg_lower for g in greetings):
        return (
            f"Hello! I'm {get_settings().AI_CHATBOT_NAME}, your carpooling assistant. "
            f"I can help you with route details, fare breakdowns, petrol/diesel prices, "
            f"seat availability, and trip information. What would you like to know?"
        )
    if "fuel" in msg_lower or "petrol" in msg_lower or "diesel" in msg_lower:
        settings = get_settings()
        return (
            f"Fuel prices (per litre): Petrol ₹{settings.FUEL_PRICE_PETROL}, "
            f"Diesel ₹{settings.FUEL_PRICE_DIESEL}, CNG ₹{settings.FUEL_PRICE_CNG}. "
            f"These prices are set by the admin and used to calculate your fare."
        )
    if "fare" in msg_lower or "price" in msg_lower or "cost" in msg_lower or "amount" in msg_lower:
        return (
            "Your fare is calculated as: (Distance ÷ Mileage) × Fuel Price + Other Expenses, "
            "then divided by the number of available seats. "
            "Ask me for a fare breakdown on a specific booking for exact details."
        )
    if "seat" in msg_lower or "availability" in msg_lower:
        return (
            "Seat availability depends on how many seats the driver offered "
            "and how many are already booked. Check the trip details to see seats left."
        )
    if "route" in msg_lower or "distance" in msg_lower or "time" in msg_lower or "duration" in msg_lower:
        if context:
            return f"Here are your route details:\n{context}"
        return (
            "I can help with route details, distance, and estimated duration. "
            "Please provide a trip ID so I can look up the specific route for you."
        )
    return (
        f"I'm {get_settings().AI_CHATBOT_NAME}. I can help with route details, "
        f"fare breakdowns, fuel prices, seat availability, and trip information. "
        f"What would you like to know?"
    )
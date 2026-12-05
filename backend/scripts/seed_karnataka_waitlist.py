"""Seed a Karnataka trip with 3 available seats and 4 passenger booking requests
ranked by nearest detour.

Run from backend/:
    python scripts/seed_karnataka_waitlist.py
"""
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bson import ObjectId
from app.core.database import get_db, ping_db
from app.core.security import hash_password
from app.services.matching import match_trip
from app.services.pickup import optimise_pickup_point
from app.services.ranker import enrich_match


async def main():
    if not await ping_db():
        print("ERROR: MongoDB is not reachable.")
        return

    db = get_db()
    now = datetime.now(timezone.utc)

    # 1. Driver account (Bengaluru, Karnataka)
    driver_phone = "+919900112200"
    driver = await db.users.find_one({"phone": driver_phone})
    if not driver:
        res = await db.users.insert_one({
            "phone": driver_phone,
            "password_hash": hash_password("pass1234"),
            "full_name": "Rajesh Kumar (Karnataka Driver)",
            "roles": ["driver", "passenger"],
            "phone_verified": True,
            "driver_approval_status": "approved",
            "status": "active",
            "mileage_kmpl": 18.0,
            "created_at": now,
            "updated_at": now,
        })
        driver_id = res.inserted_id
    else:
        driver_id = driver["_id"]
        await db.users.update_one(
            {"_id": driver_id},
            {"$set": {
                "phone_verified": True,
                "driver_approval_status": "approved",
                "status": "active",
            }},
        )

    # 2. 5-seat vehicle (4 passenger seats available, 1 driver)
    plate = "KA01VR5005"
    veh = await db.vehicles.find_one({"plate_no": plate})
    if not veh:
        vres = await db.vehicles.insert_one({
            "driver_id": driver_id,
            "make": "Maruti",
            "model": "Swift Dzire",
            "year": 2023,
            "color": "White",
            "plate_no": plate,
            "seats_total": 4,       # 4 passenger seats
            "seat_capacity": 5,     # 5 total seats (4 + 1 driver)
            "fuel_type": "petrol",
            "mileage_kmpl": 18.0,
            "verification_status": "verified",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        })
        veh_id = vres.inserted_id
    else:
        veh_id = veh["_id"]

    # 3. Clean up any previous demo Karnataka waitlist trip
    old_trips = await db.trips.find({"source.name": "Hebbal Flyover, Bengaluru (KA Demo)"}).to_list(None)
    for ot in old_trips:
        await db.bookings.delete_many({"trip_id": ot["_id"]})
        await db.trips.delete_one({"_id": ot["_id"]})

    # Bengaluru corridor route: Hebbal -> Mekhri Circle -> MG Road -> Silk Board -> Electronic City
    route_coords = [
        [77.5946, 13.0358],  # Hebbal
        [77.5855, 13.0125],  # Mekhri Circle
        [77.6033, 12.9756],  # MG Road / Trinity
        [77.6229, 12.9177],  # Silk Board
        [77.6700, 12.8452],  # Electronic City
    ]

    depart_at = now + timedelta(days=1)
    trip_doc = {
        "driver_id": driver_id,
        "vehicle_id": veh_id,
        "source": {
            "name": "Hebbal Flyover, Bengaluru (KA Demo)",
            "address": "Outer Ring Road, Hebbal, Bengaluru, Karnataka",
            "point": {"type": "Point", "coordinates": [77.5946, 13.0358]},
        },
        "destination": {
            "name": "Electronic City Phase 1, Bengaluru, Karnataka",
            "address": "Hosur Road, Electronic City, Bengaluru, Karnataka",
            "point": {"type": "Point", "coordinates": [77.6700, 12.8452]},
        },
        "route_geometry": {"type": "LineString", "coordinates": route_coords},
        "distance_km": 26.5,
        "duration_min": 48.0,
        "depart_at": depart_at,
        "seats_offered": 3,             # Only 3 seats available
        "seats_booked": 0,
        "allow_waitlist_requests": True, # Allow 4+ members to request at a time
        "trip_type": "live",
        "fuel_type": "petrol",
        "fuel_price": 104.5,
        "fuel_price_per_unit": 104.5,
        "vehicle_mileage_kmpl": 18.0,
        "total_cost": 154.0,
        "cost_per_seat": 52.0,
        "status": "published",
        "created_at": now,
        "updated_at": now,
    }
    tres = await db.trips.insert_one(trip_doc)
    trip_id = tres.inserted_id

    # 4. Create 4 passengers with different pickup locations (varying detours)
    passengers_spec = [
        ("+919900112201", "Aarav Sharma", [77.5860, 13.0120], [77.6695, 12.8460], 0.12),   # Nearest detour
        ("+919900112202", "Priya Nair",   [77.6080, 12.9740], [77.6690, 12.8465], 0.58),   # 2nd nearest
        ("+919900112203", "Karthik Gowda",[77.6300, 12.9220], [77.6685, 12.8470], 1.24),   # 3rd nearest
        ("+919900112204", "Sneha Rao",    [77.6600, 12.9650], [77.6680, 12.8480], 3.45),   # Highest detour (4th)
    ]

    for phone, name, p_coord, d_coord, detour_override in passengers_spec:
        u = await db.users.find_one({"phone": phone})
        if not u:
            ures = await db.users.insert_one({
                "phone": phone,
                "password_hash": hash_password("pass1234"),
                "full_name": name,
                "roles": ["passenger"],
                "phone_verified": True,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            })
            uid = ures.inserted_id
        else:
            uid = u["_id"]

        opt = optimise_pickup_point(route_coords, p_coord, d_coord)
        chosen = opt.get("chosen")
        match = match_trip(route_coords, p_coord, d_coord)
        enrich_match(match)

        b_doc = {
            "trip_id": trip_id,
            "passenger_id": uid,
            "driver_id": driver_id,
            "seats": 1,
            "seats_reserved_at_request": False,
            "pickup": {
                "name": (chosen or {}).get("label") or f"{name} Pickup",
                "point": {"type": "Point", "coordinates": (chosen or {}).get("coordinates") or p_coord},
            },
            "dropoff": {
                "name": "Electronic City Phase 1",
                "point": {"type": "Point", "coordinates": d_coord},
            },
            "pickup_distance_m": round(((chosen or {}).get("walk_km") or 0.2) * 1000, 0),
            "detour_km": detour_override,
            "passenger_distance_km": match.get("passenger_distance_km") or 18.0,
            "estimated_contribution": 52.0,
            "overlap_pct": match.get("overlap_pct") or 75.0,
            "match_score": match.get("score") or 0.85,
            "ai_score": match.get("ai_score") or 0.85,
            "ai_model": match.get("ai_model") or "ranker-v1",
            "status": "requested",
            "created_at": now,
            "updated_at": now,
        }
        await db.bookings.insert_one(b_doc)

    print(f"Created Karnataka demo trip {trip_id} (Hebbal -> Electronic City, 3 seats)")
    print(f"Driver login: {driver_phone} / pass1234")
    print("4 passenger requests seeded with detours: 0.12 km, 0.58 km, 1.24 km, 3.45 km")


if __name__ == "__main__":
    asyncio.run(main())

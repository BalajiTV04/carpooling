"""Seed the A -> D (2 seats) segment-based dynamic cost-sharing example:
- Driver creates Trip A -> D (100 km, 20 km/l, Rs 100/L = Rs 500 total, 2 seats)
- Passenger 1 joins at B (20 km) -> D (100 km): B->D split 2 ways => P1 = Rs 200, Driver = Rs 300
- Passenger 2 joins at C (40 km) -> D (100 km):
  * 0-20 km (A->B): Rs 100 (Driver alone)
  * 20-40 km (B->C): Rs 100 / 2 = Rs 50 each (Driver, P1)
  * 40-100 km (C->D): Rs 300 / 3 = Rs 100 each (Driver, P1, P2)
  => P1 reduced from Rs 200 -> Rs 150 (Saved Rs 50!)
  => P2 = Rs 100
  => Driver reduced from Rs 300 -> Rs 250 (Saved Rs 50!)

Run from backend/:
    python scripts/seed_segment_split_demo.py
"""
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bson import ObjectId
from app.core.database import get_db, ping_db
from app.core.security import hash_password
from app.services.cost_sharing import recompute_trip_fares


async def main():
    if not await ping_db():
        print("ERROR: MongoDB is not reachable.")
        return

    db = get_db()
    now = datetime.now(timezone.utc)

    # 1. Driver account
    drv_phone = "+919900223300"
    drv = await db.users.find_one({"phone": drv_phone})
    if not drv:
        res = await db.users.insert_one({
            "phone": drv_phone,
            "password_hash": hash_password("pass1234"),
            "full_name": "Vikram Shetty (A->D Driver)",
            "roles": ["driver", "passenger"],
            "phone_verified": True,
            "driver_approval_status": "approved",
            "status": "active",
            "mileage_kmpl": 20.0,
            "created_at": now,
            "updated_at": now,
        })
        drv_id = res.inserted_id
    else:
        drv_id = drv["_id"]

    # 2. Vehicle (20 km/l)
    plate = "KA02SG2020"
    veh = await db.vehicles.find_one({"plate_no": plate})
    if not veh:
        vres = await db.vehicles.insert_one({
            "owner_id": drv_id,
            "driver_id": drv_id,
            "make": "Hyundai",
            "model": "i20",
            "year": 2023,
            "color": "Blue",
            "plate_no": plate,
            "seats_total": 4,
            "seat_capacity": 5,
            "fuel_type": "petrol",
            "mileage_kmpl": 20.0,
            "verification_status": "verified",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        })
        veh_id = vres.inserted_id
    else:
        veh_id = veh["_id"]

    # 3. Clean previous A->D demo trip
    old = await db.trips.find({"source.name": "Point A: Bengaluru (Majestic)"}).to_list(None)
    for t in old:
        await db.bookings.delete_many({"trip_id": t["_id"]})
        await db.segments.delete_many({"trip_id": t["_id"]})
        await db.trips.delete_one({"_id": t["_id"]})

    route_coords = [
        [77.5713, 12.9767],  # A: Bengaluru (0 km)
        [77.2800, 12.7980],  # B: Bidadi (20 km)
        [77.2810, 12.7150],  # C: Ramanagara (40 km)
        [76.6394, 12.2958],  # D: Mysuru (100 km)
    ]

    trip_res = await db.trips.insert_one({
        "driver_id": drv_id,
        "vehicle_id": veh_id,
        "source": {
            "name": "Point A: Bengaluru (Majestic)",
            "address": "Bengaluru, Karnataka",
            "point": {"type": "Point", "coordinates": route_coords[0]},
        },
        "destination": {
            "name": "Point D: Mysuru Suburban",
            "address": "Mysuru, Karnataka",
            "point": {"type": "Point", "coordinates": route_coords[3]},
        },
        "route_geometry": {"type": "LineString", "coordinates": route_coords},
        "distance_km": 100.0,
        "route_km": 100.0,
        "duration_min": 120.0,
        "depart_at": now + timedelta(days=2),
        "seats_offered": 2,
        "passenger_seats": 2,
        "seats_booked": 2,
        "seats_left": 0,
        "trip_type": "long",
        "fuel_type": "petrol",
        "fuel_price": 100.0,
        "fuel_price_per_unit": 100.0,
        "vehicle_mileage_kmpl": 20.0,
        "total_cost": 500.0,
        "cost_per_seat": 250.0,
        "status": "published",
        "created_at": now,
        "updated_at": now,
    })
    trip_id = trip_res.inserted_id

    # 4. Passenger 1 (joins at B = 20 km -> D = 100 km)
    p1_phone = "+919900223301"
    p1 = await db.users.find_one({"phone": p1_phone})
    if not p1:
        p1_id = (await db.users.insert_one({
            "phone": p1_phone,
            "password_hash": hash_password("pass1234"),
            "full_name": "Rohan (Point B -> D)",
            "roles": ["passenger"],
            "phone_verified": True,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        })).inserted_id
    else:
        p1_id = p1["_id"]

    await db.bookings.insert_one({
        "trip_id": trip_id,
        "passenger_id": p1_id,
        "driver_id": drv_id,
        "seats": 1,
        "pickup": {"name": "Point B (20 km)", "point": {"type": "Point", "coordinates": route_coords[1]}},
        "dropoff": {"name": "Point D (100 km)", "point": {"type": "Point", "coordinates": route_coords[3]}},
        "pickup_along_km": 20.0,
        "drop_along_km": 100.0,
        "detour_km": 0.0,
        "passenger_distance_km": 80.0,
        "estimated_contribution": 200.0,
        "cost_share": 200.0,
        "status": "accepted",
        "created_at": now,
        "updated_at": now,
    })

    # Step 1 recompute (Driver + P1): Driver=300, P1=200
    r1 = await recompute_trip_fares(db, trip_id, reason="passenger_1_joined_at_B")
    print("After P1 (B->D) joined:", r1["passengers"], "| Driver share:", r1["driver_share"])

    # 5. Passenger 2 (joins at C = 40 km -> D = 100 km)
    p2_phone = "+919900223302"
    p2 = await db.users.find_one({"phone": p2_phone})
    if not p2:
        p2_id = (await db.users.insert_one({
            "phone": p2_phone,
            "password_hash": hash_password("pass1234"),
            "full_name": "Ananya (Point C -> D)",
            "roles": ["passenger"],
            "phone_verified": True,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        })).inserted_id
    else:
        p2_id = p2["_id"]

    await db.bookings.insert_one({
        "trip_id": trip_id,
        "passenger_id": p2_id,
        "driver_id": drv_id,
        "seats": 1,
        "pickup": {"name": "Point C (40 km)", "point": {"type": "Point", "coordinates": route_coords[2]}},
        "dropoff": {"name": "Point D (100 km)", "point": {"type": "Point", "coordinates": route_coords[3]}},
        "pickup_along_km": 40.0,
        "drop_along_km": 100.0,
        "detour_km": 0.0,
        "passenger_distance_km": 60.0,
        "estimated_contribution": 100.0,
        "cost_share": 100.0,
        "status": "accepted",
        "created_at": now + timedelta(seconds=5),
        "updated_at": now + timedelta(seconds=5),
    })

    # Step 2 recompute (Driver + P1 + P2): Driver=250 (was 300), P1=150 (was 200), P2=100
    r2 = await recompute_trip_fares(db, trip_id, reason="passenger_2_joined_at_C")
    print("After P2 (C->D) joined:", r2["passengers"], "| Driver share:", r2["driver_share"])
    print(f"Demo logins -> Driver: {drv_phone} / pass1234 | P1: {p1_phone} / pass1234 | P2: {p2_phone} / pass1234")


if __name__ == "__main__":
    asyncio.run(main())

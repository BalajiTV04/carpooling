// Trip client: driver publish flow + shared Trip shape.
export type GeoPoint = { type: "Point"; coordinates: [number, number] };
export type PlaceRef = { name: string; address?: string | null; point: GeoPoint };
export type Trip = {
  id: string; source_name: string; destination_name: string;
  source: PlaceRef; destination: PlaceRef;
  depart_at: string; seats_offered: number; seats_booked: number;
  seats_left: number; vehicle_id: string; status: string;
  distance_km: number | null; duration_min?: number | null;
  trip_type?: string; fuel_price?: number; fuel_type?: string;
  cost_per_seat?: number; total_cost?: number; monthly_cost?: number;
  other_expenses?: Array<{ name: string; amount: number }> | null;
  other_expenses_total?: number | null;
  cost_summary?: {
    total_cost: number;
    driver_share: number;
    previous_driver_share?: number | null;
    driver_fare_changed?: boolean;
    passengers_total: number;
    seats_left: number;
    segments?: Array<{
      from_km: number;
      to_km: number;
      km: number;
      cost: number;
      occupants: number;
      per_person: number;
    }>;
  } | null;
  is_sold_out?: boolean;
  approval_note?: string | null;
  driver?: { name?: string; rating_avg?: number | null; rating_count?: number };
  vehicle?: { make?: string; model?: string; plate_no?: string; fuel_type?: string; mileage_kmpl?: number };
  passenger_distance_km?: number | null;
  detour_km?: number | null;
  extra_time_min?: number | null;
  estimated_contribution?: number | null;
  pickup?: { label?: string; coordinates?: [number, number]; lat?: number; lng?: number; walk_km?: number; detour_km?: number } | null;
  drop?: { label?: string; coordinates?: [number, number]; lat?: number; lng?: number; dist_km?: number } | null;
  match_score?: number | null;
  route_geometry?: { type: string; coordinates: [number, number][] } | null;
  route_alternatives?: Array<{ type: string; coordinates: [number, number][] }> | null;
};

// Module 19: post-trip receipt (read-only, money frozen at completion).
export type TripSummary = {
  trip_id: string; status: string; completed: boolean;
  source_name: string | null; destination_name: string | null;
  distance_km: number | null; seats_offered: number; seats_sold: number;
  occupancy_pct: number; passengers: number; collected_total: number;
  auto_rejected: number; depart_at: string | null;
  completed_at: string | null; duration_min: number | null;
  bookings: {
    booking_id: string; passenger_id: string; seats: number;
    cost_share: number
  }[];
  note: string;
};

import { req } from "@/lib/http";

export const tripApi = {
  mine: (): Promise<Trip[]> => req("/trips/mine"),
  available: (params?: {
    destination?: string;
    source?: string;
    trip_type?: string;
    src_lat?: number;
    src_lng?: number;
    dst_lat?: number;
    dst_lng?: number;
    radius_km?: number;
  }): Promise<Trip[]> => {
    const sp = new URLSearchParams();
    if (params?.destination) sp.set("destination", params.destination);
    if (params?.source) sp.set("source", params.source);
    if (params?.trip_type) sp.set("trip_type", params.trip_type);
    if (params?.src_lat != null) sp.set("src_lat", String(params.src_lat));
    if (params?.src_lng != null) sp.set("src_lng", String(params.src_lng));
    if (params?.dst_lat != null) sp.set("dst_lat", String(params.dst_lat));
    if (params?.dst_lng != null) sp.set("dst_lng", String(params.dst_lng));
    if (params?.radius_km != null) sp.set("radius_km", String(params.radius_km));
    const qs = sp.toString();
    return req(`/trips/available${qs ? `?${qs}` : ""}`);
  },
  create: (b: object): Promise<Trip> =>
    req("/trips", { method: "POST", body: JSON.stringify(b) }),
  update: (id: string, b: object): Promise<Trip> =>
    req(`/trips/${id}`, { method: "PATCH", body: JSON.stringify(b) }),
  publish: (id: string): Promise<Trip> =>
    req(`/trips/${id}/publish`, { method: "POST" }),
  cancel: (id: string): Promise<Trip> =>
    req(`/trips/${id}/cancel`, { method: "POST" }),
  // Module 20: submit draft trip to admin approval queue.
  submitForApproval: (id: string): Promise<Trip> =>
    req(`/trips/${id}/submit-approval`, { method: "POST" }),
  remove: (id: string) => req(`/trips/${id}`, { method: "DELETE" }),
  // Module 19: explicit lifecycle close.
  start: (id: string): Promise<Trip> =>
    req(`/trips/${id}/start`, { method: "POST" }),
  complete: (id: string): Promise<TripSummary & { segments_persisted: number }> =>
    req(`/trips/${id}/complete`, { method: "POST" }),
  summary: (id: string): Promise<TripSummary> => req(`/trips/${id}/summary`)
};

export function statusCls(s: string) {
  return s === "published"
    ? "bg-brand-teal text-brand-teal"
    : s === "draft"
      ? "border border-brand-teal/50 text-brand-teal"
      : s === "cancelled"
        ? "border border-rose-400/50 text-rose-300"
        : "border border-[rgba(154,151,255,.4)] text-accent";
}

// Chatbot client (Module 27): Voltride Assistant AI chat
import { req } from "@/lib/http";

export type ChatMessageIn = {
  message: string;
  trip_id?: string;
  booking_id?: string;
};

export type ChatMessageOut = {
  reply: string;
  model: string;
  generated_at: string;
};

export type ChatbotInfo = {
  name: string;
  provider: string;
  model: string;
  capabilities: string[];
  has_api_key: boolean;
  generated_at: string;
};

export type RouteDetails = {
  trip_id: string;
  source: string;
  destination: string;
  depart_at: string | null;
  distance_km: number | null;
  duration_min: number | null;
  seats_offered: number | null;
  seats_booked: number;
  seats_left: number;
  status: string;
  fuel_type: string;
  mileage_kmpl: number | null;
  fuel_price_per_unit: number | null;
  cost_per_seat: number | null;
  driver_name: string | null;
  vehicle: { make: string | null; model: string | null; plate_no: string | null };
};

export type FareBreakdown = {
  booking_id: string;
  trip_id: string;
  seats: number;
  cost_per_seat: number | null;
  total_amount: number | null;
  status: string;
  pickup: any;
  dropoff: any;
  created_at: string | null;
};

export const chatApi = {
  info: (): Promise<ChatbotInfo> => req("/chat/info"),

  routeDetails: (tripId: string): Promise<RouteDetails> =>
    req(`/chat/route-details?trip_id=${encodeURIComponent(tripId)}`),

  fareBreakdown: (bookingId: string): Promise<FareBreakdown> =>
    req(`/chat/fare-breakdown?booking_id=${encodeURIComponent(bookingId)}`),

  message: (body: ChatMessageIn): Promise<ChatMessageOut> =>
    req("/chat/message", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
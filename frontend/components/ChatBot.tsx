"use client";

/**
 * ChatBot.tsx — Voltride Assistant floating chat widget (Module 27)
 */
import React, { useState, useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { chatApi } from "@/lib/chat";

interface ChatBotProps {
  tripId?: string;
  bookingId?: string;
}

export default function ChatBot({ tripId, bookingId }: ChatBotProps) {
  const pathname = usePathname();
  const isAdminRoute = pathname?.startsWith("/admin") ?? false;

  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<{ text: string; sender: "user" | "bot" }[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [botName, setBotName] = useState("Voltride Assistant");
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (isAdminRoute) return;
    chatApi.info().then((info) => setBotName(info.name)).catch(() => setBotName("Voltride Assistant"));
    setMessages([{ text: `Hello! I'm ${botName}, your carpooling assistant. How can I help you today?`, sender: "bot" }]);
  }, [isAdminRoute]);

  useEffect(() => {
    if (isAdminRoute) return;
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isAdminRoute]);

  if (isAdminRoute) return null;

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    const userMessage = input;
    setInput("");
    setLoading(true);
    setMessages((prev) => [...prev, { text: userMessage, sender: "user" }]);
    try {
      const reply = await chatApi.message({ message: userMessage, trip_id: tripId || undefined, booking_id: bookingId || undefined });
      setMessages((prev) => [...prev, { text: reply.reply, sender: "bot" }]);
    } catch (err) {
      setMessages((prev) => [...prev, { text: "Sorry, having trouble connecting. Try again later.", sender: "bot" }]);
    } finally { setLoading(false); }
  };

  return (
    <div className="fixed bottom-6 right-6 z-50">
      <button
        onClick={() => setIsOpen(!isOpen)}
        className={`w-14 h-14 rounded-full flex items-center justify-center shadow-lg shadow-glow-teal transition-all ${
          isOpen ? "bg-brand-teal text-on-brand-teal rotate-90" : "bg-brand-teal text-on-brand-teal"
        }`}
        aria-label="Open chatbot"
      >
        <svg className="w-7 h-7" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
        </svg>
      </button>

      {isOpen && (
        <div className="mt-3 w-[380px] h-[520px] bg-card border border-line rounded-2xl shadow-2xl flex flex-col overflow-hidden">
          <div className="bg-brand-teal text-on-brand-teal px-4 py-3 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 rounded-full bg-on-brand-teal flex items-center justify-center text-brand-teal">
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
              </div>
              <div>
                <div className="text-sm font-semibold text-ink">{botName}</div>
                <div className="text-xs ink/70">AI Carpooling Assistant</div>
              </div>
            </div>
            <button onClick={() => setIsOpen(false)} className="text-on-brand-teal/80 hover:text-on-brand-teal" aria-label="Close chat">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-bg">
            {messages.map((m, i) => (
              <div key={i} className={`max-w-[85%] p-3 rounded-2xl ${m.sender === "user" ? "bg-brand-teal text-on-brand-teal text-right ml-auto" : "bg-surface border border-line text-ink"}`}>
                {m.text}
              </div>
            ))}
            {loading && (
              <div className="flex gap-1">
                {[1, 2, 3].map((i) => (<div key={i} className="w-2 h-2 rounded-full bg-muted animate-pulse" />))}
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
          <div className="p-3 border-t border-line bg-card">
            <form onSubmit={handleSend} className="flex gap-2">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask about routes, fares, fuel prices..."
                className="flex-1 px-4 py-2.5 rounded-xl border border-line bg-surface text-ink placeholder-muted/60 focus:outline-none focus:ring-2 focus:ring-brand-teal focus:border-brand-teal text-sm transition-all"
                disabled={loading}
              />
              <button type="submit" disabled={loading || !input.trim()} className="px-4 py-2.5 rounded-xl bg-brand-teal text-on-brand-teal text-sm font-medium disabled:opacity-50 transition-colors">
                Send
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
import "./globals.css";
import { Inter } from "next/font/google";
import { SessionProvider } from "@/components/SessionProvider";
import { NavBar } from "@/components/NavBar";
import ChatBot from "@/components/ChatBot";
import { ThemeToggle } from "@/components/ThemeToggle";
import { AnimatePresence } from "framer-motion";

export { metadata } from "./layout.metadata";

const inter = Inter({ subsets: ["latin"] });

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.className} suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem("theme");var d=t==="dark"||(t!=="light"&&window.matchMedia("(prefers-color-scheme: dark)").matches);if(!d)document.documentElement.setAttribute("data-theme","light");}catch(e){}})();`,
          }}
        />
      </head>
      <body className="min-h-screen antialiased">
        <SessionProvider>
          <AnimatePresence>
            <NavBar key="nav-bar" />
            <ThemeToggle key="theme-toggle" />
            {children && <>{children}</>}
            <ChatBot key="chat-bot" />
          </AnimatePresence>
        </SessionProvider>
      </body>
    </html>
  );
}

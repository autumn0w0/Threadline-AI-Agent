import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Nav } from "@/components/Nav";

export const metadata: Metadata = { title: "Threadline", description: "Outfits from your own closet" };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#2d5b4f" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-dvh">
        <main className="mx-auto max-w-xl px-4 pb-28 pt-5">{children}</main>
        <Nav />
      </body>
    </html>
  );
}

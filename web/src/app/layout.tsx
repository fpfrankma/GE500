import type { Metadata } from "next";
import "./globals.css";
import { Footer, Masthead, Tape } from "@/components/Layout";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.GE500_SITE_URL ?? "http://localhost:3000"),
  title: {
    default: "GE500 — Old School RuneScape market index",
    template: "%s | GE500",
  },
  description:
    "GE500 is a traded-value-weighted index of 500 economically significant Old School RuneScape Grand Exchange items, with sector indices, market breadth and a daily market report.",
  applicationName: "GE500",
  openGraph: {
    type: "website",
    siteName: "GE500",
    title: "GE500 — Old School RuneScape market index",
    description:
      "A traded-value-weighted index of 500 economically significant Grand Exchange items.",
  },
  twitter: { card: "summary_large_image" },
  robots: { index: true, follow: true },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <Masthead />
        <Tape />
        <main className="shell">{children}</main>
        <Footer />
      </body>
    </html>
  );
}

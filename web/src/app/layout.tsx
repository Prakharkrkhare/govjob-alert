import "./globals.css";
import type { Metadata } from "next";
import { Toaster } from "sonner";

export const metadata: Metadata = {
  title: "GovJob Alert",
  description: "Personal government job alerts",
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "https://govjob-alert.vercel.app"),
  openGraph: { title: "GovJob Alert", description: "Personal government job alerts", url: "/" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        {children}
        <Toaster richColors closeButton position="top-right" />
      </body>
    </html>
  );
}

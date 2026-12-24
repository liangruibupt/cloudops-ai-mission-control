import type { Metadata } from "next";
import { connection } from "next/server";
import { AppShell } from "@/components/app-shell";
import { Providers } from "@/components/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: "CloudOps AI Mission Control",
  description: "Cloud operations console",
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  await connection();
  const env = process.env;
  const demoAuth = env.NEXT_PUBLIC_DEMO_AUTH === "true";
  return (
    <html lang="en">
      <body>
        <Providers demoAuth={demoAuth}>
          <AppShell demoAuth={demoAuth}>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}

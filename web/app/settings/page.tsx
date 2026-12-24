import { connection } from "next/server";
import { SettingsPage } from "@/components/settings-page";

export default async function Page() {
  await connection();
  return <SettingsPage demoAuth={process.env.NEXT_PUBLIC_DEMO_AUTH === "true"} />;
}

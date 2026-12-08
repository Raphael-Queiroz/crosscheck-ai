import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Project Template",
  description: "Shows whether the API and the database are up.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

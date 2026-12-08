import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Crosscheck",
  description: "Verifiable customer-service assistants grounded in company documents.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

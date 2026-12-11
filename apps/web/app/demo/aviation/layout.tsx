import type { Metadata } from "next";

import "../../globals.css";

export const metadata: Metadata = {
  title: "Ridgeline Aero Maintenance",
  description: "Maintenance questions, answered from the handbook.",
};

export default function AviationRootLayout({ children }: LayoutProps<"/demo/aviation">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

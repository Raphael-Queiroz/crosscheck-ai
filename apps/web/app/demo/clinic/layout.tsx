import type { Metadata } from "next";

import "../../globals.css";

export const metadata: Metadata = {
  title: "Clínica Serra Clara",
  description: "Atendimento com calma e informação clara.",
};

export default function ClinicRootLayout({ children }: LayoutProps<"/demo/clinic">) {
  return (
    <html lang="pt-BR">
      <body>{children}</body>
    </html>
  );
}

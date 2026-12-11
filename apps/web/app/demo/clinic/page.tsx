import { DemoSite } from "@/components/demo-site";
import { SITE_STRINGS } from "@/lib/site-strings";

export default function ClinicDemoPage() {
  return (
    <DemoSite
      companyName="Clínica Serra Clara"
      notice={SITE_STRINGS.pt["notice.clinic"]}
      heading="Atendimento com calma e informação clara"
      body="Tire suas dúvidas sobre consultas, exames e orientações com o assistente no canto da tela. Ele responde só com base nos documentos da clínica e mostra a página de onde veio cada informação."
      assistantKey="pk_clinic_demo"
    />
  );
}

import { DemoSite } from "@/components/demo-site";
import { SITE_STRINGS } from "@/lib/site-strings";

export default function AviationDemoPage() {
  return (
    <DemoSite
      companyName="Ridgeline Aero Maintenance"
      notice={SITE_STRINGS.en["notice.aviation"]}
      heading="Maintenance questions, answered from the handbook"
      body="Ask the assistant in the corner of the page. It answers only from public FAA handbooks and advisory circulars, and shows the page behind every answer."
      assistantKey="pk_aviation_demo"
    />
  );
}

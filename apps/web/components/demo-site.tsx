type DemoSiteProps = {
  companyName: string;
  notice: string;
  heading: string;
  body: string;
  assistantKey: string;
};

export function DemoSite({
  companyName,
  notice,
  heading,
  body,
  assistantKey,
}: DemoSiteProps) {
  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex w-full max-w-[1200px] items-center px-4 py-4 sm:px-6">
          <span className="font-heading text-base font-semibold tracking-tight text-foreground">
            {companyName}
          </span>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1200px] flex-1 px-4 pt-6 pb-24 sm:px-6 sm:pt-10">
        <p
          role="note"
          className="rounded-lg border border-border border-l-2 border-l-foreground/40 bg-card px-4 py-3 text-sm text-muted-foreground"
        >
          {notice}
        </p>

        <section className="mt-10 max-w-2xl">
          <h1 className="font-heading text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
            {heading}
          </h1>
          <p className="mt-4 text-base leading-relaxed text-muted-foreground sm:text-lg">{body}</p>
        </section>
      </main>

      <script src="/widget.js" data-assistant={assistantKey} async />
    </div>
  );
}

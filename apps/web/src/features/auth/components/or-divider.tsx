export function OrDivider() {
  return (
    <div className="flex items-center gap-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">
      <span aria-hidden="true" className="h-px flex-1 bg-foreground/10" />
      or
      <span aria-hidden="true" className="h-px flex-1 bg-foreground/10" />
    </div>
  );
}

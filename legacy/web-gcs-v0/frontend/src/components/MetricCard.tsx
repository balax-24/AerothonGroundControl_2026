interface MetricCardProps {
  label: string;
  value: string;
  hint?: string;
  tone?: "default" | "good" | "warn";
}

export function MetricCard({ label, value, hint, tone = "default" }: MetricCardProps) {
  return (
    <article className={`metric-card tone-${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      {hint ? <small>{hint}</small> : null}
    </article>
  );
}

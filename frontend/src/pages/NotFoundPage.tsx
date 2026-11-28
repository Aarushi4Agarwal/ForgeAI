import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="py-20">
      <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-muted">404</p>
      <h1 className="mt-3 text-3xl font-semibold tracking-tight">This page does not exist.</h1>
      <Link to="/" className="mt-6 inline-block text-sm font-medium text-ink underline decoration-brass underline-offset-4">
        Back to system status
      </Link>
    </div>
  );
}

export function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="error-banner">
      {message}
    </p>
  );
}

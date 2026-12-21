import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";

export function NotFoundPage() {
  return (
    <div className="grid min-h-[60vh] place-items-center px-6 text-center">
      <div className="space-y-3">
        <p className="text-sm font-medium text-accent-600">404</p>
        <h1 className="text-2xl font-semibold">Page not found</h1>
        <p className="text-sm text-ink-600">The page you are looking for does not exist or has moved.</p>
        <Button asChild><Link to="/">Go to the home page</Link></Button>
      </div>
    </div>
  );
}

import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/utils/cn";

type Variant = "primary" | "secondary" | "danger" | "ghost";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-harbor text-ivory hover:bg-steel",
  secondary: "border border-line bg-ivory text-ink hover:bg-ivory-2",
  danger: "bg-coral text-ivory hover:bg-coral/90",
  ghost: "text-muted hover:bg-ivory-2 hover:text-ink",
};

export function Button({ variant = "secondary", className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      className={cn(
        "inline-flex h-9 items-center gap-2 rounded-sm px-3.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        VARIANTS[variant],
        className,
      )}
      {...props}
    />
  );
}

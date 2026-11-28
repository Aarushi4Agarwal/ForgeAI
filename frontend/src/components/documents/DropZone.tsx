import { UploadCloud } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";

import { SUPPORTED_EXTENSIONS } from "@/types/documents";
import { cn } from "@/utils/cn";

interface DropZoneProps {
  maxUploadMb?: number;
  disabled?: boolean;
  onFiles: (files: File[]) => void;
}

export function DropZone({ maxUploadMb, disabled, onFiles }: DropZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    const files = Array.from(event.dataTransfer.files);
    if (files.length) onFiles(files);
  };

  return (
    <div
      role="button"
      tabIndex={0}
      aria-disabled={disabled}
      aria-label="Upload knowledge documents"
      onClick={() => !disabled && inputRef.current?.click()}
      onKeyDown={(e) => {
        if ((e.key === "Enter" || e.key === " ") && !disabled) {
          e.preventDefault();
          inputRef.current?.click();
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={handleDrop}
      className={cn(
        "group flex cursor-pointer flex-col items-center justify-center border border-dashed px-6 py-12 text-center transition-colors",
        dragging ? "border-seaglass bg-seaglass/10" : "border-ink/25 bg-ivory-2/40 hover:border-ink/50 hover:bg-ivory-2/70",
        disabled && "cursor-not-allowed opacity-60",
      )}
    >
      <UploadCloud className={cn("size-6 transition-colors", dragging ? "text-seaglass" : "text-muted group-hover:text-ink")} strokeWidth={1.5} />
      <p className="mt-4 text-[15px] font-medium text-ink">Drop documents here, or click to browse</p>
      <p className="mt-1.5 font-mono text-[11px] tracking-wide text-muted uppercase">
        {SUPPORTED_EXTENSIONS.map((e) => e.slice(1)).join(" · ")}
        {maxUploadMb ? ` — max ${maxUploadMb} MB each` : ""}
      </p>
      <input
        ref={inputRef}
        type="file"
        multiple
        hidden
        accept={SUPPORTED_EXTENSIONS.join(",")}
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = ""; // allow re-selecting the same file
          if (files.length) onFiles(files);
        }}
      />
    </div>
  );
}

import { FileUp } from "lucide-react";
import { useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { useUploadEvidence } from "@/api/hooks";
import { Alert } from "@/components/ui/feedback";
import { ACCEPTED_LABEL, ACCEPTED_TYPES } from "@/lib/uploads";
import { Spinner } from "@/components/ui/feedback";

export function EvidenceUploader({ complaintId }: { complaintId: string }) {
  const upload = useUploadEvidence(complaintId);
  const ref = useRef<HTMLInputElement>(null);
  const [errors, setErrors] = useState<string[]>([]);

  async function onFiles(list: FileList | null) {
    if (!list) return;
    setErrors([]);
    const failed: string[] = [];
    for (const file of Array.from(list)) {
      try { await upload.mutateAsync({ file }); } catch (e) { failed.push(`${file.name}: ${e instanceof ApiError ? e.message : "upload failed"}`); }
    }
    setErrors(failed);
    if (ref.current) ref.current.value = "";
  }

  return (
    <div className="space-y-3">
      <input ref={ref} id="upload-evidence" type="file" multiple accept={ACCEPTED_TYPES} className="sr-only" onChange={(e) => onFiles(e.target.files)} />
      <label htmlFor="upload-evidence" className="flex cursor-pointer items-center justify-center gap-2 rounded-card border-2 border-dashed border-line-strong bg-surface px-4 py-5 text-sm font-medium text-ink-800 hover:border-accent-500 focus-within:outline-2">
        <FileUp className="size-4 text-accent-600" aria-hidden />Add evidence ({ACCEPTED_LABEL})
      </label>
      {upload.isPending && <Spinner label="Uploading and reading text" />}
      {errors.map((e) => <Alert key={e} tone="error">{e}</Alert>)}
    </div>
  );
}

import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export type ExportProgress = { id: string; done: number; total: number };

export function getExportEyeSize(): Promise<number> {
  return invoke<number>("get_export_eye_size");
}

export function setExportEyeSize(size: number): Promise<number> {
  return invoke<number>("set_export_eye_size", { size });
}

export function exportCapture(id: string): Promise<string> {
  return invoke<string>("export_capture", { id });
}

export function onExportProgress(
  id: string,
  handler: (progress: ExportProgress) => void,
): Promise<UnlistenFn> {
  return listen<ExportProgress>("export-progress", (event) => {
    if (event.payload.id === id) handler(event.payload);
  });
}

export function formatProgress({ done, total }: ExportProgress): string {
  const percent = total === 0 ? 0 : Math.floor((done / total) * 100);
  return `${done} / ${total}（${percent}%）`;
}

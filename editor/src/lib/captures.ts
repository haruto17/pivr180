import { invoke } from "@tauri-apps/api/core";

export type Side = "left" | "right";

export type CaptureSummary = {
  id: string;
  kind: "photo" | "video";
  durationNs?: number;
};

export function listCaptures(): Promise<CaptureSummary[]> {
  return invoke<CaptureSummary[]>("list_captures");
}

// Not rounded to the nearest second: a 59.6 s video would read as 1:00, longer than what was recorded.
export function formatDuration(durationNs: number): string {
  const seconds = Math.floor(durationNs / 1e9);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = String(seconds % 60).padStart(2, "0");
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}`
    : `${minutes}:${rest}`;
}

export function getCaptureThumbnail(id: string, side: Side): Promise<string> {
  return invoke<string>("capture_thumbnail", { id, side });
}

export type CapturePreview = {
  dataUrl: string;
  width: number;
  height: number;
};

export function getCapturePreview(
  id: string,
  side: Side,
): Promise<CapturePreview> {
  return invoke<CapturePreview>("capture_preview", { id, side });
}

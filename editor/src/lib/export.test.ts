import { invoke } from "@tauri-apps/api/core";
import { listen, type EventCallback } from "@tauri-apps/api/event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  exportCapture,
  formatProgress,
  getExportEyeSize,
  onExportProgress,
  setExportEyeSize,
  type ExportProgress,
} from "./export";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn() }));

describe("export", () => {
  beforeEach(() => {
    vi.mocked(invoke).mockReset();
  });

  it("gets the per-eye export size from the backend", async () => {
    vi.mocked(invoke).mockResolvedValue(2880);
    await expect(getExportEyeSize()).resolves.toBe(2880);
    expect(invoke).toHaveBeenCalledWith("get_export_eye_size");
  });

  it("sends the new per-eye export size to the backend", async () => {
    vi.mocked(invoke).mockResolvedValue(2048);
    await expect(setExportEyeSize(2048)).resolves.toBe(2048);
    expect(invoke).toHaveBeenCalledWith("set_export_eye_size", { size: 2048 });
  });

  it("exports a capture and returns the written path", async () => {
    const path = "/r/exports/20260101-090000-000_180_LR.jpg";
    vi.mocked(invoke).mockResolvedValue(path);
    await expect(exportCapture("20260101-090000-000")).resolves.toBe(path);
    expect(invoke).toHaveBeenCalledWith("export_capture", {
      id: "20260101-090000-000",
    });
  });

  it("passes on export progress events of the given capture only", async () => {
    const unlisten = vi.fn();
    let callback!: EventCallback<ExportProgress>;
    vi.mocked(listen).mockImplementation(async (_event, handler) => {
      callback = handler as EventCallback<ExportProgress>;
      return unlisten;
    });
    const handler = vi.fn();

    await expect(onExportProgress("20260101-090000-000", handler)).resolves.toBe(
      unlisten,
    );
    const emit = (payload: ExportProgress) =>
      callback({ event: "export-progress", id: 1, payload });
    emit({ id: "20260101-090000-000", done: 1, total: 3 });
    emit({ id: "20260101-090000-001", done: 2, total: 3 });

    expect(listen).toHaveBeenCalledWith("export-progress", expect.any(Function));
    expect(handler).toHaveBeenCalledOnce();
    expect(handler).toHaveBeenCalledWith({
      id: "20260101-090000-000",
      done: 1,
      total: 3,
    });
  });

  it("formats progress as frames written out of all with a floored percentage", () => {
    expect(formatProgress({ id: "a", done: 0, total: 1800 })).toBe(
      "0 / 1800（0%）",
    );
    expect(formatProgress({ id: "a", done: 1799, total: 1800 })).toBe(
      "1799 / 1800（99%）",
    );
    expect(formatProgress({ id: "a", done: 1800, total: 1800 })).toBe(
      "1800 / 1800（100%）",
    );
  });
});

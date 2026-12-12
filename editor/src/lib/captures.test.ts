import { invoke } from "@tauri-apps/api/core";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  formatDuration,
  getCapturePreview,
  getCaptureThumbnail,
  listCaptures,
} from "./captures";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));

describe("captures", () => {
  beforeEach(() => {
    vi.mocked(invoke).mockReset();
  });

  it("lists the captures with their kind and video duration from the backend", async () => {
    const captures = [
      { id: "20260301-120000-500", kind: "video", durationNs: 83_400_000_000 },
      { id: "20260101-090000-000", kind: "photo" },
    ];
    vi.mocked(invoke).mockResolvedValue(captures);
    await expect(listCaptures()).resolves.toEqual(captures);
    expect(invoke).toHaveBeenCalledWith("list_captures");
  });

  it.each([
    [0, "0:00"],
    [59_600_000_000, "0:59"],
    [83_400_000_000, "1:23"],
    [600_000_000_000, "10:00"],
    [3_605_000_000_000, "1:00:05"],
  ])("formats %i ns of recording as %s", (durationNs, text) => {
    expect(formatDuration(durationNs)).toBe(text);
  });

  it("requests the thumbnail of one side of a capture", async () => {
    const dataUrl = "data:image/jpeg;base64,AAAA";
    vi.mocked(invoke).mockResolvedValue(dataUrl);
    await expect(
      getCaptureThumbnail("20260101-090000-000", "right"),
    ).resolves.toBe(dataUrl);
    expect(invoke).toHaveBeenCalledWith("capture_thumbnail", {
      id: "20260101-090000-000",
      side: "right",
    });
  });

  it("requests the preview of one side of a capture with its original size", async () => {
    const preview = {
      dataUrl: "data:image/jpeg;base64,AAAA",
      width: 4056,
      height: 3040,
    };
    vi.mocked(invoke).mockResolvedValue(preview);
    await expect(
      getCapturePreview("20260101-090000-000", "left"),
    ).resolves.toEqual(preview);
    expect(invoke).toHaveBeenCalledWith("capture_preview", {
      id: "20260101-090000-000",
      side: "left",
    });
  });
});

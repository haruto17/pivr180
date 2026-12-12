// @vitest-environment jsdom
import { invoke } from "@tauri-apps/api/core";
import { listen, type EventCallback } from "@tauri-apps/api/event";
import { flushSync, mount, tick, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ExportProgress } from "./export";
import ExportButton from "./ExportButton.svelte";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn() }));

const ID = "20260101-090000-000";
const OUTPUT = `/r/exports/${ID}_180_LR.jpg`;

let button: ReturnType<typeof mount>;
let progressListener: EventCallback<ExportProgress> | undefined;
const unlisten = vi.fn();

function emitProgress(payload: ExportProgress) {
  progressListener!({ event: "export-progress", id: 1, payload });
  flushSync();
}

function settle() {
  return new Promise((resolve) => setTimeout(resolve)).then(tick);
}

function exportButton() {
  return document.querySelector("button")!;
}

beforeEach(() => {
  vi.mocked(invoke).mockReset();
  unlisten.mockReset();
  progressListener = undefined;
  vi.mocked(listen).mockReset();
  vi.mocked(listen).mockImplementation(async (event, handler) => {
    expect(event).toBe("export-progress");
    progressListener = handler as EventCallback<ExportProgress>;
    return unlisten;
  });
  button = mount(ExportButton, { target: document.body, props: { id: ID } });
});

afterEach(() => {
  unmount(button);
});

describe("ExportButton.svelte", () => {
  it("exports the capture and shows the written path", async () => {
    vi.mocked(invoke).mockResolvedValue(OUTPUT);

    exportButton().click();
    flushSync();
    await settle();

    expect(invoke).toHaveBeenCalledWith("export_capture", { id: ID });
    expect(document.body.textContent).toContain(`${OUTPUT} に書き出しました`);
    expect(document.querySelector('[role="alert"]')).toBeNull();
  });

  it("shows the export in progress and disables the button until it finishes", async () => {
    let finish!: (path: string) => void;
    vi.mocked(invoke).mockReturnValue(
      new Promise((resolve) => (finish = resolve)),
    );

    exportButton().click();
    flushSync();

    expect(document.body.textContent).toContain("書き出し中…");
    expect(exportButton().disabled).toBe(true);

    finish(OUTPUT);
    await settle();

    expect(document.body.textContent).not.toContain("書き出し中…");
    expect(exportButton().disabled).toBe(false);
  });

  it("shows the error when the export fails", async () => {
    vi.mocked(invoke).mockRejectedValue("left.jpg: No such file or directory");

    exportButton().click();
    flushSync();
    await settle();

    expect(document.querySelector('[role="alert"]')!.textContent).toBe(
      "left.jpg: No such file or directory",
    );
    expect(document.body.textContent).not.toContain("に書き出しました");
  });

  it("clears the previous error when exporting again succeeds", async () => {
    vi.mocked(invoke).mockRejectedValueOnce("failed");
    exportButton().click();
    flushSync();
    await settle();

    vi.mocked(invoke).mockResolvedValue(OUTPUT);
    exportButton().click();
    flushSync();
    await settle();

    expect(document.querySelector('[role="alert"]')).toBeNull();
    expect(document.body.textContent).toContain(`${OUTPUT} に書き出しました`);
  });

  it("shows the progress of this capture while exporting a video", async () => {
    let finish!: (path: string) => void;
    vi.mocked(invoke).mockReturnValue(
      new Promise((resolve) => (finish = resolve)),
    );

    exportButton().click();
    flushSync();
    await settle();
    emitProgress({ id: ID, done: 45, total: 180 });

    expect(document.body.textContent).toContain("書き出し中… 45 / 180（25%）");

    emitProgress({ id: "20260101-090000-001", done: 1, total: 2 });

    expect(document.body.textContent).toContain("書き出し中… 45 / 180（25%）");

    finish(OUTPUT);
    await settle();

    expect(document.body.textContent).not.toContain("書き出し中…");
    expect(unlisten).toHaveBeenCalledOnce();
  });

  it("stops listening for progress when the export fails", async () => {
    vi.mocked(invoke).mockRejectedValue("ffmpeg が見つかりません");

    exportButton().click();
    flushSync();
    await settle();

    expect(unlisten).toHaveBeenCalledOnce();
    expect(document.querySelector('[role="alert"]')!.textContent).toBe(
      "ffmpeg が見つかりません",
    );
  });

  it("starts each export without the progress of the previous one", async () => {
    let finish!: (path: string) => void;
    vi.mocked(invoke).mockReturnValue(
      new Promise((resolve) => (finish = resolve)),
    );
    exportButton().click();
    flushSync();
    await settle();
    emitProgress({ id: ID, done: 180, total: 180 });
    finish(OUTPUT);
    await settle();

    vi.mocked(invoke).mockReturnValue(new Promise(() => {}));
    exportButton().click();
    flushSync();
    await settle();

    expect(document.body.textContent).toContain("書き出し中…");
    expect(document.body.textContent).not.toContain("180 / 180");
  });
});

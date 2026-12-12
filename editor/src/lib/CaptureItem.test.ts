import { render } from "svelte/server";
import { describe, expect, it, vi } from "vitest";
import CaptureItem from "./CaptureItem.svelte";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));

describe("CaptureItem.svelte", () => {
  it("shows the capture id with left and right thumbnail slots side by side", () => {
    const { body } = render(CaptureItem, {
      props: { id: "20260101-090000-000", kind: "photo" },
    });
    expect(body).toContain("<h3>20260101-090000-000</h3>");
    expect(body).toMatch(
      /<figcaption>左<\/figcaption>[\s\S]*<figcaption>右<\/figcaption>/,
    );
    expect(body.match(/読み込み中…/g)).toHaveLength(2);
  });

  it("shows a button to open the correction editor", () => {
    const { body } = render(CaptureItem, {
      props: { id: "20260101-090000-000", kind: "photo" },
    });
    expect(body).toMatch(/<button[^>]*type="button"[^>]*>補正<\/button>/);
  });

  it("shows an export button for the capture", () => {
    const { body } = render(CaptureItem, {
      props: { id: "20260101-090000-000", kind: "photo" },
    });
    expect(body).toMatch(/<button type="button"[^>]*>書き出し<\/button>/);
  });

  it("labels a photo as a photo with correction and export available", () => {
    const { body } = render(CaptureItem, {
      props: { id: "20260101-090000-000", kind: "photo" },
    });
    expect(body).toMatch(/<p>写真<\/p>/);
    expect(body).not.toContain("disabled");
  });

  it("labels a video with its recording time and disables correction and export", () => {
    const { body } = render(CaptureItem, {
      props: {
        id: "20260101-090000-000",
        kind: "video",
        durationNs: 83_400_000_000,
      },
    });
    expect(body).toMatch(/<p>動画 1:23<\/p>/);
    expect(body).toMatch(/<button[^>]*disabled[^>]*>補正<\/button>/);
    expect(body).toMatch(/<button[^>]*disabled[^>]*>書き出し<\/button>/);
  });

  it("labels a video without a recording time as a video", () => {
    const { body } = render(CaptureItem, {
      props: { id: "20260101-090000-000", kind: "video" },
    });
    expect(body).toMatch(/<p>動画<\/p>/);
  });
});

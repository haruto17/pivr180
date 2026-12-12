<script lang="ts">
  import {
    formatDuration,
    getCaptureThumbnail,
    type CaptureSummary,
    type Side,
  } from "$lib/captures";
  import ExportButton from "$lib/ExportButton.svelte";

  let {
    id,
    kind,
    durationNs,
    oncorrect,
  }: CaptureSummary & { oncorrect?: () => void } = $props();
  const video = $derived(kind === "video");
  const kindLabel = $derived(
    !video
      ? "写真"
      : durationNs === undefined
        ? "動画"
        : `動画 ${formatDuration(durationNs)}`,
  );

  const sides: { side: Side; label: string }[] = [
    { side: "left", label: "左" },
    { side: "right", label: "右" },
  ];
  let thumbnails = $state<Partial<Record<Side, string>>>({});
  let errors = $state<Partial<Record<Side, string>>>({});

  function load() {
    for (const { side } of sides) {
      getCaptureThumbnail(id, side).then(
        (url) => (thumbnails[side] = url),
        (e) => (errors[side] = String(e)),
      );
    }
  }

  function loadWhenVisible(node: HTMLElement) {
    if (typeof IntersectionObserver === "undefined") {
      load();
      return;
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        load();
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }
</script>

<li {@attach loadWhenVisible}>
  <h3>{id}</h3>
  <p>{kindLabel}</p>
  <div class="pair">
    {#each sides as { side, label } (side)}
      <figure>
        {#if thumbnails[side]}
          <img src={thumbnails[side]} alt="{id} {label}" />
        {:else if errors[side]}
          <p role="alert">{errors[side]}</p>
        {:else}
          <p>読み込み中…</p>
        {/if}
        <figcaption>{label}</figcaption>
      </figure>
    {/each}
  </div>
  <!-- Not editable for videos: they reuse the photo correction scaled to the video frame (ADR 0014), and the editor draws circles in photo pixels over the preview. -->
  <button type="button" onclick={() => oncorrect?.()} disabled={video}>
    補正
  </button>
  <!-- Not exported as a photo: export_capture reads left.jpg, which a video does not have; video export is #188. -->
  <ExportButton {id} disabled={video} />
</li>

<style>
  .pair {
    display: flex;
    gap: 8px;
  }

  figure {
    margin: 0;
    width: 240px;
  }

  img {
    width: 100%;
  }
</style>

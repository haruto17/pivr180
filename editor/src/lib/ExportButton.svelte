<script lang="ts">
  import {
    exportCapture,
    formatProgress,
    onExportProgress,
    type ExportProgress,
  } from "$lib/export";

  let { id }: { id: string } = $props();

  let exporting = $state(false);
  let progress = $state<ExportProgress>();
  let output = $state("");
  let error = $state("");

  async function run() {
    output = "";
    error = "";
    progress = undefined;
    exporting = true;
    try {
      const unlisten = await onExportProgress(id, (p) => (progress = p));
      try {
        output = await exportCapture(id);
      } finally {
        unlisten();
      }
    } catch (e) {
      error = String(e);
    } finally {
      exporting = false;
      progress = undefined;
    }
  }
</script>

<div>
  <button type="button" onclick={run} disabled={exporting}>書き出し</button>
  {#if exporting}
    <p>書き出し中…{progress ? ` ${formatProgress(progress)}` : ""}</p>
  {/if}
  {#if output}
    <p>{output} に書き出しました</p>
  {/if}
  {#if error}
    <p role="alert">{error}</p>
  {/if}
</div>

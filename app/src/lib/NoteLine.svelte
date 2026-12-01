<script lang="ts">
  // One release-note line with its inline Markdown (bold, italic, https links) rendered
  // as text nodes: no HTML from the feed ever reaches the page (updates.ts inline()).
  import { inline } from "./updates";

  let { line }: { line: string } = $props();
</script>

{#each inline(line) as s, i (i)}{#if s.href}<a href={s.href} target="_blank" rel="noreferrer noopener">{s.text}</a>{:else if s.bold}<b>{s.text}</b>{:else if s.italic}<i>{s.text}</i>{:else}{s.text}{/if}{/each}

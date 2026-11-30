<script lang="ts">
  // A list of strings edited as one line per item.
  let { value = $bindable([]), id, placeholder = "", rows = 3, describedby = undefined }: {
    value: string[]; id: string; placeholder?: string; rows?: number; describedby?: string;
  } = $props();
  let text = $state((value ?? []).join("\n"));
  function sync() {
    value = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  }
</script>

<textarea {id} {rows} {placeholder} bind:value={text} oninput={sync} aria-describedby={describedby}></textarea>

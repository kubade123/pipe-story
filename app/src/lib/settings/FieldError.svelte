<script lang="ts">
  let { errors, name }: { errors: Record<string, string>; name: string } = $props();
</script>

{#if errors[name]}<p class="field-error" id="err-{name}" role="alert"><span aria-hidden="true">⚠ </span>{errors[name]}</p>{/if}

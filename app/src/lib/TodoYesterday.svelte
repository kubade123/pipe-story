<script lang="ts">
  // Episode: "Janji kemarin": yesterday's promises (to-dos made the day before or due on this
  // day) with done / not yet / looks-done. Kind by design: a missed promise just says "not yet".
  import { onMount } from "svelte";
  import { todosYesterday } from "./api";
  import { tl } from "./i18n.svelte";
  import type { YTodo } from "./todos";

  let { date, storyLang = null }: { date: string; storyLang?: string | null } = $props();
  const S = $derived(tl(storyLang));
  let items: YTodo[] = $state([]);

  onMount(() => {
    Promise.resolve().then(() => todosYesterday(date)).then((r) => (items = r)).catch(() => (items = []));
  });
  const mark = { done: "✓", suggested: "≈", not_yet: "·" } as const;
</script>

{#if items.length}
  <aside class="yesterday" data-testid="todo-yesterday" aria-label={S("ui.todos.yesterday")}>
    <h3>{S("ui.todos.yesterday")}</h3>
    <ul>
      {#each items as x (x.id)}
        <li data-state={x.state}>
          <span class="m" aria-hidden="true">{mark[x.state]}</span>
          <span class="tx">{x.text}</span>
          <span class="st">{S(`ui.todos.state_${x.state}`)}</span>
        </li>
      {/each}
    </ul>
  </aside>
{/if}

<style>
  .yesterday { margin: 28px 0; padding: 14px 18px; border-left: 3px solid var(--rail); background: var(--bg-2); border-radius: 0 10px 10px 0; }
  h3 { font-size: 14px; margin: 0 0 8px; font-weight: 600; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  li { display: flex; gap: 10px; align-items: baseline; font-size: 14.5px; }
  .m { width: 14px; flex: none; text-align: center; color: var(--rail); font-weight: 700; }
  li[data-state="not_yet"] .m { color: var(--ink-3); }
  .tx { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  li[data-state="done"] .tx { color: var(--ink-2); }
  .st { font-size: 12px; color: var(--ink-2); white-space: nowrap; }
</style>

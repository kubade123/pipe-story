<script lang="ts">
  // Home: the to-do list from your notes. Reads the copy saved on the phone (works offline); a tick shows
  // at once and waits for the PC (the PC wins if it changed the item later).
  import { onMount } from "svelte";
  import { t } from "$shared/i18n.svelte";
  import TodoList from "$shared/TodoList.svelte";
  import type { Todo } from "$shared/todos";
  import { todos, todoTick } from "./phone";

  let items: Todo[] = $state([]);
  let pending = $state(0);
  let loaded = $state(false);

  const apply = (r: { todos: Todo[]; pending: number }) => { items = r.todos; pending = r.pending; };
  onMount(() => { todos().then(apply).catch(() => null).finally(() => (loaded = true)); });
</script>

{#if loaded && items.length}
  <section class="phonetodos" data-testid="phone-todos" aria-label={t("ui.todos.title")}>
    <h2>{t("ui.todos.title")}</h2>
    <TodoList {items} actions={{ tick: (id, done) => todoTick(id, done).then(apply) }} />
    {#if pending}<p class="hint" data-testid="todos-pending">{t("ui.todos.phone_pending")} · {pending}</p>{/if}
  </section>
{/if}

<style>
  .phonetodos { margin: 12px 16px 0; padding: 12px 14px; border: 1px solid var(--rule); border-radius: 12px; background: var(--bg-2); }
  h2 { font-size: 15px; font-weight: 600; margin: 0 0 6px; }
  .hint { margin: 8px 0 0; font-size: 12.5px; color: var(--ink-2); }
</style>

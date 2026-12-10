<script lang="ts">
  // Home: "To-do lo". Open to-dos from your notes (tick done, edit, delete, add by hand).
  import { onMount } from "svelte";
  import { todosAdd, todosDelete, todosEdit, todosList, todosSet } from "./api";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import TodoList from "./TodoList.svelte";
  import type { Todo, TodoActions } from "./todos";

  let items: Todo[] = $state([]);
  let error: Msg | "" = $state("");
  let busy = $state(false);

  async function run(f: () => Promise<unknown>) {
    busy = true;
    try {
      await f();
      items = await todosList();
      error = "";
    } catch (e) {
      error = msg("ui.todos.load_failed", { error: String(e) });
    } finally {
      busy = false;
    }
  }
  const actions: TodoActions = {
    tick: (id, done) => run(() => todosSet(id, done ? "done" : "open")),
    edit: (id, text) => run(() => todosEdit(id, text)),
    remove: (id) => run(() => todosDelete(id)),
    add: (text) => run(() => todosAdd(text)),
  };
  onMount(() => { run(async () => {}); });
  const openCount = $derived(items.filter((x) => x.status === "open").length);
</script>

<section class="todocard" data-testid="todo-card" aria-label={t("ui.todos.title")}>
  <h2>{t("ui.todos.title")}{#if openCount} <span class="n">{t("ui.todos.open_count", { count: openCount })}</span>{/if}</h2>
  {#if error}<p class="err" role="alert">{tm(error)}</p>{/if}
  <TodoList {items} {actions} {busy} />
</section>

<style>
  .todocard { margin: 20px 0 0; padding: 16px 18px; border: 1px solid var(--rule); border-radius: 12px; background: var(--bg-2); }
  h2 { font-size: 15px; font-weight: 600; margin: 0 0 10px; display: flex; gap: 8px; align-items: baseline; }
  .n { font-size: 12.5px; font-weight: 400; color: var(--ink-2); }
  .err { color: var(--err, #b3261e); font-size: 13px; margin: 0 0 8px; }
</style>

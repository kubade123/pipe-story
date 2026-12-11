<script lang="ts">
  // The to-do list itself: open items first with a tick, a "kayaknya udah" suggestion the person
  // confirms or waves off, edit / delete / add when the host allows it. Shared by the desktop
  // Home card and the phone (the host passes what happens on each action).
  import Icon from "./Icon.svelte";
  import { t } from "./i18n.svelte";
  import { dueLabel, ordered, suggestedWhy, type TodoActions, type Todo } from "./todos";

  let { items, actions, busy = false }: { items: Todo[]; actions: TodoActions; busy?: boolean } = $props();

  let draft = $state("");
  let editing: string | null = $state(null);
  let editText = $state("");
  const list = $derived(ordered(items));
  const open = $derived(list.filter((x) => x.status === "open"));
  const done = $derived(list.filter((x) => x.status === "done"));

  async function add() {
    const v = draft.trim();
    if (!v) return;
    draft = "";
    await actions.add?.(v);
  }
  async function saveEdit(id: string) {
    const v = editText.trim();
    editing = null;
    if (v) await actions.edit?.(id, v);
  }
  const start = (x: Todo) => { editing = x.id; editText = x.text; };
</script>

<div class="todos" data-testid="todo-list" aria-busy={busy}>
  {#if actions.add}
    <form class="add" onsubmit={(e) => { e.preventDefault(); add(); }}>
      <input type="text" bind:value={draft} maxlength="160" placeholder={t("ui.todos.add_placeholder")} aria-label={t("ui.todos.add_placeholder")} data-testid="todo-add-input" />
      <button type="submit" class="btn small" disabled={!draft.trim()} data-testid="todo-add"><Icon name="plus" size="xs" />{t("ui.todos.add")}</button>
    </form>
  {/if}

  {#if !list.length}
    <p class="empty" data-testid="todo-empty">{t("ui.todos.empty")}</p>
  {/if}

  <ul>
    {#each [...open, ...done] as x (x.id)}
      <li class:done={x.status === "done"} data-todo={x.id} data-status={x.status}>
        <button type="button" class="tick" role="checkbox" aria-checked={x.status === "done"} aria-label={t("ui.todos.tick")} data-action="todo-tick"
          onclick={() => actions.tick(x.id, x.status !== "done")}>{#if x.status === "done"}<Icon name="check" size="xs" />{/if}</button>
        <div class="body">
          {#if editing === x.id}
            <form onsubmit={(e) => { e.preventDefault(); saveEdit(x.id); }}>
              <input type="text" bind:value={editText} maxlength="160" aria-label={t("ui.todos.edit")} data-testid="todo-edit-input" />
              <button type="submit" class="btn small">{t("ui.todos.save")}</button>
              <button type="button" class="btn small ghost" onclick={() => (editing = null)}>{t("ui.todos.cancel")}</button>
            </form>
          {:else}
            <span class="text">{x.text}</span>
            {#if x.status === "open" && x.due_day}<span class="due">{dueLabel(x.due_day)}</span>{/if}
            {#if x.quote}<span class="quote">{t("ui.todos.from_note", { quote: x.quote })}</span>{/if}
            {#if x.status === "open" && x.suggested}
              <span class="sugg" data-testid="todo-suggested">
                <span>{suggestedWhy(x.suggested)}</span>
                <button type="button" class="btn small" onclick={() => actions.tick(x.id, true)}>{t("ui.todos.confirm")}</button>
                <button type="button" class="btn small ghost" onclick={() => actions.tick(x.id, false)}>{t("ui.todos.not_yet")}</button>
              </span>
            {/if}
          {/if}
        </div>
        {#if editing !== x.id && (actions.edit || actions.remove)}
          <span class="acts">
            {#if actions.edit}<button type="button" class="iconbtn" aria-label={t("ui.todos.edit")} data-action="todo-edit" onclick={() => start(x)}><Icon name="note" size="xs" /></button>{/if}
            {#if actions.remove}<button type="button" class="iconbtn" aria-label={t("ui.todos.delete")} data-action="todo-delete" onclick={() => actions.remove?.(x.id)}><Icon name="x" size="xs" /></button>{/if}
          </span>
        {/if}
      </li>
    {/each}
  </ul>
</div>

<style>
  .todos { display: grid; gap: 10px; }
  .add { display: flex; gap: 8px; }
  .add input { flex: 1; min-width: 0; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
  li { display: flex; align-items: flex-start; gap: 10px; padding: 8px 2px; border-bottom: 1px solid var(--rule); }
  li:last-child { border-bottom: 0; }
  .tick { flex: none; width: 22px; height: 22px; margin-top: 1px; border-radius: 6px; border: 1.5px solid var(--rule-2); background: var(--paper); color: var(--accent-ink); display: inline-grid; place-items: center; padding: 0; cursor: pointer; }
  li.done .tick { background: var(--rail); border-color: var(--rail); }
  .body { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 2px 10px; align-items: baseline; }
  .text { font-size: 15px; line-height: 1.4; overflow-wrap: anywhere; }
  li.done .text { text-decoration: line-through; color: var(--ink-3); }
  .due { font-size: 12px; color: var(--ink-2); }
  .quote { flex-basis: 100%; font-size: 12.5px; color: var(--ink-3); font-style: italic; overflow-wrap: anywhere; }
  .sugg { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 6px 8px; align-items: center; font-size: 13px; background: var(--accent-soft); border-radius: 8px; padding: 6px 10px; margin-top: 4px; }
  .sugg span { flex: 1 1 160px; }
  .acts { display: flex; flex: none; }
  .acts .iconbtn { width: 30px; height: 30px; }
  form { display: flex; flex-wrap: wrap; gap: 6px; width: 100%; }
  form input { flex: 1; min-width: 120px; }
  .empty { margin: 0; color: var(--ink-2); font-size: 14px; }
</style>

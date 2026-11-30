<script lang="ts">
  import DayStrip from "../DayStrip.svelte";
  import { mt } from "./strings";
  import type { BalancePage } from "./types";

  let { page }: { page: BalancePage } = $props();
</script>

<blockquote class="commentary" data-testid="balance-reflection">{page.reflection}</blockquote>

<div class="tiles" data-testid="balance-tiles">
  <div><b>{page.breaks}</b>{mt("ui.modes.balance.breaks")}<small>{mt("ui.modes.balance.longest_break")} {page.longest_break}</small></div>
  <div><b>{page.stretch}</b>{mt("ui.modes.balance.stretch")}{#if page.stretch_from}<small>{mt("ui.modes.balance.stretch_span", { from: page.stretch_from, to: page.stretch_to })}</small>{/if}</div>
  <div><b>{page.after_23}</b>{mt("ui.modes.balance.after_23")}<small>{page.late_nights_7d} {mt("ui.modes.balance.late_nights")}</small></div>
  <div><b>{page.focus_pct}%</b>{mt("ui.modes.balance.focus")}<small>{page.fragmented_hours} {mt("ui.modes.balance.fragmented")}</small></div>
  {#if page.phone}<div><b>{page.phone}</b>{mt("ui.modes.balance.phone")}<small>{page.pickups ?? 0} {mt("ui.modes.balance.pickups")}{#if page.phone_after_23} · {page.phone_after_23} {mt("ui.modes.balance.after_23")}{/if}</small></div>{/if}
</div>

{#if page.strip.length || page.phone_strip.length}
  <section aria-labelledby="bday-h">
    <h2 id="bday-h" class="mode-h">{mt("ui.modes.balance.day")}</h2>
    {#if page.strip.length}<DayStrip strip={page.strip} />{/if}
    {#if page.phone_strip.length}<DayStrip strip={page.phone_strip} />{/if}
  </section>
{/if}

{#if page.suggestions.length}
  <section aria-labelledby="ideas-h">
    <h2 id="ideas-h" class="mode-h">{mt("ui.modes.balance.ideas")}</h2>
    <ul class="ideas" data-testid="balance-ideas">
      {#each page.suggestions as s (s.rule_id)}<li data-rule={s.rule_id}>{s.text}</li>{/each}
    </ul>
  </section>
{/if}

{#if page.break_list.length}
  <section aria-labelledby="breaks-h">
    <h2 id="breaks-h" class="mode-h">{mt("ui.modes.balance.breaks_list")}</h2>
    <div class="receipts">{#each page.break_list as b (b.start)}<span class="chip">{b.start}–{b.end} · {b.duration}</span>{/each}</div>
  </section>
{/if}

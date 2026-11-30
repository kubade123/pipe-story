<script lang="ts">
  // Shown when the phone's connection never reached the PC ("not reachable … timed out").
  let { message, onretry }: { message: string; onretry?: () => void } = $props();
</script>

{#if /not reachable/i.test(message)}
  <div class="card tint" data-testid="reach-help" role="note">
    <b>The phone could not reach your PC.</b>
    <ul class="hint">
      <li>Phone and PC on the <b>same Wi-Fi</b>, and not a guest network (guest Wi-Fi often keeps devices apart).</li>
      <li>On the phone: turn <b>VPN off</b>, and make sure it is on Wi-Fi, not only mobile data.</li>
      <li>On the PC: PipeStory → Settings → Phone companion → <b>Phone reachability</b>. Fix anything red there: Windows must treat
        your Wi-Fi as a <b>Private</b> network, and the <b>Repair Windows Firewall</b> button lets phones in.</li>
      <li>"No phone has reached this PC yet" on the PC means the connection was stopped on the way: usually the firewall or the network profile.</li>
    </ul>
    {#if onretry}<button type="button" class="btn primary" onclick={onretry}>Try again</button>{/if}
  </div>
{/if}

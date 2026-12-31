# BarkMesh roadmap

The next question is whether someone outside the original lab can reproduce the results. These are proposed Signet experiments. The [evidence guide](docs/evidence.md) covers completed work and its limits.

## 1. Reproduce the setup

Have an independent tester follow the [offline walkthrough](docs/setup.md) on a clean computer. Record the software versions, where setup failed and whether both simulated balances reconcile. Repeat with [two physical radios](docs/operate.md) and a wallet-free gateway. Verify that Station A has no Internet route.

## 2. Measure direct and relayed payments

Run separate sends and receives on Signet. Start with nearby radios, then test longer direct paths. For multi-hop trials, arrange the radios so the endpoints cannot reach each other directly. Confirm forwarding in both directions and repeat with the relay off.

Set timeouts and trial counts in advance. Record every attempt, including failures and late completions. Separate cold and warm proof caches, inbox checks and gateway alerts. Report medians, ranges, retries and packet counts alongside sample sizes. Follow the [privacy checklist](SECURITY.md#before-sharing-a-report).

## 3. Test recovery under interruption

Interrupt the radio link, gateway, Tor broker and local routing services separately. Check that dependent containers can still reach their listeners after restart. Verify a new read before attempting another operation.

Use simulated lost replies to test the payment journal. A missing reply must never trigger another debit. Record any unresolved operation and verify the original outcome against wallet history. Keep [recovery instructions](docs/debit-recovery.md) alongside the results.

## Open questions

The project still needs independent distance measurements, physical multi-hop payment results and evidence for Mainnet renewal. The [local payment timings](docs/results/README.md) describe nearby radios. They cannot predict performance in the field.

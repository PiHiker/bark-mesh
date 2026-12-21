# Get started with BarkMesh

**Try a payment on one computer first.** The preview simulates both wallets and their radio link. You only need Python 3.13 with SQLite. Leave `.env`, Docker, radios and wallet files alone for this walkthrough.

## Start the preview

Clone the repository or download and extract the source. Open a terminal in the directory containing `bm` and `Makefile`. The commands below use a POSIX shell.

```sh
python3 --version
make check
make preview
```

The check should finish with `OK`. The preview stays in the foreground. Keep the one-time code in your terminal and enter it in [Chat](http://127.0.0.1:18780/). You can also open the [read-only monitor](http://127.0.0.1:18780/monitor).

**Without GNU Make**, run the same check and preview directly.

```sh
PYTHONPATH=app:test PREVIEW_GATEWAY=1 python3 -m unittest test_demo test_dashboard
PYTHONPATH=app PREVIEW_GATEWAY=1 python3 test/preview.py
```

## Verify your first simulated payment

1. Leave the preview on **Signet**. Both stations start with 1,000 simulated sats. Expand the route to see A using the radio link and B acting as the gateway.
2. On **A**, choose **Request**, enter **10** sats and select **Send request**.
3. Switch to **B**. Select **Review & pay**, check the amount and choose **Pay**.
4. Look for **Verified**. A should have **1,010** sats and B **990**. Check the same payment in the monitor.

Stop the preview with **Ctrl+C**. Its state is temporary. Run `make preview-mesh` to compare the mode where both wallets have their own simulated upstream connection. The two previews use the same port, so run one at a time.

## Using an AI assistant

Open the repository in your coding assistant. [AGENTS.md](../AGENTS.md) is the shared guide. [Claude](../CLAUDE.md), [Gemini](../GEMINI.md) and [GitHub Copilot](../.github/copilot-instructions.md) have short instructions that point to it. You can paste this request into any assistant with access to the checkout.

> Read AGENTS.md and help me run the offline preview. Check Python and run the demo tests. Tell me how to start Gateway mode and verify the 10-sat request myself. Keep my local configuration and wallets private. Leave live services and radios alone.

Run the preview in your own terminal so the unlock code stays local. For help with a failure, share the failed step and a redacted error summary. See [what to keep private](../SECURITY.md#before-sharing-a-report).

## Choose your next step

| Goal | Where to go |
| --- | --- |
| Try chat, gifts or renewal | [Preview exercises](../README.md#try-the-preview) |
| Build the TLS helper and test with simulated radios | [Full test environment](../README.md#tests) |
| Set up two real radios and fresh Signet wallets | [Operator walkthrough](../README.md#run-the-gateway) |
| Enable recurring renewals on a mesh-only Signet wallet | [Automatic renewal](../README.md#automatic-renewal-on-signet) |
| Update an existing pair | [Upgrade notes](../CHANGELOG.md#upgrade-notes) |

**For a real pair**, use the operator walkthrough on a dedicated Linux host. The preview uses port `18780`. The live dashboard uses port `8780`. Keep both on loopback. An existing deployment needs its original wallets, journals and paired identities. Skip first-time provisioning when upgrading.

### Two different meanings of direct

| Control | What it selects |
| --- | --- |
| `./bm network signet direct` | Mesh mode. Each Signet wallet has an upstream route. |
| `./bm network signet gateway` | Gateway mode. A reaches Ark over the radio through B. |
| `BM_EGRESS=tor` | Default for either mode. The broker requires a configured Tor proxy and stops if all proxies fail. |
| `BM_EGRESS=direct` | Explicit opt-in to public Internet access without Tor. |

Changing the wallet mode leaves the upstream policy in place. Both modes require mutual hybrid TLS over the radio. The gateway can read the requests it relays. Signing stays on the wallet station.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| `No module named dashboard` | Run from the repository root with the `PYTHONPATH` shown above. |
| `No module named _sqlite3` | Use a Python build with SQLite support. |
| Port already in use | Check whether your previous preview is still running. Stop that preview in its original terminal. |
| Preview code expired or already used | Restart the preview for fresh simulated balances and a new code. |
| Full tests cannot find `mesh-tls` or `grpc` | Follow the [build and dependency steps](../README.md#tests). The preview needs neither dependency. |
| Proxy check fails on a real pair | Have the operator check the configured Tor service and rerun `./bm doctor`. Preserve the existing upstream policy. |

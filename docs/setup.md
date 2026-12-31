# Get started with BarkMesh

**Try a payment on one computer first.** The preview simulates both wallets and their radio link. You only need Python 3.13 with SQLite. Leave `.env`, Docker, radios and wallet files alone for this walkthrough.

## Start the preview

### 1. Open the project

Use a terminal and browser on the same computer. The commands below use a POSIX shell. If you already have a checkout, open the folder containing `bm` and `Makefile` and skip the download.

```sh
git clone https://github.com/PiHiker/bark-mesh.git
cd bark-mesh
```

Without Git, [download the ZIP](https://github.com/PiHiker/bark-mesh/archive/refs/heads/main.zip), extract it and open a terminal in the extracted `bark-mesh-main` folder. You can disconnect from the internet once you have the source.

### 2. Check Python and SQLite

```sh
python3 -c 'import sys, sqlite3; print("Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version)'
```

Look for `Python 3.13.x` and a SQLite version. If your system calls this interpreter `python3.13`, use the Python commands below with `python3.13` in place of `python3`. The Makefile always calls `python3`.

### 3. Check the demo, then start it

**With GNU Make**, run the check first.

```sh
make check
```

When the last line is `OK`, start the preview in the same terminal.

```sh
make preview
```

**Without GNU Make**, use these two commands instead. Run the second only after the first ends in `OK`.

```sh
PYTHONPATH=app:test BM_NETWORK=signet BM_EGRESS=tor PREVIEW_PROGRESS= PREVIEW_GATEWAY=1 python3 -m unittest test_demo test_dashboard
PYTHONPATH=app BM_NETWORK=signet BM_EGRESS=tor PREVIEW_PROGRESS= PREVIEW_GATEWAY=1 python3 test/preview.py
```

The terminal prints `Offline fixture at http://127.0.0.1:18780/` and an eight-digit test code. **Leave it running.** The waiting terminal means the preview is serving the page. Enter the code only in the local browser. Keep it out of messages, screenshots and URLs.

### 4. Open Chat

Open **[http://127.0.0.1:18780/](http://127.0.0.1:18780/)**. Click **Unlock** at the top right, enter all eight digits within five minutes and click **Unlock** again. The button changes to **Lock**. One session controls both simulated stations for an hour.

If you see **Station monitor**, open [Chat](http://127.0.0.1:18780/) without `/monitor`. The [monitor](http://127.0.0.1:18780/monitor) only shows activity. Port `8780` belongs to a separate live deployment.

## Verify your first simulated payment

1. Stay on **Signet**. Check that **Station A** and **Station B** each show **1,000 sats**. A says **Mesh only** and B says **Mesh + Tor**. Both routes are simulated.
2. Select **Station A** → **Request**. Enter `10` and click **Send request**. This asks B to pay A. Both balances should still be 1,000.
3. Click **Station B** at the top. Find the request marked **Needs approval**, select **Review & pay**, confirm the amount and click **Pay 10 sats** once.
4. Look for **✓ Verified** in Chat and check the [monitor](http://127.0.0.1:18780/monitor). A should show **1,010 sats** and B **990**. If you still see **Needs approval**, check which station is selected before creating another request.

**Stop or reset.** Press **Ctrl+C** in the terminal. This discards the simulated session. Start the preview again for a fresh code and two balances of 1,000. To compare Mesh mode, stop Gateway mode first and run `make preview-mesh`. Both use the same port.

## Using an AI assistant

Open the repository in your coding assistant. [AGENTS.md](../AGENTS.md) is the shared guide. [Claude](../CLAUDE.md), [Gemini](../GEMINI.md) and [GitHub Copilot](../.github/copilot-instructions.md) have short instructions that point to it. You can paste this request into any assistant with access to the checkout.

> Read AGENTS.md and help me run the offline preview. Check Python and run the demo tests. Tell me how to start Gateway mode and verify the 10-sat request myself. Keep my local configuration and wallets private. Leave live services and radios alone.

Run the preview in your own terminal so the unlock code stays local. For help with a failure, share the failed step and a redacted error summary. See [what to keep private](../SECURITY.md#before-sharing-a-report).

## Choose your next step

| Goal | Where to go |
| --- | --- |
| Try chat, gifts or renewal | [Preview exercises](#try-the-preview) |
| Build the TLS helper and test with simulated radios | [Full test environment](testing.md#tests) |
| Set up two real radios and fresh Signet wallets | [Operator walkthrough](operate.md#run-the-gateway) |
| Enable recurring renewals on a mesh-only Signet wallet | [Automatic renewal](renewal.md#automatic-renewal-on-signet) |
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
| `make: command not found` or Make syntax errors | Use the [two Python commands](#3-check-the-demo-then-start-it) instead. |
| No rule to make target `check` | Run `ls bm Makefile`. If either file is missing, open the project root and try again. |
| Browser says connection refused | Check that the terminal is still running and use port `18780` on the same computer. A phone’s `127.0.0.1` points to the phone. |
| No chat or payment controls | Open [Chat](http://127.0.0.1:18780/) and unlock it. A LAN monitor may be read-only even at its root URL. |
| `No module named dashboard` | Run from the repository root with the `PYTHONPATH` shown above. |
| `No module named _sqlite3` | Use a Python build with SQLite support. |
| Port already in use | Check whether your previous preview is still running. Stop that preview in its original terminal. |
| Preview code expired or already used | Restart the preview for fresh simulated balances and a new code. |
| Full tests cannot find `mesh-tls` or `grpc` | Follow the [build and dependency steps](testing.md#tests). The preview needs neither dependency. |
| Proxy check fails on a real pair | Have the operator check the configured Tor service and rerun `./bm doctor`. Preserve the existing upstream policy. |

## Receive by QR code

When a station shows an Ark address, Lightning invoice or Signet Bitcoin address, select **Show QR code**. The code represents the exact displayed text. The receiving device needs a compatible wallet on the same network. Preview codes are simulations. You can still copy the text when QR display is unavailable.

The browser loads the encoder from this dashboard on first use. It sends no address or invoice to an image service. The bundled encoder is the MIT-licensed `encode` export of [uqr 0.1.2](https://www.npmjs.com/package/uqr/v/0.1.2), built from `dist/index.mjs` with Terser 5.38.0 (`--module -c -m`). Its license is included in `app/web/qr.js`.

## Scan a payment code

1. In the unlocked dashboard, open **Ark**, **Lightning → Pay**, or the **Bitcoin** send form. Lightning and on-chain payments need their respective features enabled. Select **Scan QR** next to the destination.
2. Choose **Use camera** or **Choose image**. Live preview requires camera permission on HTTPS or localhost. On HTTP over a LAN, supported phones can use **Take photo** instead. A PNG, JPEG or WebP screenshot up to 8 MB also works.
3. Show one code at a time. Verify the full decoded address or invoice and the active network, then press **Use address** or **Use invoice**. Review the amount and destination again before confirming.

The read-only monitor offers **Scan QR → Copy text**. It has no payment action. **Hide wallet** hides the scanner, balances, history and logs until you select **Show wallet**. The preference stays in that browser tab through reloads. It only changes what appears on screen. The status API still returns wallet information.

The scanner accepts a plain Ark address, a fixed-amount BOLT11 invoice or a supported Signet Bitcoin address. A matching `ark:`, `lightning:` or `bitcoin:` prefix is allowed. Payment links containing amounts, alternative payment methods or other parameters are rejected. [Silent Payments](silent-payments.md) are unsupported. The scanner checks format and network. Only the normal payment review validates the destination with Bark.

The scanner does not upload images or store decoded values in browser storage. The live camera stops after a successful scan, closing the scanner, hiding the tab or one minute. Photos and the clipboard may be saved by the device. The scanner uses the browser's QR detector when available and otherwise loads [jsQR 1.4.0](https://www.npmjs.com/package/jsqr/v/1.4.0) from the same dashboard on demand. The bundled decoder adapts the UMD wrapper to an ES module and uses Terser 5.38.0. Its Apache 2.0 license is included in `app/web/decoder.js`.

## Try the preview

No radios, Docker, wallet files or Internet connection are needed. Use Python 3.13 from the project root.

```sh
PYTHONPATH=app PREVIEW_GATEWAY=1 python3 test/preview.py
```

Open [Chat](http://127.0.0.1:18780/) and use the one-time code printed in the terminal. The preview uses simulated balances. Select Signet or Mainnet to switch between independent demo wallets. Select **View route** on a phone or expand the diagram on a larger screen. The [monitor](http://127.0.0.1:18780/monitor) shows both sides.

| Try it | What to expect |
| --- | --- |
| Chat | Switch from A to B to read the incoming message. |
| Send | B returns an address. A pays and both histories provide receipts. |
| Request | A requests sats over the mesh. B reviews and pays. A checks the receipt. |
| Gift | A offers an amount. B chooses **Pick up** before it expires. |
| Renew funds | Review the amount and earliest expiry before delegating a round. |

A gift is an expiring offer. The sender must still be available and funded at pickup. No bearer secret or pre-funded voucher is broadcast. Use `PREVIEW_PROGRESS=1` for a sample transfer in flight. Omit both preview flags for two independently connected simulated wallets.

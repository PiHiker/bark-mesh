# BarkMesh changelog

This file tracks changes that affect users and operators. Add new entries
under **Unreleased**. When publishing a version, move its entries under the
version and release date. Include upgrade steps whenever the two stations
need to change together.

## Unreleased

### Added

- Send Signet sats, request a payment with explicit approval, or offer a
  time-limited gift that the paired station can pick up. Wallet history
  provides the receipt on each side.
- Exchange short chat messages over Meshtastic. Use the browser demo to
  switch stations, see balances and follow a transfer. The read-only
  monitor shows radio activity and both payment histories.
- Run a hardware-free preview with simulated wallets and serial queues.
- Choose between two online Bark wallets and a gateway profile in which
  station A reaches Ark through station B. Run `./bm verify` to check
  isolation and link status.
- Protect the gateway link with mutual TLS 1.3 and hybrid X25519MLKEM768
  key agreement. Use a separate transport identity for each station.

### Changed

- Show which station has Internet access, whether the mesh link is fresh,
  and how many fragments have been acknowledged for the current step.
- Reduce airtime by reusing recent registration data within a session,
  packing long chat and address messages, and replacing known mailbox
  headers with a short code when it saves a packet.
- Label the browser views **Station A** and **Station B**. Hardware details
  remain available through the local operator command.

### Fixed

- Reconnect after a failed session and discard in-flight requests and
  cached registration references from the old session.
- Reconcile interrupted sends and missed notices against wallet history.
  Leave ambiguous cases for review without repeating a spend.

### Compatibility

- Upgrade both gateway stations together. Earlier builds cannot decode
  the compact message and mailbox formats. Finish outstanding transfers
  before changing profiles or updating either station.
- This build supports Signet only. Automatic VTXO renewal remains outside
  the supported gateway operations.

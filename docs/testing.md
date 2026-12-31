# Tests

For a quick check, run `make check` with Python 3.13 or `make test-ui` with Node.js. For the full suite, use Go 1.26, Python 3.13 with pip, OpenSSL, Node.js, Docker Compose v2.24.4 or later and the pinned wheels for Linux x86-64 or ARM64. With GCC available, the suite also builds the optional native encoder and checks it against Python. The radio tests use temporary identities and simulated serial queues.

```sh
mkdir -p output
(cd gateway && CGO_ENABLED=0 go build -o ../output/mesh-tls .)
python3 -m pip install --target output/relay-libs --only-binary=:all: --require-hashes -r test/requirements.txt
./bm test
```

`./bm test` runs the offline suite, checks the generated charts, prints the compression measurements and validates all four Compose combinations. The separate `SIGNET_PUBLIC_PROBE=yes` test needs an isolated loopback namespace with the configured route listeners. It reads public Signet server information, the chain tip, a block header and fee estimates without opening a wallet.

The [ARM64 job](../.github/workflows/ci.yml) targets `ubuntu-24.04-arm`. It builds the Go helper, runs the same offline suite with GCC, builds both Docker images and loads the station’s native library without network access. Physical Raspberry Pi tests require separate hardware.

Run `./bm test-frames` to repeat the offline Python suite at 200, 208, 216, 217, 218 and 219 bytes. To check just the largest frame, use `./bm test-frames 219`. Each size starts a fresh process with simulated radios. The command leaves the station configuration untouched.

## Gateway restart drill

Run this optional test on a local Linux Docker host with Compose v2.24.4 or newer and a trusted local image containing Python 3.13. The image built by `./bm compose build broker` is suitable. Building it initially needs Internet access. The drill never pulls images.

```sh
python3 test/gateway_restart.py --image barkmesh-lab:local
```

The [fixture](../test/gateway_restart.py) uses separate temporary Compose projects for one and two simulated wallets. It mounts the routing code read-only, uses loopback networking and removes the containers on exit. It needs no radio, wallet, Tor service or station configuration.

1. A simulated proxy refuses the first connection. The backup must identify all four routes from their isolation labels.
2. Restart the broker. All four routes must work through new connections.
3. Restart the network providers for B and A separately. If Docker leaves a dependent on an old network, `./bm verify` must detect the missing listener. The drill recreates that dependent and checks again.

The test uses socket listeners in place of Bark and synthetic radio reports. It cannot establish that a real wallet has synchronized or that a Tor circuit recovered.

## Check documentation

Run `python3 test/check_links.py` for local Markdown links and headings, `python3 -m unittest discover -s test -p test_docs.py` for the settings table and `python3 docs/results/charts.py --check` for generated charts. These checks run offline.

The [CI workflow](../.github/workflows/ci.yml) runs preview and documentation checks alongside the full suite and two additional frame sizes. Dependency installation requires Internet access. The suites use temporary test fixtures.

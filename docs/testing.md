# Tests

For a quick check, run `make check` with Python 3.13 or `make test-ui` with Node.js. For the full suite, use Go 1.26, Python 3.13 with pip and Protobuf, OpenSSL, Node.js, Docker Compose v2.24.4 or later and the pinned Linux x86-64 wheels. With GCC available, the suite also builds the optional native encoder and checks it against Python. The radio tests use temporary identities and simulated serial queues.

```sh
mkdir -p output
(cd gateway && CGO_ENABLED=0 go build -o ../output/mesh-tls .)
python3 -m pip install --target output/relay-libs --only-binary=:all: --require-hashes -r gateway/requirements.txt
./bm test
```

`./bm test` runs the offline suite, checks the generated charts, prints the compression measurements and validates all four Compose combinations. The separate `SIGNET_PUBLIC_PROBE=yes` test needs an isolated loopback namespace with the configured route listeners. It reads public Signet server information, the chain tip, a block header and fee estimates without opening a wallet.

Run `./bm test-frames` to repeat the offline Python suite at 200, 208, 216, 217, 218 and 219 bytes. To check just the largest frame, use `./bm test-frames 219`. Each size starts a fresh process with simulated radios. The command leaves the station configuration untouched.

## Check documentation

Run `python3 test/check_links.py` for local Markdown links and headings, `python3 -m unittest discover -s test -p test_docs.py` for the settings table and `python3 docs/results/charts.py --check` for generated charts. These checks run offline.

The [CI workflow](../.github/workflows/ci.yml) runs preview and documentation checks alongside the full suite and two additional frame sizes. Dependency installation requires Internet access. The suites use temporary test fixtures.

# The default target only prints help. No target provisions or starts a station.
.PHONY: help check preview preview-mesh test-ui test charts

help:
	@printf '%s\n' \
	  'make check         Run the Python demo and dashboard tests' \
	  'make preview       Open a simulated Gateway mode server on loopback' \
	  'make preview-mesh  Open a simulated Mesh mode server on loopback' \
	  'make test-ui       Run the JavaScript tests with Node.js' \
	  'make test          Run the full offline suite (see README, Tests)' \
	  'make charts        Regenerate the four tracked charts from CSV'

check preview preview-mesh: export PYTHONDONTWRITEBYTECODE = 1
check preview preview-mesh: export BM_NETWORK = signet
check preview preview-mesh: export BM_EGRESS = tor
check preview preview-mesh: export PREVIEW_PROGRESS =
check preview: export PREVIEW_GATEWAY = 1
preview-mesh: export PREVIEW_GATEWAY =

check:
	PYTHONPATH=app:test python3 -m unittest test_demo test_dashboard

preview preview-mesh:
	PYTHONPATH=app python3 test/preview.py

test-ui:
	node --test test/network.test.js

test:
	./bm test

charts:
	python3 docs/results/charts.py

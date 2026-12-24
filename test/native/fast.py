"""Exercise the station's range matcher with an explicit offline build."""
from pathlib import Path
from proofcpu import Matcher

library = Path(__file__).resolve().parents[2] / "output" / "match.so"
# Keep a control with the previous Python gap scan.
ranges = Matcher(library)
ranges.locate = lambda *_: None
auto = Matcher(library)

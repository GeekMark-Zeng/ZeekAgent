"""Recognize an explicit request for measured performance."""

import re

MEASURE = re.compile(r"throughput|benchmark|\u541e\u5410|\u6027\u80fd\u6d4b\u8bd5", re.I)

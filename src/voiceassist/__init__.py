"""Local voice assistant for classroom teaching."""

import os

__version__ = "0.1.0"
# NumPy reads this when it is imported. Its matrices here are so small that sharing the work
# between all cores costs six times the processor time, which counts while waiting for the name.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from .base import Suite, load_suite, verify
from .beir import build_beir
from .folder import init_cases, load_folder_suite
from .generated import SUITE_VERSION, build_generated

__all__ = ["Suite", "SUITE_VERSION", "build_beir", "build_generated", "init_cases", "load_folder_suite", "load_suite",
           "verify"]

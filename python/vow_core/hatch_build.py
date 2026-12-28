"""The wheel is for one system, and tools/core_wheel.sh says for which."""
import os

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Hook(BuildHookInterface):
    def initialize(self, version, build_data):
        build_data["pure_python"] = False
        build_data["tag"] = f"py3-none-{os.environ['VOW_PLATFORM']}"

"""The proved programs are for x86-64 Linux, static, and use nothing of the system but Linux itself."""
from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Hook(BuildHookInterface):
    def initialize(self, version, build_data):
        build_data["pure_python"] = False
        build_data["tag"] = "py3-none-manylinux2014_x86_64.musllinux_1_1_x86_64"

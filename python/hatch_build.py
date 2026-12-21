"""With the proved programs in vow_check/bin the wheel is for x86-64 Linux. Without, it is for every computer."""
import pathlib

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Hook(BuildHookInterface):
    def initialize(self, version, build_data):
        if (pathlib.Path(self.root) / "vow_check" / "bin").is_dir():
            build_data["pure_python"] = False
            # The programs are static and use nothing of the system but Linux itself.
            build_data["tag"] = "py3-none-manylinux2014_x86_64.musllinux_1_1_x86_64"

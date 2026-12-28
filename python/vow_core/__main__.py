"""python -m vow_core says whether the programs of this package are the proved ones."""
from .build import builds

for name, said in builds().items():
    print(f"{name}: {said or 'proved'}")

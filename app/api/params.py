from typing import Annotated

from fastapi import Path

OrderNo = Annotated[
    str,
    Path(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9._-]+$",
        description="Purchase Order number",
    ),
]

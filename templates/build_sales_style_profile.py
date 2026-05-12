from __future__ import annotations

from pathlib import Path

from src.sales_profile import write_sales_style_profile


if __name__ == "__main__":
    default_output = Path(__file__).resolve().parent / "sales_style_profile.json"
    created = write_sales_style_profile(default_output)
    print(f"Sales style profile created at: {created}")

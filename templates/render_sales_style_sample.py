from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
root_str = str(ROOT)
if root_str not in sys.path:
    sys.path.insert(0, root_str)

from src.generation import generate_proposal, load_json_file
from templates.create_sales_style_template import build_sales_style_template


def main() -> int:
    repo_root = ROOT
    template_path = repo_root / "templates" / "sales_style_proposal_template.docx"
    payload_path = repo_root / "samples" / "sales_style_proposal_payload.json"
    output_path = repo_root / "output" / "sales_style_sample_proposal.docx"

    build_sales_style_template(template_path)
    payload = load_json_file(payload_path)
    rendered_path = generate_proposal(payload, template_path, output_path)
    print(f"Rendered sample proposal: {rendered_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

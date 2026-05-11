from __future__ import annotations

import sys
from pathlib import Path

try:
    from .core.config import load_dotenv
    from .workflows.analysis_flow import analyze, write_outputs
    from .workflows.benchmark_indexing import run_benchmark_indexing
except ImportError:
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from src.core.config import load_dotenv
    from src.workflows.analysis_flow import analyze, write_outputs
    from src.workflows.benchmark_indexing import run_benchmark_indexing
    

def main(argv: list[str]) -> int:
    load_dotenv()
    input_path = argv[1] if len(argv) > 1 else ""
    output_format = argv[2].lower() if len(argv) > 2 else "markdown"

    if not input_path:
        print(
            "Usage: python src/main.py <input-file> [markdown|json]\n"
            "   or: python src/main.py index-benchmarks [sales_benchmarks_dir]",
            file=sys.stderr,
        )
        return 1

    if input_path == "index-benchmarks":
        sales_directory = argv[2] if len(argv) > 2 else None
        result = run_benchmark_indexing(sales_directory)
        print(result)
        return 0

    analysis = analyze(input_path)
    rendered = write_outputs(input_path, analysis, output_format)
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

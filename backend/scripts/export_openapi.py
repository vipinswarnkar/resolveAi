"""Write the API's OpenAPI schema to a file (used to generate the frontend's TypeScript types).

    python scripts/export_openapi.py ../frontend/openapi.json
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MOCK_MODE", "true")

from app.main import app  # noqa: E402

target = Path(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
target.write_text(json.dumps(app.openapi(), indent=1) + "\n")
print(f"wrote {target}")

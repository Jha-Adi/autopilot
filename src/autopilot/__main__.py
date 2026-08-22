"""Enable ``python -m autopilot``.

Kept to a single delegation so that the CLI itself stays importable and testable without
going through the module-execution path.
"""

from __future__ import annotations

import sys

from autopilot.cli import main

if __name__ == "__main__":
    sys.exit(main())

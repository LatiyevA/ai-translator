"""python -m ai_translator runs the command line, for environments where the ai-translator script is not on PATH."""

import sys

from .cli import main

sys.exit(main())

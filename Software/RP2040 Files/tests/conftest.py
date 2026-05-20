# test configuration file

import sys
from unittest.mock import MagicMock

sys.modules["busio"] = MagicMock()
import os
import sys
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from portage_bill_studio.studio_app import MainWindow as PortageBillStudioWidget  # noqa: E402, F401
